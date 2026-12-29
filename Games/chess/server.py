#!/usr/bin/env python3
"""Шахматы по локальной сети: WebSocket-комнаты, лобби и синхронизация ходов.

Сервер использует только стандартную библиотеку Python. Он раздаёт статику
игры (``index.html``, ``engine.js``, ``app.js`` ...), держит комнаты с кодами и
пересылает ходы между двумя игроками. Офлайн-режимы (компьютер и игра вдвоём
за одним устройством) продолжают работать без сервера.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import hashlib
import json
import mimetypes
import os
import secrets
import struct
import time
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit

HERE = Path(__file__).resolve().parent
STATIC_ROOT_OVERRIDE: Path | None = None


def _static_root() -> Path:
    if STATIC_ROOT_OVERRIDE is not None:
        return Path(STATIC_ROOT_OVERRIDE)
    env_root = os.environ.get("GAMES_STATIC_ROOT")
    if env_root:
        return Path(env_root).resolve()
    return HERE.parent


MAX_FRAME = 64 * 1024
MAX_MESSAGE = 16 * 1024
MAX_ROOMS = 128
MAX_NAME = 24
MAX_ROOM_NAME = 24
MAX_PLAYERS = 2
DISCONNECT_GRACE = 20.0
ROOM_CODE_CHARS = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"

START_BOARD = [
    "rnbqkbnr",
    "pppppppp",
    "........",
    "........",
    "........",
    "........",
    "PPPPPPPP",
    "RNBQKBNR",
]


def log(message: str) -> None:
    print(time.strftime("[%H:%M:%S]"), message, flush=True)


def board_from_rows() -> list[str]:
    board: list[str] = []
    for row in START_BOARD:
        board.extend(list(row))
    return board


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
        chess_dir = (root / "chess").resolve()
        candidate = (chess_dir / relative).resolve()
        try:
            candidate.relative_to(chess_dir)
        except ValueError:
            return http_response("404 Not Found", b"Not found")
        if candidate.is_dir():
            candidate = candidate / "index.html"
        if not candidate.is_file():
            return http_response("404 Not Found", b"Not found")
    body = candidate.read_bytes()
    content_type = mimetypes.guess_type(candidate.name)[0] or "application/octet-stream"
    if content_type.startswith("text/") or content_type in (
        "application/javascript",
        "application/json",
    ):
        content_type += "; charset=utf-8"
    return http_response("200 OK", body, content_type, include_body=method != "HEAD")


async def read_http_request(
    reader: asyncio.StreamReader,
) -> tuple[str, str, dict[str, str]] | None:
    try:
        raw = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), timeout=15)
    except (asyncio.TimeoutError, asyncio.IncompleteReadError, ConnectionError):
        return None
    except (asyncio.LimitOverrunError, OSError):
        return None
    if len(raw) > 64 * 1024:
        return None
    try:
        lines = raw.decode("latin-1").split("\r\n")
        method, target, _version = lines[0].split(" ", 2)
    except (UnicodeDecodeError, ValueError, IndexError):
        return None
    headers: dict[str, str] = {}
    for line in lines[1:]:
        key, sep, value = line.partition(":")
        if not sep:
            continue
        headers[key.strip().lower()] = value.strip()
    return method, target, headers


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


def encode_json(payload: dict[str, Any]) -> bytes:
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def clean_text(raw: Any, limit: int, fallback: str) -> str:
    if not isinstance(raw, str):
        return fallback
    text = " ".join("".join(ch for ch in raw if ch.isprintable()).split())
    return text[:limit] or fallback


def is_white(piece: str) -> bool:
    return piece != "." and piece.isupper()


def is_black(piece: str) -> bool:
    return piece != "." and piece.islower()


class Player:
    def __init__(self, token: str, name: str, color: str | None = None) -> None:
        self.token = token
        self.id = token
        self.name = name
        self.color = color
        self.ready = False
        self.conn: "WebSocketConnection | None" = None
        self.disconnected_at: float | None = None
        self.host = False

    @property
    def connected(self) -> bool:
        return self.conn is not None and not self.conn.closed

    def public(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "color": self.color,
            "ready": self.ready,
            "connected": self.connected,
            "host": self.host,
        }


class Room:
    def __init__(self, hub: "Hub", code: str, name: str, host_name: str) -> None:
        self.hub = hub
        self.code = code
        self.name = name
        self.players: list[Player] = []
        self.phase = "lobby"  # lobby | playing | finished
        self.board = board_from_rows()
        self.turn = "w"
        self.move_count = 0
        self.result: dict[str, Any] | None = None
        self.rematch_votes: set[str] = set()
        self.game_id = 0
        self.created_at = time.time()
        self.last_activity = time.monotonic()
        self._add_player(host_name, host=True)

    def _add_player(self, name: str, host: bool = False) -> Player:
        token = secrets.token_urlsafe(18)
        player = Player(token, name)
        player.host = host and not any(p.host for p in self.players)
        self.players.append(player)
        return player

    @property
    def host(self) -> Player | None:
        for player in self.players:
            if player.host:
                return player
        return self.players[0] if self.players else None

    def find_by_token(self, token: str | None) -> Player | None:
        if not token:
            return None
        for player in self.players:
            if secrets.compare_digest(player.token, token):
                return player
        return None

    def assign_colors(self, swap: bool = False) -> None:
        if len(self.players) < 2:
            return
        first, second = self.players[0], self.players[1]
        if swap:
            first.color, second.color = "b", "w"
        else:
            first.color, second.color = "w", "b"

    def reset_board(self) -> None:
        self.board = board_from_rows()
        self.turn = "w"
        self.move_count = 0
        self.result = None
        self.rematch_votes.clear()
        self.phase = "lobby"

    def to_dict(self, viewer: Player | None = None) -> dict[str, Any]:
        return {
            "code": self.code,
            "name": self.name,
            "phase": self.phase,
            "turn": self.turn,
            "moveCount": self.move_count,
            "gameId": self.game_id,
            "hostId": self.host.id if self.host else None,
            "players": [player.public() for player in self.players],
            "maxPlayers": MAX_PLAYERS,
            "result": self.result,
            "rematchVotes": sorted(self.rematch_votes),
            "you": viewer.id if viewer is not None else None,
        }

    def broadcast(self, payload: dict[str, Any], except_player: Player | None = None) -> None:
        data = encode_json(payload)
        for player in self.players:
            if player is except_player:
                continue
            conn = player.conn
            if conn is not None and not conn.closed:
                conn.send_encoded(data)

    def broadcast_room(self) -> None:
        for player in self.players:
            if player.connected:
                player.conn.send_json({"type": "room", "room": self.to_dict(player)})

    def apply_move(self, player: Player, raw_move: Any) -> dict[str, Any]:
        if self.phase != "playing":
            raise ValueError("Партия ещё не начата")
        if player.color is None or player.color != self.turn:
            raise ValueError("Сейчас ход соперника")
        if not isinstance(raw_move, dict):
            raise ValueError("Некорректный ход")
        try:
            src = int(raw_move.get("from"))
            dst = int(raw_move.get("to"))
        except (TypeError, ValueError):
            raise ValueError("Некорректный ход") from None
        if not (0 <= src < 64 and 0 <= dst < 64) or src == dst:
            raise ValueError("Некорректная клетка")
        piece = self.board[src]
        if piece == ".":
            raise ValueError("На исходной клетке нет фигуры")
        white = player.color == "w"
        if white and not is_white(piece):
            raise ValueError("Это не ваша фигура")
        if not white and not is_black(piece):
            raise ValueError("Это не ваша фигура")
        target = self.board[dst]
        if target != "." and (is_white(target) == white):
            raise ValueError("Нельзя взять свою фигуру")

        promotion = raw_move.get("promotion")
        move_out: dict[str, Any] = {"from": src, "to": dst}
        # Взятие на проходе: пешка идёт по диагонали на пустую клетку.
        if piece.upper() == "P":
            src_row, src_col = divmod(src, 8)
            dst_row, dst_col = divmod(dst, 8)
            if src_col != dst_col and target == ".":
                captured_sq = (dst_row + 1) * 8 + dst_col if white else (dst_row - 1) * 8 + dst_col
                captured = self.board[captured_sq]
                if captured.upper() == "P" and captured != ".":
                    self.board[captured_sq] = "."
                    move_out["captured"] = captured
            # Рокировка: король перемещается на две клетки.
        if piece.upper() == "K":
            src_col = src % 8
            dst_col = dst % 8
            if abs(dst_col - src_col) == 2:
                row = src // 8
                rook_from = row * 8 + (7 if dst_col == 6 else 0)
                rook_to = row * 8 + (5 if dst_col == 6 else 3)
                rook = self.board[rook_from]
                if rook.upper() == "R" and rook.isupper() == piece.isupper():
                    self.board[rook_to] = rook
                    self.board[rook_from] = "."
                    move_out["castle"] = True

        self.board[dst] = piece.upper() if promotion else piece
        if promotion in ("q", "r", "b", "n", "Q", "R", "B", "N"):
            promotion = str(promotion).lower()
            move_out["promotion"] = promotion
            self.board[dst] = promotion.upper() if white else promotion
        self.board[src] = "."
        # Если взята ладья — не оставляем битую рокировку на доске (не критично).
        if target != ".":
            move_out["captured"] = target
        self.turn = "b" if self.turn == "w" else "w"
        self.move_count += 1
        self.last_activity = time.monotonic()
        return move_out


def adjacent_host_restart(room: Room) -> None:
    """При отключении игрока партия возвращается в лобби."""
    room.reset_board()
    for player in room.players:
        player.ready = False
        player.color = None


class WebSocketConnection:
    def __init__(
        self,
        hub: "Hub",
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
    ) -> None:
        self.hub = hub
        self.reader = reader
        self.writer = writer
        self.queue: asyncio.Queue[bytes | None] = asyncio.Queue(maxsize=256)
        self.closed = False
        self.room_code: str | None = None
        self.player_token: str | None = None
        self.writer_task = asyncio.create_task(self._writer_loop())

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

    def send_encoded(self, data: bytes) -> None:
        if self.closed:
            return
        try:
            self.queue.put_nowait(encode_frame(0x1, data))
        except asyncio.QueueFull:
            self.close_now()

    def send_json(self, payload: dict[str, Any]) -> None:
        self.send_encoded(encode_json(payload))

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

    async def _read_frame(self) -> tuple[bool, int, bytes]:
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
                fin, opcode, payload = await self._read_frame()
                if opcode == 0x8:
                    break
                if opcode == 0x9:
                    self.send_pong(payload)
                    continue
                if opcode == 0xA:
                    continue
                if opcode == 0x2:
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


class Hub:
    def __init__(
        self,
        base_path: str = "",
        disconnect_grace: float = DISCONNECT_GRACE,
    ) -> None:
        base = (base_path or "").strip("/")
        self.base_path = f"/{base}" if base else ""
        self.rooms: dict[str, Room] = {}
        self.connections: set[WebSocketConnection] = set()
        self.disconnect_grace = disconnect_grace
        self._cleanup_task: asyncio.Task | None = None
        self._closed = False

    # ------------------------------------------------------------- HTTP
    def local_target(self, target: str) -> str | None:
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
                    http_response(
                        "200 OK", payload, "application/json; charset=utf-8"
                    )
                )
                await writer.drain()
                return

            if route == "/api/rooms" and method in ("GET", "HEAD"):
                payload = json.dumps(
                    {"ok": True, "rooms": self.room_summaries()},
                    ensure_ascii=False,
                    separators=(",", ":"),
                ).encode("utf-8")
                writer.write(
                    http_response(
                        "200 OK",
                        payload,
                        "application/json; charset=utf-8",
                        include_body=method != "HEAD",
                    )
                )
                await writer.drain()
                return

            upgrade = headers.get("upgrade", "").lower()
            if upgrade == "websocket" and route == "/ws":
                key = headers.get("sec-websocket-key", "")
                version = headers.get("sec-websocket-version", "")
                if not key or version != "13":
                    writer.write(
                        http_response("400 Bad Request", b"Bad WebSocket request")
                    )
                    await writer.drain()
                    return
                accept = base64.b64encode(
                    hashlib.sha1((key + WS_GUID).encode()).digest()
                ).decode()
                writer.write(
                    (
                        "HTTP/1.1 101 Switching Protocols\r\n"
                        "Upgrade: websocket\r\n"
                        "Connection: Upgrade\r\n"
                        f"Sec-WebSocket-Accept: {accept}\r\n"
                        "\r\n"
                    ).encode()
                )
                await writer.drain()
                conn = WebSocketConnection(self, reader, writer)
                self.connections.add(conn)
                conn.send_json({"type": "rooms", "rooms": self.room_summaries()})
                try:
                    await conn.run()
                finally:
                    self.connections.discard(conn)
                return

            if method not in ("GET", "HEAD"):
                writer.write(
                    http_response("405 Method Not Allowed", b"Only GET is allowed")
                )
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

    # ------------------------------------------------------------- комнаты
    def new_room_code(self) -> str:
        for _ in range(300):
            code = "".join(secrets.choice(ROOM_CODE_CHARS) for _ in range(4))
            if code not in self.rooms:
                return code
        raise RuntimeError("Не удалось создать код комнаты")

    def unique_room_name(self, raw: Any) -> str:
        base = clean_text(raw, MAX_ROOM_NAME, "Шахматы")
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
        rank = {"lobby": 0, "finished": 1, "playing": 2}
        items = []
        for room in self.rooms.values():
            items.append(
                {
                    "code": room.code,
                    "name": room.name,
                    "phase": room.phase,
                    "state": room.phase,
                    "players": len(room.players),
                    "maxPlayers": MAX_PLAYERS,
                    "joinable": room.phase != "playing" and len(room.players) < MAX_PLAYERS,
                }
            )
        items.sort(
            key=lambda item: (
                rank.get(item["phase"], 3),
                item["name"].casefold(),
                item["code"],
            )
        )
        return items

    def send_room_list(self, conn: WebSocketConnection) -> None:
        conn.send_json({"type": "rooms", "rooms": self.room_summaries()})

    def broadcast_rooms(self) -> None:
        data = encode_json({"type": "rooms", "rooms": self.room_summaries()})
        for conn in list(self.connections):
            if not conn.closed:
                conn.send_encoded(data)

    def status(self) -> dict[str, Any]:
        return {
            "ok": True,
            "rooms": [
                {
                    "code": room.code,
                    "name": room.name,
                    "phase": room.phase,
                    "players": [
                        {
                            "name": player.name,
                            "connected": player.connected,
                            "ready": player.ready,
                            "color": player.color,
                        }
                        for player in room.players
                    ],
                }
                for room in self.rooms.values()
            ],
        }

    def player_for_connection(self, conn: WebSocketConnection) -> tuple[Room, Player] | None:
        if not conn.room_code or not conn.player_token:
            return None
        room = self.rooms.get(conn.room_code)
        if room is None:
            conn.room_code = None
            conn.player_token = None
            return None
        player = room.find_by_token(conn.player_token)
        if player is None:
            conn.room_code = None
            conn.player_token = None
            return None
        return room, player

    def detach(self, conn: WebSocketConnection, notify: bool = True) -> tuple[Room, Player] | None:
        current = self.player_for_connection(conn)
        conn.room_code = None
        conn.player_token = None
        if current is None:
            return None
        room, player = current
        if player.conn is conn:
            player.conn = None
        if player.disconnected_at is None:
            player.disconnected_at = time.monotonic()
        if notify and room.phase == "playing":
            room.result = {
                "winner": None,
                "reason": "opponent_left",
                "text": "Соперник отключился — партия остановлена.",
            }
            room.phase = "lobby"
            for member in room.players:
                member.ready = False
                member.color = None
            room.reset_board()
        room.last_activity = time.monotonic()
        self.broadcast_rooms()
        room.broadcast_room()
        return room, player

    def on_disconnect(self, conn: WebSocketConnection) -> None:
        self.detach(conn, notify=True)

    def handle_message_sync(self, conn: WebSocketConnection, raw: str) -> None:
        try:
            message = json.loads(raw)
        except (ValueError, TypeError):
            conn.send_json({"type": "error", "message": "Некорректное сообщение"})
            return
        if not isinstance(message, dict):
            conn.send_json({"type": "error", "message": "Ожидался JSON-объект"})
            return
        kind = str(message.get("type", ""))
        try:
            if kind == "ping":
                conn.send_json({"type": "pong", "t": message.get("t")})
            elif kind == "list":
                conn.send_json({"type": "rooms", "rooms": self.room_summaries()})
            elif kind == "hello":
                self._handle_hello(conn, message)
            elif kind == "create":
                self._handle_create(conn, message)
            elif kind == "join":
                self._handle_join(conn, message)
            elif kind == "leave":
                self._handle_leave(conn)
            elif kind == "ready":
                self._handle_ready(conn, bool(message.get("ready")))
            elif kind == "start":
                self._handle_start(conn)
            elif kind == "move":
                self._handle_move(conn, message.get("move"))
            elif kind == "game_over":
                self._handle_game_over(conn, message.get("winner"), message.get("reason"))
            elif kind == "rematch":
                self._handle_rematch(conn)
            elif kind == "rename":
                pass
            else:
                conn.send_json({"type": "error", "message": "Неизвестное действие"})
        except ValueError as exc:
            conn.send_json({"type": "error", "message": str(exc)})
        except Exception as exc:  # noqa: BLE001
            log(f"Ошибка сообщения {kind}: {exc!r}")
            conn.send_json({"type": "error", "message": "Внутренняя ошибка сервера"})

    async def handle_message(self, conn: WebSocketConnection, raw: str) -> None:
        self.handle_message_sync(conn, raw)

    def _active_player(self, conn: WebSocketConnection) -> tuple[Room, Player]:
        current = self.player_for_connection(conn)
        if current is None:
            raise ValueError("Вы не в комнате")
        room, player = current
        room.last_activity = time.monotonic()
        return room, player

    def _handle_hello(self, conn: WebSocketConnection, message: dict[str, Any]) -> None:
        token = message.get("token")
        code = message.get("room")
        if isinstance(token, str) and isinstance(code, str):
            room = self.rooms.get(code.strip().upper())
            if room is not None:
                player = room.find_by_token(token)
                if player is not None:
                    if player.conn is not None and player.conn is not conn and not player.conn.closed:
                        old = player.conn
                        old.closed = True
                        try:
                            old.writer.close()
                        except OSError:
                            pass
                    player.conn = conn
                    player.disconnected_at = None
                    conn.room_code = room.code
                    conn.player_token = player.token
                    if room.phase == "lobby":
                        player.ready = False
                    conn.send_json(
                        {
                            "type": "joined",
                            "code": room.code,
                            "playerId": player.id,
                            "token": player.token,
                            "room": room.to_dict(player),
                            "reconnected": True,
                        }
                    )
                    room.broadcast_room()
                    self.broadcast_rooms()
                    return
        conn.send_json({"type": "hello_ok", "rooms": self.room_summaries()})

    def _account_name(self, message: dict[str, Any]) -> str | None:
        token = message.get("authToken") or message.get("accountToken")
        verifier = getattr(self, "verify_account_token", None)
        if not isinstance(token, str) or not token or not callable(verifier):
            return None
        try:
            user = verifier(token)
        except Exception:  # noqa: BLE001
            return None
        if isinstance(user, dict) and isinstance(user.get("username"), str):
            return clean_text(user["username"], MAX_NAME, "Игрок")
        return None

    def _handle_create(self, conn: WebSocketConnection, message: dict[str, Any]) -> None:
        if len(self.rooms) >= MAX_ROOMS:
            raise ValueError("Слишком много комнат, попробуйте позже")
        self.detach(conn, notify=True)
        name = self._account_name(message) or clean_text(message.get("name"), MAX_NAME, "Игрок")
        room_name = self.unique_room_name(message.get("roomName"))
        room = Room(self, self.new_room_code(), room_name, name)
        self.rooms[room.code] = room
        player = room.players[0]
        player.conn = conn
        conn.room_code = room.code
        conn.player_token = player.token
        conn.send_json(
            {
                "type": "joined",
                "code": room.code,
                "playerId": player.id,
                "token": player.token,
                "room": room.to_dict(player),
            }
        )
        self.broadcast_rooms()
        room.broadcast_room()

    def _handle_join(self, conn: WebSocketConnection, message: dict[str, Any]) -> None:
        code = str(message.get("code", "")).strip().upper()
        if not code:
            raise ValueError("Введите код комнаты")
        room = self.rooms.get(code)
        if room is None:
            raise ValueError("Комната не найдена")
        token = message.get("token")
        existing = room.find_by_token(token if isinstance(token, str) else None)
        if existing is not None:
            existing.conn = conn
            existing.disconnected_at = None
            conn.room_code = room.code
            conn.player_token = existing.token
            conn.send_json(
                {
                    "type": "joined",
                    "code": room.code,
                    "playerId": existing.id,
                    "token": existing.token,
                    "room": room.to_dict(existing),
                    "reconnected": True,
                }
            )
            room.broadcast_room()
            self.broadcast_rooms()
            return
        if room.phase == "playing":
            raise ValueError("В комнате уже идёт партия")
        if len(room.players) >= MAX_PLAYERS:
            raise ValueError("Комната заполнена")
        self.detach(conn, notify=True)
        name = self._account_name(message) or clean_text(message.get("name"), MAX_NAME, "Игрок")
        player = room._add_player(name)
        player.conn = conn
        conn.room_code = room.code
        conn.player_token = player.token
        room.last_activity = time.monotonic()
        conn.send_json(
            {
                "type": "joined",
                "code": room.code,
                "playerId": player.id,
                "token": player.token,
                "room": room.to_dict(player),
            }
        )
        room.broadcast_room()
        self.broadcast_rooms()

    def _handle_leave(self, conn: WebSocketConnection) -> None:
        current = self.detach(conn, notify=True)
        conn.send_json({"type": "left"})
        if current is not None:
            room, player = current
            if player in room.players:
                room.players.remove(player)
            if not room.players:
                self.rooms.pop(room.code, None)
            else:
                if room.phase != "lobby":
                    room.reset_board()
                    for member in room.players:
                        member.ready = False
                        member.color = None
                    member_host = room.host
                    if member_host is not None:
                        member_host.host = True
                elif room.host is None and room.players:
                    room.players[0].host = True
                room.broadcast_room()
            self.broadcast_rooms()

    def _handle_ready(self, conn: WebSocketConnection, ready: bool) -> None:
        room, player = self._active_player(conn)
        if room.phase != "lobby":
            raise ValueError("Сейчас нельзя менять готовность")
        player.ready = ready
        room.broadcast_room()
        self.broadcast_rooms()

    def _handle_start(self, conn: WebSocketConnection) -> None:
        room, player = self._active_player(conn)
        if room.phase != "lobby":
            raise ValueError("Партия уже начата")
        if not player.host:
            raise ValueError("Начать партию может только создатель комнаты")
        if len(room.players) != MAX_PLAYERS:
            raise ValueError("Нужно дождаться второго игрока")
        if not all(member.ready and member.connected for member in room.players):
            raise ValueError("Оба игрока должны быть готовы")
        self._start_game(room, swap=False)

    def _start_game(self, room: Room, swap: bool) -> None:
        room.board = board_from_rows()
        room.turn = "w"
        room.move_count = 0
        room.result = None
        room.rematch_votes.clear()
        room.phase = "playing"
        room.game_id += 1
        room.assign_colors(swap=swap)
        payload = {
            "type": "game_start",
            "code": room.code,
            "gameId": room.game_id,
            "turn": "w",
            "players": [
                {
                    "id": member.id,
                    "name": member.name,
                    "color": member.color,
                }
                for member in room.players
            ],
        }
        data = encode_json(payload)
        for member in room.players:
            if member.conn is not None and not member.conn.closed:
                member.conn.send_encoded(data)
                member.conn.send_json({"type": "room", "room": room.to_dict(member)})
        self.broadcast_rooms()

    def _handle_move(self, conn: WebSocketConnection, raw_move: Any) -> None:
        room, player = self._active_player(conn)
        move_out = room.apply_move(player, raw_move)
        # Отправляем ход только сопернику: отправитель уже применил его локально.
        room.broadcast(
            {"type": "move", "move": move_out, "san": raw_move.get("san") if isinstance(raw_move, dict) else None},
            except_player=player,
        )

    def _handle_game_over(self, conn: WebSocketConnection, winner: Any, reason: Any) -> None:
        room, player = self._active_player(conn)
        if room.phase != "playing":
            return
        if winner not in ("w", "b", None):
            winner = None
        room.phase = "finished"
        room.result = {
            "winner": winner,
            "reason": clean_text(reason, 32, "finished"),
            "by": player.id,
        }
        room.broadcast_room()
        self.broadcast_rooms()

    def _handle_rematch(self, conn: WebSocketConnection) -> None:
        room, player = self._active_player(conn)
        if room.phase != "finished":
            raise ValueError("Реванш доступен после завершения партии")
        if len(room.players) != MAX_PLAYERS:
            raise ValueError("Соперник покинул комнату")
        room.rematch_votes.add(player.id)
        room.broadcast_room()
        if len(room.rematch_votes) == MAX_PLAYERS:
            # Меняем цвета, чтобы соперник тоже получил возможность играть белыми.
            current_white = next((p for p in room.players if p.color == "w"), None)
            swap = current_white is room.players[0]
            self._start_game(room, swap=swap)

    # ------------------------------------------------------------- жизненный цикл
    async def cleanup_loop(self) -> None:
        while not self._closed:
            await asyncio.sleep(0.5)
            self.cleanup_once()

    def cleanup_once(self, now: float | None = None) -> None:
        now = time.monotonic() if now is None else now
        changed = False
        for code, room in list(self.rooms.items()):
            for player in list(room.players):
                if player.connected:
                    player.disconnected_at = None
                    continue
                if player.disconnected_at is None:
                    player.disconnected_at = now
                idle = now - player.disconnected_at
                room_gone = room.phase == "playing" and idle > self.disconnect_grace
                if idle > self.disconnect_grace * 3 or room_gone:
                    if room.phase != "lobby":
                        room.reset_board()
                        for member in room.players:
                            member.ready = False
                            member.color = None
                    if player in room.players:
                        room.players.remove(player)
                    if player.host and room.players:
                        room.players[0].host = True
                    changed = True
                    if room.phase != "lobby":
                        room.reset_board()
            if not room.players and now - room.last_activity > 5.0:
                self.rooms.pop(code, None)
                changed = True
            elif room.players and all(not p.connected for p in room.players) and now - room.last_activity > 60.0:
                self.rooms.pop(code, None)
                changed = True
        if changed:
            for room in self.rooms.values():
                room.broadcast_room()
            self.broadcast_rooms()

    def start(self) -> None:
        if self._cleanup_task is None:
            self._cleanup_task = asyncio.create_task(self.cleanup_loop())

    async def stop(self) -> None:
        self._closed = True
        if self._cleanup_task is not None:
            self._cleanup_task.cancel()
            try:
                await self._cleanup_task
            except asyncio.CancelledError:
                pass
            self._cleanup_task = None
        for conn in list(self.connections):
            await conn.close()
        self.connections.clear()
        self.rooms.clear()


async def run_server(host: str, port: int) -> None:
    # Для отдельного запуска из папки chess/ (обычно используется общий server.py).
    import server as gateway_server

    gateway_server.GAMES["chess"] = HERE
    gateway_server.GAME_TITLES["chess"] = "Шахматы по локальной сети"
    old_games = gateway_server.GAMES
    await gateway_server.run_server(host, port)


def main() -> None:
    parser = argparse.ArgumentParser(description="Шахматы по локальной сети")
    parser.add_argument("--host", default="0.0.0.0", help="адрес прослушивания")
    parser.add_argument("--port", type=int, default=27413, help="порт")
    args = parser.parse_args()
    hub = Hub()
    log("Шахматы по локальной сети запущены (используйте общий server.py для всех игр)")
    try:
        asyncio.run(run_server(args.host, args.port))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
