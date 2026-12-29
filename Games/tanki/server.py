#!/usr/bin/env python3
"""Локальный сервер «Танчики по локальной сети».

Запуск:
    python3 server.py
    python3 server.py --port 8080

Сервер отдаёт игру из папки static/ и держит WebSocket на том же порту.
Никаких сторонних пакетов не нужно: только стандартная библиотека Python.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import hashlib
import json
import math
import mimetypes
import os
import random
import secrets
import socket
import struct
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit

from bots import BotBrain, update_bots
from sim import (
    CONTROL_MODES,
    DEFAULT_MAP_ID,
    DT,
    MAPS,
    TARGET_KILLS,
    PlayerSpec,
    World,
    map_catalog,
    normalize_map_id,
)

HERE = Path(__file__).resolve().parent
STATIC = HERE / "static"
STATIC_ROOT_OVERRIDE: Path | None = None


def _static_root() -> Path:
    if STATIC_ROOT_OVERRIDE is not None:
        return Path(STATIC_ROOT_OVERRIDE)
    env_root = os.environ.get("GAMES_STATIC_ROOT")
    if env_root:
        return Path(env_root).resolve()
    return HERE.parent


MAX_PLAYERS = 4
MAX_ROOMS = 64
MAX_NAME = 32
MAX_ROOM_NAME = 24
MAX_FRAME = 128 * 1024
MAX_MESSAGE = 16 * 1024
DISCONNECT_GRACE = 20.0
COUNTDOWN_SECONDS = 3.0
TICK_INTERVAL = 1.0 / 30.0
ROOM_CODE_CHARS = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
COLORS = ["#5ee7ff", "#ff5e8a", "#a7ff5e", "#ffb85e"]
WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


def log(message: str) -> None:
    print(time.strftime("[%H:%M:%S]"), message, flush=True)


# ----------------------------------------------------------------------
# HTTP и WebSocket
# ----------------------------------------------------------------------
async def read_http_request(
    reader: asyncio.StreamReader,
) -> tuple[str, str, dict[str, str]] | None:
    try:
        request_line = await asyncio.wait_for(reader.readline(), timeout=10)
    except (asyncio.TimeoutError, ConnectionError):
        return None
    if not request_line:
        return None
    try:
        method, target, _version = request_line.decode("latin-1").strip().split(" ", 2)
    except ValueError:
        return None

    headers: dict[str, str] = {}
    total = 0
    while True:
        try:
            line = await asyncio.wait_for(reader.readline(), timeout=10)
        except (asyncio.TimeoutError, ConnectionError):
            return None
        total += len(line)
        if total > 64 * 1024:
            return None
        if line in (b"\r\n", b"\n", b""):
            break
        try:
            key, value = line.decode("latin-1").split(":", 1)
        except ValueError:
            continue
        headers[key.strip().lower()] = value.strip()
    return method, target, headers


def http_response(
    status: str,
    body: bytes = b"",
    content_type: str = "text/plain; charset=utf-8",
    extra_headers: dict[str, str] | None = None,
    include_body: bool = True,
) -> bytes:
    headers = [
        f"HTTP/1.1 {status}",
        f"Content-Type: {content_type}",
        f"Content-Length: {len(body)}",
        "Cache-Control: no-store",
        "X-Content-Type-Options: nosniff",
        "Connection: close",
    ]
    if extra_headers:
        headers.extend(f"{key}: {value}" for key, value in extra_headers.items())
    data = ("\r\n".join(headers) + "\r\n\r\n").encode("latin-1")
    return data + (body if include_body else b"")


def static_response(path: str, method: str) -> bytes:
    parsed = urlsplit(path)
    route = unquote(parsed.path)
    if route == "/health":
        body = json.dumps({"ok": True}).encode()
        return http_response("200 OK", body, "application/json; charset=utf-8")

    root = _static_root()
    if route == "/static/account.js":
        candidate = (root / "static" / "account.js").resolve()
        if not candidate.is_file():
            return http_response("404 Not Found", b"Not found")
    else:
        if route in ("/", "/index.html"):
            relative = "index.html"
        else:
            relative = route.lstrip("/")
            if not relative or relative.startswith(".") or ".." in Path(relative).parts:
                return http_response("404 Not Found", b"Not found")
        static_dir = (root / "tanki" / "static").resolve()
        candidate = (static_dir / relative).resolve()
        try:
            candidate.relative_to(static_dir)
        except ValueError:
            return http_response("404 Not Found", b"Not found")
        if not candidate.is_file():
            return http_response("404 Not Found", b"Not found")

    body = candidate.read_bytes()
    content_type = mimetypes.guess_type(candidate.name)[0] or "application/octet-stream"
    if content_type.startswith("text/") or content_type in (
        "application/javascript",
        "application/json",
    ):
        content_type += "; charset=utf-8"
    return http_response(
        "200 OK",
        body,
        content_type,
        include_body=method != "HEAD",
    )


def encode_frame(opcode: int, payload: bytes) -> bytes:
    header = bytearray([0x80 | opcode])
    length = len(payload)
    if length < 126:
        header.append(length)
    elif length < 65536:
        header.append(126)
        header.extend(struct.pack("!H", length))
    else:
        header.append(127)
        header.extend(struct.pack("!Q", length))
    return bytes(header) + payload


class WebSocketConnection:
    """Одно WebSocket-соединение с очередью отправки."""

    def __init__(
        self,
        hub: "Hub",
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
    ):
        self.hub = hub
        self.reader = reader
        self.writer = writer
        self.queue: asyncio.Queue[bytes | None] = asyncio.Queue(maxsize=300)
        self.closed = False
        self.writer_task = asyncio.create_task(self._writer_loop())
        self.room_code: str | None = None
        self.token: str | None = None
        self.player_id: str | None = None
        self.rate_start = time.monotonic()
        self.rate_count = 0
        self.rate_warned = False

    async def _writer_loop(self) -> None:
        try:
            while True:
                frame = await self.queue.get()
                if frame is None:
                    break
                self.writer.write(frame)
                await self.writer.drain()
        except (ConnectionError, asyncio.CancelledError, OSError):
            pass
        finally:
            try:
                self.writer.close()
                await self.writer.wait_closed()
            except (ConnectionError, OSError):
                pass

    def send_json(self, payload: dict[str, Any]) -> None:
        if self.closed:
            return
        data = json.dumps(
            payload, ensure_ascii=False, separators=(",", ":")
        ).encode("utf-8")
        try:
            self.queue.put_nowait(encode_frame(0x1, data))
        except asyncio.QueueFull:
            log("Клиент не успевает читать данные, отключаю")
            self.close_now()

    def send_pong(self, payload: bytes) -> None:
        if self.closed:
            return
        try:
            self.queue.put_nowait(encode_frame(0xA, payload))
        except asyncio.QueueFull:
            self.close_now()

    def close_now(self) -> None:
        if self.closed:
            return
        self.closed = True
        try:
            self.writer.close()
        except OSError:
            pass

    async def close(self, code: int = 1000, reason: str = "") -> None:
        if self.closed:
            return
        self.closed = True
        payload = struct.pack("!H", code) + reason.encode("utf-8")[:120]
        try:
            self.queue.put_nowait(encode_frame(0x8, payload))
            self.queue.put_nowait(None)
        except asyncio.QueueFull:
            self.close_now()

    async def _read_exact(self, size: int) -> bytes:
        return await self.reader.readexactly(size)

    async def _read_frame(self) -> tuple[bool, int, bytes] | None:
        first = await self._read_exact(2)
        byte1, byte2 = first[0], first[1]
        fin = bool(byte1 & 0x80)
        opcode = byte1 & 0x0F
        if byte1 & 0x70:
            raise ValueError("RSV bits are not supported")
        masked = bool(byte2 & 0x80)
        length = byte2 & 0x7F
        if length == 126:
            length = struct.unpack("!H", await self._read_exact(2))[0]
        elif length == 127:
            length = struct.unpack("!Q", await self._read_exact(8))[0]
        if length > MAX_FRAME:
            raise ValueError("Frame is too large")
        if not masked:
            raise ValueError("Client frames must be masked")
        mask = await self._read_exact(4)
        payload = bytearray(await self._read_exact(length))
        for index in range(length):
            payload[index] ^= mask[index % 4]
        return fin, opcode, bytes(payload)

    async def run(self) -> None:
        fragments = bytearray()
        fragment_opcode: int | None = None
        try:
            while not self.closed:
                frame = await self._read_frame()
                if frame is None:
                    break
                fin, opcode, payload = frame
                if opcode == 0x8:  # close
                    break
                if opcode == 0x9:  # ping
                    self.send_pong(payload)
                    continue
                if opcode == 0xA:  # pong
                    continue
                if opcode == 0x2:  # binary не используется
                    await self.close(1003, "Only text messages are supported")
                    break
                if opcode in (0x1, 0x0):
                    if opcode == 0x1:
                        if fragment_opcode is not None:
                            raise ValueError("Unexpected text frame")
                        fragment_opcode = 0x1
                        fragments = bytearray(payload)
                    else:
                        if fragment_opcode is None:
                            raise ValueError("Unexpected continuation")
                        fragments.extend(payload)
                    if len(fragments) > MAX_MESSAGE:
                        await self.close(1009, "Message is too large")
                        break
                    if fin:
                        try:
                            text = fragments.decode("utf-8")
                        except UnicodeDecodeError:
                            await self.close(1007, "Invalid UTF-8")
                            break
                        fragments = bytearray()
                        fragment_opcode = None
                        await self.hub.handle_message(self, text)
                else:
                    raise ValueError("Unknown opcode")
        except (asyncio.IncompleteReadError, ConnectionError, OSError):
            pass
        except ValueError as exc:
            log(f"WebSocket protocol error: {exc}")
            try:
                await self.close(1002, "Protocol error")
            except Exception:  # noqa: BLE001
                pass
        finally:
            await self.close()
            self.hub.on_disconnect(self)
            try:
                await asyncio.wait_for(self.writer_task, timeout=1.5)
            except (asyncio.TimeoutError, asyncio.CancelledError):
                self.writer_task.cancel()

# ----------------------------------------------------------------------
# Комнаты и игроки
# ----------------------------------------------------------------------
@dataclass
class Player:
    id: str
    token: str
    name: str
    color: str
    ready: bool = False
    conn: WebSocketConnection | None = None
    disconnected_at: float | None = None
    bot: bool = False
    kills: int = 0
    deaths: int = 0

    @property
    def connected(self) -> bool:
        if self.bot:
            return True
        return self.conn is not None and not self.conn.closed


class Room:
    def __init__(
        self,
        hub: "Hub",
        code: str,
        name: str = "Арена",
        control_mode: str = "mouse",
        map_id: str = DEFAULT_MAP_ID,
    ):
        self.hub = hub
        self.code = code
        self.name = name
        self.control_mode = control_mode if control_mode in CONTROL_MODES else "mouse"
        self.map_id = normalize_map_id(map_id)
        self.players: dict[str, Player] = {}
        self.order: list[str] = []
        self.state = "lobby"
        self.world: World | None = None
        self.match_number = 0
        self.result: dict[str, Any] | None = None
        self.brains: dict[str, BotBrain] = {}
        self.countdown_ticks = 0
        self.last_countdown_second = 0
        self.countdown_return_state = "lobby"
        self.created_at = time.monotonic()
        self.last_activity = self.created_at

    # -------------------------- участники --------------------------
    def player_list(self) -> list[Player]:
        return [self.players[token] for token in self.order if token in self.players]

    def human_players(self) -> list[Player]:
        return [p for p in self.player_list() if not p.bot]

    def find_by_id(self, player_id: str) -> Player | None:
        for player in self.players.values():
            if player.id == player_id:
                return player
        return None

    def host(self) -> Player | None:
        humans = self.human_players()
        return humans[0] if humans else None

    def _unique_name(self, raw: str) -> str:
        base = "".join(ch for ch in raw if ch.isprintable()).strip()[:MAX_NAME] or "Игрок"
        names = {p.name.casefold() for p in self.players.values()}
        if base.casefold() not in names:
            return base
        for index in range(2, 100):
            suffix = f" {index}"
            candidate = base[: max(1, MAX_NAME - len(suffix))] + suffix
            if candidate.casefold() not in names:
                return candidate
        return base

    def _pick_color(self) -> str:
        used = {player.color for player in self.players.values()}
        for color in COLORS:
            if color not in used:
                return color
        return COLORS[len(self.players) % len(COLORS)]

    def add_player(
        self, token: str, name: str, conn: WebSocketConnection
    ) -> tuple[Player | None, str | None]:
        existing = self.players.get(token)
        if existing is not None:
            old = existing.conn
            existing.conn = conn
            existing.disconnected_at = None
            if old is not None and old is not conn:
                old.close_now()
            self.last_activity = time.monotonic()
            return existing, None
        if len(self.players) >= MAX_PLAYERS:
            return None, "В комнате уже 4 участника."
        player = Player(
            id=secrets.token_hex(6),
            token=token,
            name=self._unique_name(name),
            color=self._pick_color(),
            conn=conn,
            ready=False,
        )
        self.players[token] = player
        self.order.append(token)
        self.last_activity = time.monotonic()
        return player, None

    def remove_player(self, player: Player, intentional: bool = False) -> None:
        if player.token not in self.players:
            return
        if self.world is not None and self.state == "playing":
            if self.world.tank_by_id(player.id) is not None:
                self.world.remove_player(player.id)
        del self.players[player.token]
        if player.token in self.order:
            self.order.remove(player.token)
        self.brains.pop(player.id, None)
        if player.conn is not None:
            player.conn.room_code = None
            player.conn.token = None
            player.conn.player_id = None
            player.conn = None
        if self.state == "countdown":
            self.cancel_countdown()
        self.last_activity = time.monotonic()
        if not self.human_players():
            self.hub.delete_room(self.code)
            return
        if self.state == "playing" and self.world is not None:
            self.send_snapshot()
            if self.world.finished:
                self.finish_match()
                return
        self.broadcast_lobby()
        self.hub.broadcast_room_list()

    # -------------------------- боты --------------------------
    def add_bot(self) -> tuple[Player | None, str | None]:
        if self.state not in ("lobby", "results"):
            return None, "Ботов можно добавлять только в лобби или между матчами."
        if len(self.players) >= MAX_PLAYERS:
            return None, "В комнате уже 4 участника."
        if sum(1 for p in self.players.values() if p.bot) >= 3:
            return None, "Можно добавить не больше 3 ботов."
        player = Player(
            id=secrets.token_hex(6),
            token="bot-" + secrets.token_hex(6),
            name="",
            color=self._pick_color(),
            ready=True,
            bot=True,
        )
        player.name = self._unique_name(f"Бот {secrets.randbelow(900) + 100}")
        self.players[player.token] = player
        self.order.append(player.token)
        self.last_activity = time.monotonic()
        log(f"Комната {self.code}: добавлен {player.name}")
        self.broadcast_lobby()
        self.hub.broadcast_room_list()
        return player, None

    def remove_bot(self, bot_id: Any) -> str | None:
        if self.state not in ("lobby", "results"):
            return "Нельзя убрать бота во время матча."
        if not isinstance(bot_id, str):
            return "Бот не найден."
        player = self.find_by_id(bot_id)
        if player is None or not player.bot:
            return "Бот не найден."
        name = player.name
        self.remove_player(player, intentional=True)
        if self.code in self.hub.rooms:
            log(f"Комната {self.code}: удалён бот {name}")
        return None

    # -------------------------- представление --------------------------
    def _player_payload(self, player: Player) -> dict[str, Any]:
        return {
            "id": player.id,
            "name": player.name,
            "color": player.color,
            "ready": True if player.bot else player.ready,
            "connected": player.connected,
            "isBot": player.bot,
            "kills": player.kills,
            "deaths": player.deaths,
        }

    def lobby_payload(self, viewer: Player) -> dict[str, Any]:
        host = self.host()
        return {
            "type": "lobby",
            "room": self.code,
            "name": self.name,
            "state": self.state,
            "you": viewer.id,
            "hostId": host.id if host else None,
            "players": [self._player_payload(p) for p in self.player_list()],
            "countdown": (
                max(0, math.ceil(self.countdown_ticks / 30))
                if self.state == "countdown"
                else 0
            ),
            "matchNumber": self.match_number,
            "controlMode": self.control_mode,
            "mapId": self.map_id,
            "mapName": MAPS[self.map_id].name,
            "maps": map_catalog(),
            "targetKills": TARGET_KILLS,
            "maxPlayers": MAX_PLAYERS,
        }

    def match_start_payload(self) -> dict[str, Any]:
        host = self.host()
        return {
            "type": "match_start",
            "match": self.match_number,
            "controlMode": self.control_mode,
            "mapId": self.map_id,
            "mapName": MAPS[self.map_id].name,
            "targetKills": TARGET_KILLS,
            "hostId": host.id if host else None,
            "players": [
                {
                    "id": p.id,
                    "name": p.name,
                    "color": p.color,
                    "isBot": p.bot,
                }
                for p in self.player_list()
            ],
        }

    def broadcast(self, payload: dict[str, Any]) -> None:
        for player in self.player_list():
            if player.conn is not None:
                player.conn.send_json(payload)

    def broadcast_lobby(self) -> None:
        for player in self.player_list():
            if player.conn is not None:
                player.conn.send_json(self.lobby_payload(player))

    def send_snapshot(self, player: Player | None = None) -> None:
        if self.world is None:
            return
        payload = {"type": "snapshot", **self.world.snapshot()}
        if player is not None:
            if player.conn is not None:
                player.conn.send_json(payload)
        else:
            self.broadcast(payload)

    # -------------------------- ход матча --------------------------
    def all_ready(self) -> bool:
        players = self.player_list()
        humans = [p for p in players if not p.bot]
        return (
            2 <= len(players) <= MAX_PLAYERS
            and len(humans) >= 1
            and all(p.connected and (p.bot or p.ready) for p in players)
        )

    def maybe_start_countdown(self) -> None:
        if self.state not in ("lobby", "results") or not self.all_ready():
            return
        self.countdown_return_state = self.state
        self.state = "countdown"
        self.countdown_ticks = max(1, int(self.hub.countdown_seconds * 30))
        self.last_countdown_second = max(1, math.ceil(self.countdown_ticks / 30))
        self.broadcast_lobby()
        self.hub.broadcast_room_list()

    def cancel_countdown(self) -> None:
        if self.state != "countdown":
            return
        self.state = self.countdown_return_state
        self.countdown_ticks = 0
        self.last_countdown_second = 0
        self.broadcast_lobby()
        self.hub.broadcast_room_list()

    def start_match(self) -> None:
        if self.state != "countdown" or not self.all_ready():
            return
        self.match_number += 1
        specs = [
            PlayerSpec(id=p.id, name=p.name, color=p.color, is_bot=p.bot)
            for p in self.player_list()
        ]
        for player in self.players.values():
            player.kills = 0
            player.deaths = 0
            player.ready = player.bot
        self.result = None
        self.world = World(
            specs,
            control_mode=self.control_mode,
            target_kills=TARGET_KILLS,
            seed=secrets.randbits(64),
            map_id=self.map_id,
        )
        self.brains = {
            p.id: BotBrain(p.id, rng=random.Random(secrets.randbits(64)))
            for p in self.player_list()
            if p.bot
        }
        self.state = "playing"
        self.countdown_ticks = 0
        self.last_countdown_second = 0
        self.last_activity = time.monotonic()
        log(f"Комната {self.code}: старт матча {self.match_number}")
        self.broadcast(self.match_start_payload())
        self.send_snapshot()
        self.hub.broadcast_room_list()

    def finish_match(self) -> None:
        if self.world is None or self.state != "playing" or self.result is not None:
            return
        world = self.world
        winner = world.tank_by_id(world.winner_id) if world.winner_id else None
        standings = world.standings()
        for row in standings:
            player = self.find_by_id(row["id"])
            if player is not None:
                player.kills = row["kills"]
                player.deaths = row["deaths"]
        host = self.host()
        self.result = {
            "type": "match_over",
            "match": self.match_number,
            "winner": (
                {
                    "id": winner.id,
                    "name": winner.name,
                    "color": winner.color,
                    "kills": winner.kills,
                }
                if winner is not None
                else None
            ),
            "standings": standings,
            "controlMode": self.control_mode,
            "mapId": self.map_id,
            "mapName": MAPS[self.map_id].name,
            "targetKills": TARGET_KILLS,
            "duration": round(world.time, 2),
            "hostId": host.id if host else None,
        }
        self.state = "results"
        self.brains.clear()
        for player in self.players.values():
            player.ready = player.bot
        self.last_activity = time.monotonic()
        log(
            f"Комната {self.code}: конец матча {self.match_number}, "
            f"победитель={winner.name if winner else 'ничья'}"
        )
        self.broadcast(self.result)
        self.broadcast_lobby()
        self.hub.broadcast_room_list()

    def _cleanup_disconnected(self, now: float) -> None:
        for player in list(self.players.values()):
            if (
                player.conn is None
                and not player.bot
                and player.disconnected_at is not None
                and now - player.disconnected_at >= self.hub.disconnect_grace
            ):
                log(f"Комната {self.code}: игрок {player.name} отключён по таймауту")
                self.remove_player(player, intentional=False)
                if self.code not in self.hub.rooms:
                    return

    def tick(self) -> None:
        now = time.monotonic()
        self._cleanup_disconnected(now)
        if not self.players:
            return

        if self.state == "countdown":
            if not self.all_ready():
                self.cancel_countdown()
                return
            self.countdown_ticks -= 1
            second = max(1, math.ceil(self.countdown_ticks / 30))
            if second != self.last_countdown_second:
                self.last_countdown_second = second
                if second > 0:
                    self.broadcast_lobby()
            if self.countdown_ticks <= 0:
                self.start_match()
            return

        if self.state == "playing":
            if self.world is None:
                return
            update_bots(self.world, self.brains)
            self.world.step(DT)
            self.send_snapshot()
            if self.world.finished:
                self.finish_match()
            return

        self.maybe_start_countdown()


class Hub:
    def __init__(
        self,
        countdown_seconds: float = COUNTDOWN_SECONDS,
        disconnect_grace: float = DISCONNECT_GRACE,
        base_path: str = "",
    ):
        base = (base_path or "").strip("/")
        self.base_path = f"/{base}" if base else ""
        self.rooms: dict[str, Room] = {}
        self.connections: set[WebSocketConnection] = set()
        self.countdown_seconds = countdown_seconds
        self.disconnect_grace = disconnect_grace
        self.rng = random.Random()
        self._game_task: asyncio.Task | None = None

    def local_target(self, target: str) -> str | None:
        """Переписывает путь с префиксом игры в путь внутри её приложения."""
        if not self.base_path:
            return target
        parsed = urlsplit(target)
        path = parsed.path
        if path == self.base_path:
            path = "/"
        elif path.startswith(self.base_path + "/"):
            path = path[len(self.base_path):]
        else:
            return None
        query = f"?{parsed.query}" if parsed.query else ""
        return path + query

    async def handle_connection(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        try:
            request = await read_http_request(reader)
            if request is None:
                writer.close()
                return
            method, target, headers = request
            local = self.local_target(target)
            if local is None:
                writer.write(http_response("404 Not Found", b"Not found"))
                await writer.drain()
                return
            target = local
            route = urlsplit(target).path
            if route == "/api/status":
                payload = json.dumps(
                    self.status(), ensure_ascii=False, separators=(",", ":")
                ).encode("utf-8")
                writer.write(
                    http_response("200 OK", payload, "application/json; charset=utf-8")
                )
                await writer.drain()
                writer.close()
                return
            upgrade = headers.get("upgrade", "").lower()
            if upgrade == "websocket" and route == "/ws":
                key = headers.get("sec-websocket-key", "")
                version = headers.get("sec-websocket-version", "")
                if not key or version != "13":
                    writer.write(http_response("400 Bad Request", b"Bad WebSocket request"))
                    await writer.drain()
                    writer.close()
                    return
                accept = base64.b64encode(
                    hashlib.sha1((key + WS_GUID).encode()).digest()
                ).decode()
                response = (
                    "HTTP/1.1 101 Switching Protocols\r\n"
                    "Upgrade: websocket\r\n"
                    "Connection: Upgrade\r\n"
                    f"Sec-WebSocket-Accept: {accept}\r\n\r\n"
                ).encode()
                writer.write(response)
                await writer.drain()
                conn = WebSocketConnection(self, reader, writer)
                self.connections.add(conn)
                self.send_room_list(conn)
                try:
                    await conn.run()
                finally:
                    self.connections.discard(conn)
                return
            if method not in ("GET", "HEAD"):
                writer.write(http_response("405 Method Not Allowed", b"Only GET is allowed"))
            else:
                writer.write(static_response(target, method))
            await writer.drain()
        except (ConnectionError, OSError, asyncio.CancelledError):
            pass
        finally:
            try:
                writer.close()
                await writer.wait_closed()
            except (ConnectionError, OSError):
                pass

    async def game_loop(self) -> None:
        next_tick = asyncio.get_running_loop().time()
        while True:
            next_tick += TICK_INTERVAL
            delay = next_tick - asyncio.get_running_loop().time()
            if delay > 0:
                await asyncio.sleep(delay)
            else:
                next_tick = asyncio.get_running_loop().time()
            for room in list(self.rooms.values()):
                try:
                    room.tick()
                except Exception as exc:  # noqa: BLE001
                    log(f"Ошибка в комнате {room.code}: {exc!r}")

    def status(self) -> dict:
        task = self._game_task
        return {
            "ok": True,
            "tickTaskDone": bool(task is not None and task.done()),
            "rooms": [
                {
                    "code": room.code,
                    "name": room.name,
                    "state": room.state,
                    "match": room.match_number,
                    "controlMode": room.control_mode,
                    "mapId": room.map_id,
                    "mapName": MAPS[room.map_id].name,
                    "players": [
                        {
                            "name": player.name,
                            "connected": player.connected,
                            "ready": True if player.bot else player.ready,
                            "isBot": player.bot,
                        }
                        for player in room.player_list()
                    ],
                }
                for room in self.rooms.values()
            ],
        }

    def start(self) -> None:
        if self._game_task is None:
            self._game_task = asyncio.create_task(self.game_loop())

    async def stop(self) -> None:
        if self._game_task is not None:
            self._game_task.cancel()
            try:
                await self._game_task
            except asyncio.CancelledError:
                pass
            self._game_task = None
        for conn in list(self.connections):
            await conn.close()
        self.connections.clear()

    # -------------------------- комнаты --------------------------
    def new_room_code(self) -> str:
        for _ in range(200):
            code = "".join(secrets.choice(ROOM_CODE_CHARS) for _ in range(4))
            if code not in self.rooms:
                return code
        raise RuntimeError("Не удалось создать код комнаты")

    def _clean_room_name(self, raw: Any) -> str:
        if not isinstance(raw, str):
            return "Арена"
        name = "".join(ch for ch in raw if ch.isprintable())
        name = " ".join(name.split())
        return name[:MAX_ROOM_NAME] or "Арена"

    def _unique_room_name(self, raw: Any) -> str:
        base = self._clean_room_name(raw)
        existing = {room.name.casefold() for room in self.rooms.values()}
        if base.casefold() not in existing:
            return base
        for index in range(2, 1000):
            suffix = f" {index}"
            candidate = base[: max(1, MAX_ROOM_NAME - len(suffix))] + suffix
            if candidate.casefold() not in existing:
                return candidate
        return base

    def room_summaries(self) -> list[dict[str, Any]]:
        rank = {"lobby": 0, "results": 1, "countdown": 2, "playing": 3}
        summaries = [
            {
                "code": room.code,
                "name": room.name,
                "state": room.state,
                "players": len(room.players),
                "maxPlayers": MAX_PLAYERS,
                "match": room.match_number,
                "controlMode": room.control_mode,
                "mapId": room.map_id,
                "mapName": MAPS[room.map_id].name,
                "joinable": room.state != "playing" and len(room.players) < MAX_PLAYERS,
            }
            for room in self.rooms.values()
        ]
        summaries.sort(key=lambda item: (rank.get(item["state"], 4), item["name"].casefold()))
        return summaries

    def send_room_list(self, conn: WebSocketConnection) -> None:
        if conn.closed:
            return
        conn.send_json(
            {
                "type": "rooms",
                "rooms": self.room_summaries(),
                "maps": map_catalog(),
            }
        )

    def broadcast_room_list(self) -> None:
        payload = {
            "type": "rooms",
            "rooms": self.room_summaries(),
            "maps": map_catalog(),
        }
        for conn in list(self.connections):
            if conn.closed or conn.room_code is not None:
                continue
            conn.send_json(payload)

    def delete_room(self, code: str) -> None:
        if code in self.rooms:
            del self.rooms[code]
            log(f"Комната {code} закрыта")
            self.broadcast_room_list()

    def leave_current_room(self, conn: WebSocketConnection, intentional: bool = True) -> None:
        code = conn.room_code
        if code is None:
            return
        room = self.rooms.get(code)
        if room is not None and conn.token is not None:
            player = room.players.get(conn.token)
            if player is not None and player.conn is conn:
                room.remove_player(player, intentional=intentional)
        conn.room_code = None
        conn.token = None
        conn.player_id = None

    def on_disconnect(self, conn: WebSocketConnection) -> None:
        code = conn.room_code
        if code is None:
            return
        room = self.rooms.get(code)
        if room is None or conn.token is None:
            return
        player = room.players.get(conn.token)
        if player is None or player.conn is not conn:
            return
        player.conn = None
        player.disconnected_at = time.monotonic()
        player.ready = False
        if room.state == "countdown":
            room.cancel_countdown()
        log(f"Комната {code}: {player.name} потерял связь")
        room.broadcast_lobby()

    # -------------------------- сообщения --------------------------
    def _send_error(self, conn: WebSocketConnection, message: str) -> None:
        conn.send_json({"type": "error", "message": message})

    def _validate_token(self, raw: Any) -> str | None:
        if not isinstance(raw, str):
            return None
        token = raw.strip()
        if not (8 <= len(token) <= 64):
            return None
        if not all(ch.isalnum() or ch in "-_" for ch in token):
            return None
        return token

    def _clean_name(self, raw: Any) -> str:
        if not isinstance(raw, str):
            return "Игрок"
        name = "".join(ch for ch in raw if ch.isprintable()).strip()
        return name[:MAX_NAME] or "Игрок"

    async def handle_message(self, conn: WebSocketConnection, text: str) -> None:
        now = time.monotonic()
        if now - conn.rate_start >= 1.0:
            conn.rate_start = now
            conn.rate_count = 0
        conn.rate_count += 1
        if conn.rate_count > 120:
            return
        try:
            message = json.loads(text)
        except (ValueError, TypeError):
            self._send_error(conn, "Некорректное сообщение.")
            return
        if not isinstance(message, dict):
            self._send_error(conn, "Некорректное сообщение.")
            return
        kind = message.get("type")
        if kind == "ping":
            conn.send_json({"type": "pong", "t": message.get("t")})
            return
        if kind == "create":
            self._handle_create(conn, message)
            return
        if kind == "join":
            self._handle_join(conn, message)
            return
        if kind == "leave":
            left_room = conn.room_code
            self.leave_current_room(conn, intentional=True)
            conn.send_json({"type": "left", "room": left_room})
            return
        if kind in ("add_bot", "remove_bot", "ready", "input", "set_mode", "set_map"):
            room = self.rooms.get(conn.room_code or "")
            if room is None or conn.token is None:
                self._send_error(conn, "Вы не в комнате.")
                return
            player = room.players.get(conn.token)
            if player is None or player.conn is not conn:
                self._send_error(conn, "Игрок не найден.")
                return
            if kind == "add_bot":
                _, error = room.add_bot()
                if error:
                    self._send_error(conn, error)
                return
            if kind == "remove_bot":
                error = room.remove_bot(message.get("botId"))
                if error:
                    self._send_error(conn, error)
                return
            if kind == "ready":
                if room.state not in ("lobby", "results", "countdown"):
                    return
                player.ready = bool(message.get("ready"))
                if room.state == "countdown" and not room.all_ready():
                    room.cancel_countdown()
                else:
                    room.broadcast_lobby()
                return
            if kind == "set_mode":
                if room.state not in ("lobby", "results"):
                    self._send_error(conn, "Схему управления можно менять только в лобби.")
                    return
                host = room.host()
                if host is None or host.id != player.id:
                    self._send_error(conn, "Менять схему управления может только хост.")
                    return
                mode = message.get("controlMode")
                if mode not in CONTROL_MODES:
                    self._send_error(conn, "Неизвестная схема управления.")
                    return
                room.control_mode = mode
                room.broadcast_lobby()
                self.broadcast_room_list()
                return
            if kind == "set_map":
                if room.state not in ("lobby", "results"):
                    self._send_error(conn, "Карту можно менять только в лобби или между матчами.")
                    return
                host = room.host()
                if host is None or host.id != player.id:
                    self._send_error(conn, "Менять карту может только хост.")
                    return
                raw_map = message.get("mapId")
                if not isinstance(raw_map, str) or raw_map.strip().lower() not in MAPS:
                    self._send_error(conn, "Неизвестная карта.")
                    return
                room.map_id = normalize_map_id(raw_map)
                room.broadcast_lobby()
                self.broadcast_room_list()
                return
            if kind == "input":
                if room.state == "playing" and room.world is not None:
                    if room.world.tank_by_id(player.id) is not None:
                        room.world.set_input(player.id, message.get("input", message))
                return
        self._send_error(conn, "Неизвестная команда.")


    def _account_name(self, message: dict[str, Any]) -> str | None:
        """Имя из JWT аккаунта, если клиент прислал действующий токен."""
        token = message.get("authToken") or message.get("accountToken")
        verifier = getattr(self, "verify_account_token", None)
        if not isinstance(token, str) or not token or not callable(verifier):
            return None
        try:
            user = verifier(token)
        except Exception:  # noqa: BLE001
            return None
        if isinstance(user, dict) and isinstance(user.get("username"), str):
            return self._clean_name(user["username"])
        return None

    def _handle_create(self, conn: WebSocketConnection, message: dict[str, Any]) -> None:
        if len(self.rooms) >= MAX_ROOMS:
            self._send_error(conn, "Сервер перегружен комнатами. Попробуйте позже.")
            return
        token = self._validate_token(message.get("token"))
        if token is None:
            self._send_error(conn, "Некорректный идентификатор игрока.")
            return
        self.leave_current_room(conn, intentional=True)
        code = self.new_room_code()
        mode = message.get("controlMode", "mouse")
        room = Room(
            self,
            code,
            self._unique_room_name(message.get("roomName")),
            control_mode=mode,
            map_id=message.get("mapId", DEFAULT_MAP_ID),
        )
        self.rooms[code] = room
        player, error = room.add_player(
            token, self._account_name(message) or self._clean_name(message.get("name")), conn
        )
        if error is not None or player is None:
            self.delete_room(code)
            self._send_error(conn, error or "Не удалось создать комнату.")
            return
        conn.room_code = code
        conn.token = token
        conn.player_id = player.id
        log(f"Комната {code}: создана игроком {player.name}")
        conn.send_json(
            {
                "type": "joined",
                "room": code,
                "name": room.name,
                "playerId": player.id,
                "state": room.state,
            }
        )
        room.broadcast_lobby()
        self.broadcast_room_list()

    def _handle_join(self, conn: WebSocketConnection, message: dict[str, Any]) -> None:
        raw_code = message.get("room")
        if not isinstance(raw_code, str):
            self._send_error(conn, "Введите код комнаты.")
            return
        code = raw_code.strip().upper()
        room = self.rooms.get(code)
        if room is None:
            self._send_error(conn, "Комната не найдена.")
            return
        token = self._validate_token(message.get("token"))
        if token is None:
            self._send_error(conn, "Некорректный идентификатор игрока.")
            return
        self.leave_current_room(conn, intentional=True)
        player, error = room.add_player(
            token, self._account_name(message) or self._clean_name(message.get("name")), conn
        )
        if error is not None or player is None:
            self._send_error(conn, error or "Не удалось войти в комнату.")
            return
        conn.room_code = code
        conn.token = token
        conn.player_id = player.id
        log(f"Комната {code}: вошёл {player.name}")
        conn.send_json(
            {
                "type": "joined",
                "room": code,
                "name": room.name,
                "playerId": player.id,
                "state": room.state,
            }
        )
        conn.send_json(room.lobby_payload(player))
        if room.state == "playing" and room.world is not None:
            if room.world.tank_by_id(player.id) is None:
                conn.send_json({"type": "waiting", "message": "Вы вступите в следующий матч."})
            conn.send_json(room.match_start_payload())
            room.send_snapshot(player)
        elif room.state == "results" and room.result is not None:
            conn.send_json(room.result)
            if room.world is not None:
                room.send_snapshot(player)
        room.broadcast_lobby()
        self.broadcast_room_list()


# ----------------------------------------------------------------------
# Запуск
# ----------------------------------------------------------------------
def lan_addresses() -> list[str]:
    addresses: set[str] = set()
    try:
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            probe.connect(("8.8.8.8", 80))
            ip = probe.getsockname()[0]
            if ip and not ip.startswith("127."):
                addresses.add(ip)
        finally:
            probe.close()
    except OSError:
        pass
    try:
        for info in socket.getaddrinfo(
            socket.gethostname(), None, socket.AF_INET, socket.SOCK_STREAM
        ):
            ip = info[4][0]
            if ip and not ip.startswith("127."):
                addresses.add(ip)
    except OSError:
        pass
    return sorted(addresses)


async def run_server(host: str, port: int) -> None:
    hub = Hub()
    hub.start()
    try:
        server = await asyncio.start_server(hub.handle_connection, host, port)
    except OSError as exc:
        log(f"Не удалось открыть порт {port}: {exc}")
        log("Попробуйте другой порт: python3 server.py --port 8080")
        await hub.stop()
        raise SystemExit(1) from exc
    addresses = lan_addresses()
    log("Танчики по локальной сети — сервер запущен")
    log(f"Локально:  http://localhost:{port}")
    loopback_only = host in ("localhost", "::1") or host.startswith("127.")
    if loopback_only:
        log("Внимание: сервер слушает только этот компьютер.")
        log("Другие устройства не смогут подключиться, пока вы запускаете его с --host 127.0.0.1.")
    else:
        for address in addresses:
            log(f"По сети:   http://{address}:{port}")
        if addresses:
            log(f"Проверка:  http://{addresses[0]}:{port}/health")
        else:
            log("Локальный IP не определён. Узнайте его командой `hostname -I`.")
    log("Остановка: Ctrl+C")
    try:
        async with server:
            await server.serve_forever()
    except asyncio.CancelledError:
        pass
    finally:
        server.close()
        await server.wait_closed()
        await hub.stop()


def main() -> None:
    parser = argparse.ArgumentParser(description="Локальный сервер «Танчики»")
    parser.add_argument("--host", default="0.0.0.0", help="адрес прослушивания")
    parser.add_argument("--port", type=int, default=27413, help="порт (по умолчанию 27413)")
    args = parser.parse_args()
    try:
        asyncio.run(run_server(args.host, args.port))
    except KeyboardInterrupt:
        print()


if __name__ == "__main__":
    main()
