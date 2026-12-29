#!/usr/bin/env python3
"""Морской бой по локальной сети.

Сервер на стандартной библиотеке Python: раздаёт index.html, хранит одну
партию на двух игроков и обновляет клиентов через длинный HTTP-опрос.
Внешние библиотеки и интернет не нужны.
"""

from __future__ import annotations

import argparse
import json
import os
import secrets
import socket
import sys
import threading
import time
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

BOARD_SIZE = 10
CELL_COUNT = BOARD_SIZE * BOARD_SIZE
FLEET_SPEC = (4, 3, 3, 2, 2, 2, 1, 1, 1, 1)
WAIT_SECONDS = 15.0
ONLINE_TTL = 25.0
MAX_LOG = 40
MAX_BODY = 64 * 1024
MAX_ROOMS = 200
ROOM_NAME_MAX = 32


class GameError(Exception):
    """Ошибка игрового действия с HTTP-статусом для ответа клиенту."""

    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status = status


def normalize_name(raw: Any) -> str:
    if not isinstance(raw, str):
        raise GameError("Введите имя игрока")
    name = " ".join(raw.split())
    if not name:
        raise GameError("Введите имя игрока")
    if len(name) > 20:
        raise GameError("Имя должно быть не длиннее 20 символов")
    return name


def normalize_room_name(raw: Any) -> str:
    if raw is None:
        return ""
    if not isinstance(raw, str):
        raise GameError("Некорректное название комнаты")
    name = " ".join(raw.split())
    if len(name) > ROOM_NAME_MAX:
        raise GameError(
            f"Название комнаты должно быть не длиннее {ROOM_NAME_MAX} символов"
        )
    return name


def rc(cell: int) -> tuple[int, int]:
    return divmod(cell, BOARD_SIZE)


def cell_id(row: int, col: int) -> int:
    return row * BOARD_SIZE + col


def neighbors(cell: int) -> list[int]:
    row, col = rc(cell)
    result: list[int] = []
    for dr in (-1, 0, 1):
        for dc in (-1, 0, 1):
            if dr == 0 and dc == 0:
                continue
            nr, nc = row + dr, col + dc
            if 0 <= nr < BOARD_SIZE and 0 <= nc < BOARD_SIZE:
                result.append(cell_id(nr, nc))
    return result


def validate_fleet(raw: Any) -> list[list[int]]:
    """Проверяет расстановку и возвращает канонический список кораблей.

    Правила: 10 кораблей (4, 3, 3, 2, 2, 2, 1, 1, 1, 1), каждый — прямой
    горизонтальный или вертикальный отрезок, корабли не пересекаются и не
    соприкасаются даже углами.
    """
    if not isinstance(raw, list) or len(raw) != len(FLEET_SPEC):
        raise GameError("Нужно расставить ровно 10 кораблей")

    ships: list[list[int]] = []
    occupied: set[int] = set()

    for ship in raw:
        if not isinstance(ship, list) or not 1 <= len(ship) <= 4:
            raise GameError("Некорректный размер корабля")

        cells: list[int] = []
        for cell in ship:
            if (
                isinstance(cell, bool)
                or not isinstance(cell, int)
                or not 0 <= cell < CELL_COUNT
            ):
                raise GameError("Клетка корабля вне поля")
            cells.append(cell)

        if len(set(cells)) != len(cells):
            raise GameError("Клетки корабля повторяются")
        if occupied.intersection(cells):
            raise GameError("Корабли пересекаются")
        occupied.update(cells)

        coords = sorted(rc(cell) for cell in cells)
        rows = {row for row, _ in coords}
        cols = {col for _, col in coords}
        if len(rows) == 1:
            line = sorted(col for _, col in coords)
            if line != list(range(line[0], line[0] + len(line))):
                raise GameError("Клетки корабля должны идти подряд")
        elif len(cols) == 1:
            line = sorted(row for row, _ in coords)
            if line != list(range(line[0], line[0] + len(line))):
                raise GameError("Клетки корабля должны идти подряд")
        else:
            raise GameError("Корабль должен быть прямым")

        ships.append(sorted(cells))

    sizes = sorted(len(ship) for ship in ships)
    if sizes != sorted(FLEET_SPEC):
        raise GameError(
            "Нужен флот: 1×4, 2×3, 3×2 и 4×1 корабля"
        )

    for first in range(len(ships)):
        for second in range(first + 1, len(ships)):
            for a in ships[first]:
                ar, ac = rc(a)
                for b in ships[second]:
                    br, bc = rc(b)
                    if abs(ar - br) <= 1 and abs(ac - bc) <= 1:
                        raise GameError("Корабли не должны касаться друг друга")

    return ships


@dataclass
class Player:
    token: str
    name: str
    seat: int
    online_until: float = 0.0
    ready: bool = False
    fleet: list[list[int]] = field(default_factory=list)
    ship_by_cell: dict[int, int] = field(default_factory=dict)
    sunk: list[bool] = field(default_factory=list)

    def set_fleet(self, fleet: list[list[int]]) -> None:
        self.fleet = [list(ship) for ship in fleet]
        self.ship_by_cell = {}
        for index, ship in enumerate(self.fleet):
            for cell in ship:
                self.ship_by_cell[cell] = index
        self.sunk = [False] * len(self.fleet)

    def clear_fleet(self) -> None:
        self.ready = False
        self.fleet = []
        self.ship_by_cell = {}
        self.sunk = []


class Game:
    """Состояние одной партии на двух игроков.

    Все публичные методы потокобезопасны. Состояние для клиента всегда
    сериализуется под замком и не содержит чужих непотопленных кораблей.
    """

    def __init__(self, room_name: str = "") -> None:
        self.cv = threading.Condition(threading.RLock())
        self.version = 0
        self.round = 0
        self.room_name = room_name
        self.seats: list[Player | None] = [None, None]
        self.phase = "waiting"  # waiting | placement | battle | finished
        self.turn: int | None = None
        self.result: dict[str, Any] | None = None
        self.rematch: set[int] = set()
        self.shots: dict[int, set[int]] = {0: set(), 1: set()}
        self.log: list[dict[str, Any]] = []

    # ---- служебные методы (вызываются под замком) ----

    def _bump(self) -> None:
        self.version += 1
        self.cv.notify_all()

    def _reset_round(self) -> None:
        self.round += 1
        self.turn = None
        self.result = None
        self.rematch.clear()
        self.shots = {0: set(), 1: set()}
        self.log = []
        for player in self.seats:
            if player is not None:
                player.clear_fleet()

    def _is_online(self, player: Player | None, now: float) -> bool:
        return player is not None and now < player.online_until

    def _touch(self, player: Player, now: float | None = None) -> None:
        player.online_until = (time.monotonic() if now is None else now) + ONLINE_TTL

    def _require(self, token: str | None) -> tuple[int, Player]:
        if token:
            for player in self.seats:
                if player is not None and player.token == token:
                    return player.seat, player
        raise GameError("Сессия не найдена. Войдите заново.", 401)

    def _find_by_token(self, token: str) -> Player | None:
        for player in self.seats:
            if player is not None and player.token == token:
                return player
        return None

    # ---- сериализация ----

    def _public_player(self, player: Player | None, now: float) -> dict[str, Any] | None:
        if player is None:
            return None
        return {
            "seat": player.seat,
            "name": player.name,
            "online": self._is_online(player, now),
            "ready": player.ready,
            "placed": bool(player.fleet),
        }

    def _serialize(self, seat: int, now: float) -> dict[str, Any]:
        player = self.seats[seat]
        opponent = self.seats[1 - seat]
        if player is None:
            raise GameError("Сессия не найдена. Войдите заново.", 401)

        finished = self.phase == "finished"

        # Моё поле: сюда стрелял соперник.
        incoming = sorted(self.shots[seat])
        own_cells = set(player.ship_by_cell)
        own_hits = [cell for cell in incoming if cell in own_cells]
        own_misses = [cell for cell in incoming if cell not in own_cells]

        # Поле соперника: сюда стрелял я.
        enemy_shots = sorted(self.shots[1 - seat])
        enemy_cells = set(opponent.ship_by_cell) if opponent is not None else set()
        enemy_hits = [cell for cell in enemy_shots if cell in enemy_cells]
        enemy_misses = [cell for cell in enemy_shots if cell not in enemy_cells]
        enemy_sunk = (
            [list(ship) for ship, is_sunk in zip(opponent.fleet, opponent.sunk) if is_sunk]
            if opponent is not None
            else []
        )
        enemy_fleet = (
            [list(ship) for ship in opponent.fleet]
            if finished and opponent is not None
            else []
        )

        turn: str | None = None
        if self.phase == "battle" and self.turn is not None:
            turn = "you" if self.turn == seat else "opponent"

        result: dict[str, Any] | None = None
        winner: str | None = None
        if self.result is not None:
            result = {
                "winner_name": self.result["winner_name"],
                "loser_name": self.result["loser_name"],
                "reason": self.result["reason"],
                "you_won": self.result["winner"] == seat,
            }
            if self.result["winner"] is not None:
                winner = "you" if self.result["winner"] == seat else "opponent"

        can_rematch = bool(
            finished
            and self.result is not None
            and self.result["reason"] == "victory"
            and opponent is not None
        )

        can_release = False
        if finished:
            can_release = True
        elif self.phase in ("placement", "battle") and opponent is not None:
            # Освободить место можно, только если соперник пропал из сети.
            can_release = not self._is_online(opponent, now)

        log = [
            {
                "by": "you" if entry["by"] == seat else "opponent",
                "cell": entry["cell"],
                "result": entry["result"],
            }
            for entry in self.log[-24:]
        ]

        return {
            "version": self.version,
            "round": self.round,
            "phase": self.phase,
            "room_name": self.room_name,
            "you": {"seat": seat, "name": player.name, "ready": player.ready},
            "players": [
                self._public_player(self.seats[0], now),
                self._public_player(self.seats[1], now),
            ],
            "opponent": self._public_player(opponent, now),
            "turn": turn,
            "winner": winner,
            "result": result,
            "can_rematch": can_rematch,
            "can_release_opponent": can_release,
            "rematch": {
                "you": seat in self.rematch,
                "opponent": (1 - seat) in self.rematch,
            },
            "boards": {
                "own": {
                    "fleet": [list(ship) for ship in player.fleet],
                    "sunk": list(player.sunk),
                    "hits": own_hits,
                    "misses": own_misses,
                },
                "enemy": {
                    "hits": enemy_hits,
                    "misses": enemy_misses,
                    "sunk": enemy_sunk,
                    "fleet": enemy_fleet,
                },
            },
            "log": log,
        }

    # ---- API ----

    def join(self, name: Any, token: str | None = None) -> dict[str, Any]:
        with self.cv:
            now = time.monotonic()

            if token:
                existing = self._find_by_token(token)
                if existing is not None:
                    was_online = self._is_online(existing, now)
                    self._touch(existing, now)
                    if not was_online:
                        self._bump()
                    return {
                        "token": existing.token,
                        "state": self._serialize(existing.seat, now),
                    }

            clean_name = normalize_name(name)
            free_seat = next((i for i, p in enumerate(self.seats) if p is None), None)
            if free_seat is None:
                raise GameError("Стол уже занят: играют два игрока", 409)

            joining_first = self.seats[0] is None and self.seats[1] is None
            new_player = Player(
                token=secrets.token_urlsafe(24),
                name=clean_name,
                seat=free_seat,
                online_until=now + ONLINE_TTL,
            )

            if joining_first:
                # Первый игрок: новая партия, ждём второго.
                self.seats[free_seat] = new_player
                self._reset_round()
                self.phase = "waiting"
            else:
                # Второй игрок: начинаем новый раунд с расстановки.
                other_seat = 1 - free_seat
                other = self.seats[other_seat]
                self.seats[free_seat] = new_player
                self._reset_round()
                self.phase = "placement"
                if other is not None:
                    # Вернувшийся соперник тоже считается в сети.
                    self._touch(other, now)

            self._bump()
            return {
                "token": new_player.token,
                "state": self._serialize(new_player.seat, now),
            }

    def wait_state(
        self, token: str | None, since: int = -1, timeout: float = WAIT_SECONDS
    ) -> dict[str, Any]:
        with self.cv:
            seat, player = self._require(token)
            now = time.monotonic()
            self._touch(player, now)
            deadline = now + max(0.0, timeout)

            while True:
                # Игрока могли освободить, пока мы ждали изменения.
                current = self.seats[seat]
                if current is None or current.token != token:
                    raise GameError("Сессия не найдена. Войдите заново.", 401)
                if self.version != since:
                    break
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                self.cv.wait(remaining)

            now = time.monotonic()
            self._touch(player, now)
            return self._serialize(seat, now)

    def place_fleet(self, token: str | None, fleet: Any) -> dict[str, Any]:
        with self.cv:
            now = time.monotonic()
            seat, player = self._require(token)
            self._touch(player, now)

            if self.phase != "placement":
                raise GameError("Сейчас нельзя менять расстановку", 409)
            if player.ready:
                raise GameError("Расстановка уже подтверждена", 409)

            fleet_check = validate_fleet(fleet)
            player.set_fleet(fleet_check)
            player.ready = True

            opponent = self.seats[1 - seat]
            if opponent is not None and opponent.ready:
                self.phase = "battle"
                self.turn = secrets.randbelow(2)
                self.shots = {0: set(), 1: set()}
                self.log = []
                self.result = None
                self.rematch.clear()

            self._bump()
            return self._serialize(seat, now)

    def shot(self, token: str | None, cell: Any) -> dict[str, Any]:
        with self.cv:
            now = time.monotonic()
            seat, player = self._require(token)
            self._touch(player, now)

            if self.phase != "battle":
                raise GameError("Сейчас идёт не бой", 409)
            if self.turn != seat:
                raise GameError("Сейчас ход соперника", 409)
            if (
                isinstance(cell, bool)
                or not isinstance(cell, int)
                or not 0 <= cell < CELL_COUNT
            ):
                raise GameError("Некорректная клетка")
            if self.turn is None:
                raise GameError("Сейчас идёт не бой", 409)

            target_seat = 1 - seat
            opponent = self.seats[target_seat]
            if opponent is None:
                raise GameError("Соперник не найден", 409)
            if cell in self.shots[target_seat]:
                raise GameError("В эту клетку уже стреляли", 409)

            target_shots = self.shots[target_seat]
            target_shots.add(cell)

            ship_index = opponent.ship_by_cell.get(cell)
            if ship_index is None:
                outcome = "miss"
                self.turn = target_seat
            else:
                ship = opponent.fleet[ship_index]
                if all(ship_cell in target_shots for ship_cell in ship):
                    outcome = "sunk"
                    opponent.sunk[ship_index] = True
                    # Классическое правило: вокруг потопленного корабля
                    # клетки автоматически считаются обстрелянными.
                    for ship_cell in ship:
                        for around in neighbors(ship_cell):
                            if around not in opponent.ship_by_cell:
                                target_shots.add(around)
                else:
                    outcome = "hit"

                if all(opponent.sunk):
                    self.phase = "finished"
                    self.result = {
                        "winner": seat,
                        "winner_name": player.name,
                        "loser_name": opponent.name,
                        "reason": "victory",
                    }
                    self.turn = None
                    self.rematch.clear()

            self.log.append({"by": seat, "cell": cell, "result": outcome})
            if len(self.log) > MAX_LOG:
                self.log = self.log[-MAX_LOG:]

            self._bump()
            return self._serialize(seat, now)

    def request_rematch(self, token: str | None) -> dict[str, Any]:
        with self.cv:
            now = time.monotonic()
            seat, player = self._require(token)
            self._touch(player, now)

            if self.phase != "finished" or self.result is None:
                raise GameError("Партия ещё не закончена", 409)
            if not self._can_rematch_for(seat):
                raise GameError("Реванш сейчас недоступен", 409)

            self.rematch.add(seat)
            if len(self.rematch) >= 2:
                self._reset_round()
                self.phase = "placement"
                for other in self.seats:
                    if other is not None:
                        self._touch(other, now)

            self._bump()
            return self._serialize(seat, now)

    def _can_rematch_for(self, seat: int) -> bool:
        return bool(
            self.phase == "finished"
            and self.result is not None
            and self.result["reason"] == "victory"
            and self.seats[1 - seat] is not None
        )

    def release_opponent(self, token: str | None) -> dict[str, Any]:
        """Игрок освобождает место соперника.

        В конце партии — «Играть с другим» (соперник возвращается к экрану входа).
        Во время расстановки или боя — только если соперник не в сети.
        """
        with self.cv:
            now = time.monotonic()
            seat, player = self._require(token)
            self._touch(player, now)
            opponent = self.seats[1 - seat]

            if self.phase == "finished":
                if opponent is not None:
                    self.seats[1 - seat] = None
                self._reset_round()
                self.phase = "waiting"
                self._bump()
                return self._serialize(seat, now)

            if self.phase in ("placement", "battle"):
                if opponent is None:
                    raise GameError("Соперник уже отсутствует", 409)
                if self._is_online(opponent, now):
                    raise GameError("Соперник ещё в сети", 409)

                self.seats[1 - seat] = None
                if self.phase == "battle":
                    self.phase = "finished"
                    self.turn = None
                    self.rematch.clear()
                    self.result = {
                        "winner": seat,
                        "winner_name": player.name,
                        "loser_name": opponent.name,
                        "reason": "forfeit",
                    }
                else:
                    self._reset_round()
                    self.phase = "waiting"

                self._bump()
                return self._serialize(seat, now)

            raise GameError("Сейчас некого освобождать", 409)

    def leave(self, token: str | None) -> dict[str, Any]:
        """Явный выход игрока. Возвращает состояние для оставшегося клиента
        (сам вышедший клиент ответ не использует)."""
        with self.cv:
            now = time.monotonic()
            seat, player = self._require(token)
            opponent = self.seats[1 - seat]
            phase = self.phase

            self.seats[seat] = None
            self.rematch.discard(seat)

            if phase == "battle":
                if opponent is not None:
                    # Техническое поражение вышедшего.
                    other_seat = 1 - seat
                    self.phase = "finished"
                    self.turn = None
                    self.rematch.clear()
                    self.result = {
                        "winner": other_seat,
                        "winner_name": opponent.name,
                        "loser_name": player.name,
                        "reason": "forfeit",
                    }
                else:
                    self._reset_round()
                    self.phase = "waiting"
            elif phase == "placement":
                self._reset_round()
                self.phase = "waiting"
            elif phase == "finished":
                self.rematch = set()
                if opponent is None:
                    self._reset_round()
                    self.phase = "waiting"
            else:  # waiting
                if opponent is None:
                    self._reset_round()
                self.phase = "waiting"

            self._bump()
            if opponent is not None:
                other_now = time.monotonic()
                self._touch(opponent, other_now)
                return self._serialize(opponent.seat, other_now)
            return {"phase": self.phase, "version": self.version}


HERE = Path(__file__).resolve().parent
STATIC_ROOT_OVERRIDE: Path | None = None


def _static_root() -> Path:
    if STATIC_ROOT_OVERRIDE is not None:
        return Path(STATIC_ROOT_OVERRIDE)
    env_root = os.environ.get("GAMES_STATIC_ROOT")
    if env_root:
        return Path(env_root).resolve()
    return HERE.parent


def asset_path(name: str) -> Path:
    return _static_root() / "sea-battle" / name


def account_js_path() -> Path:
    return _static_root() / "static" / "account.js"


ACCOUNT_JS = HERE.parent / "static" / "account.js"

STATIC_ROUTES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
}

TABLE_CODE_CHARS = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
TABLE_CODE_LEN = 4


def normalize_table_code(raw: Any) -> str | None:
    if raw is None:
        return None
    if not isinstance(raw, str):
        raise GameError("Некорректный код стола")
    code = raw.strip().upper()
    if not code:
        return None
    if len(code) != TABLE_CODE_LEN or any(ch not in TABLE_CODE_CHARS for ch in code):
        raise GameError("Стол не найден. Проверьте код или ссылку.", 404)
    return code


def json_response(status: int, payload: Any) -> tuple[int, str, bytes]:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    return status, "application/json; charset=utf-8", body


class SeaApp:
    """Несколько комнат-столов «Морского боя» в одном процессе.

    Комнату можно создать явно (POST /api/create) и войти в неё по коду
    (POST /api/join с полем code или table). Для старых клиентов сохранён
    автоматический подбор свободного стола без кода. Каждый стол — отдельный
    экземпляр Game с собственным названием комнаты и кодом.
    """

    def __init__(self, public_urls: list[str] | None = None) -> None:
        self._lock = threading.RLock()
        self.tables: dict[str, Game] = {}
        self.seats: dict[str, tuple[str, int]] = {}  # token -> (код стола, место)
        self.public_urls = list(public_urls or [])
        self.verify_account_token = None

    # ---- служебные методы ----

    def _new_code(self) -> str:
        for _ in range(500):
            code = "".join(
                secrets.choice(TABLE_CODE_CHARS) for _ in range(TABLE_CODE_LEN)
            )
            if code not in self.tables:
                return code
        raise GameError("Не удалось создать стол, попробуйте ещё раз", 503)

    def _new_game(self, room_name: str = "") -> tuple[str, Game]:
        """Создаёт новую комнату под уже взятым self._lock."""
        if len(self.tables) >= MAX_ROOMS:
            raise GameError("Достигнут лимит комнат. Попробуйте позже.", 503)
        code = self._new_code()
        normalized = normalize_room_name(room_name)
        game = Game(room_name=normalized or f"Комната {code}")
        self.tables[code] = game
        return code, game

    @staticmethod
    def _room_display_name(code: str, game: Game) -> str:
        return game.room_name or f"Комната {code}"

    def _remember(self, code: str, game: Game, token: str) -> None:
        with game.cv:
            player = game._find_by_token(token)
            if player is not None:
                self.seats[token] = (code, player.seat)

    def _prune_code(self, code: str) -> None:
        game = self.tables.get(code)
        for token in [t for t, (c, _) in self.seats.items() if c == code]:
            if game is None or game._find_by_token(token) is None:
                self.seats.pop(token, None)
        if game is not None:
            with game.cv:
                if all(player is None for player in game.seats):
                    self.tables.pop(code, None)

    def _cleanup_stale(self, now: float) -> None:
        for code in list(self.tables):
            game = self.tables[code]
            with game.cv:
                occupied = [p for p in game.seats if p is not None]
                stale = not occupied or (
                    len(occupied) == 1 and not game._is_online(occupied[0], now)
                )
            if stale:
                self.tables.pop(code, None)
                self._prune_code(code)

    def _find_open_table(self, now: float) -> str | None:
        for code, game in self.tables.items():
            with game.cv:
                occupied = [p for p in game.seats if p is not None]
                if len(occupied) == 1 and game._is_online(occupied[0], now):
                    return code
        return None

    def _resolve(self, token: str | None) -> tuple[str, Game]:
        if not token:
            raise GameError("Сессия не найдена. Войдите заново.", 401)
        with self._lock:
            entry = self.seats.get(token)
            if entry is None:
                raise GameError("Сессия не найдена. Войдите заново.", 401)
            code, _seat = entry
            game = self.tables.get(code)
            if game is None or game._find_by_token(token) is None:
                self.seats.pop(token, None)
                raise GameError("Сессия не найдена. Войдите заново.", 401)
            return code, game

    @staticmethod
    def _with_table(state: dict[str, Any], code: str) -> dict[str, Any]:
        result = dict(state)
        result["table"] = code
        return result

    # ---- публичное API ----

    def create(
        self,
        name: Any,
        room_name: Any = None,
    ) -> dict[str, Any]:
        """Создаёт отдельную комнату с уникальным кодом и сажает хозяина."""
        clean_name = normalize_name(name)
        clean_room = normalize_room_name(room_name)
        with self._lock:
            now = time.monotonic()
            self._cleanup_stale(now)
            code, game = self._new_game(clean_room)
            try:
                result = game.join(clean_name)
            except Exception:
                self.tables.pop(code, None)
                raise
            self._remember(code, game, result["token"])
            state = self._with_table(result["state"], code)
            return {
                "token": result["token"],
                "table": code,
                "code": code,
                "room_name": game.room_name,
                "state": state,
            }

    def join(
        self,
        name: Any,
        token: str | None = None,
        table: Any = None,
        code: Any = None,
    ) -> dict[str, Any]:
        with self._lock:
            now = time.monotonic()
            if token:
                entry = self.seats.get(token)
                if entry is not None:
                    code_found, _seat = entry
                    game = self.tables.get(code_found)
                    if game is not None and game._find_by_token(token) is not None:
                        result = game.join(name, token)
                        state = self._with_table(result["state"], code_found)
                        return {
                            "token": token,
                            "table": code_found,
                            "code": code_found,
                            "room_name": self._room_display_name(
                                code_found, game
                            ),
                            "state": state,
                        }
                    self.seats.pop(token, None)

            requested = normalize_table_code(code)
            table_requested = normalize_table_code(table)
            if (
                requested is not None
                and table_requested is not None
                and requested != table_requested
            ):
                raise GameError("Коды комнаты не совпадают")
            if requested is None:
                requested = table_requested

            self._cleanup_stale(now)
            if requested is not None:
                game = self.tables.get(requested)
                if game is None:
                    raise GameError(
                        "Стол не найден. Возможно, сервер перезапущен — "
                        "откройте общую ссылку ещё раз.",
                        404,
                    )
                with game.cv:
                    if all(player is not None for player in game.seats):
                        raise GameError(
                            "Стол уже занят: играют два игрока", 409
                        )
                room_code = requested
            else:
                room_code = self._find_open_table(now)
                if room_code is None:
                    room_code, _created = self._new_game()
                game = self.tables[room_code]

            try:
                result = game.join(name)
            except Exception:
                self._prune_code(room_code)
                raise
            self._remember(room_code, game, result["token"])
            state = self._with_table(result["state"], room_code)
            return {
                "token": result["token"],
                "table": room_code,
                "code": room_code,
                "room_name": self._room_display_name(room_code, game),
                "state": state,
            }

    def wait_state(
        self,
        token: str | None,
        since: int = -1,
        timeout: float = WAIT_SECONDS,
    ) -> dict[str, Any]:
        code, game = self._resolve(token)
        state = game.wait_state(token, since, timeout)
        return self._with_table(state, code)

    def place_fleet(self, token: str | None, fleet: Any) -> dict[str, Any]:
        code, game = self._resolve(token)
        return self._with_table(game.place_fleet(token, fleet), code)

    def shot(self, token: str | None, cell: Any) -> dict[str, Any]:
        code, game = self._resolve(token)
        return self._with_table(game.shot(token, cell), code)

    def request_rematch(self, token: str | None) -> dict[str, Any]:
        code, game = self._resolve(token)
        return self._with_table(game.request_rematch(token), code)

    def release_opponent(self, token: str | None) -> dict[str, Any]:
        with self._lock:
            code, game = self._resolve(token)
            state = game.release_opponent(token)
            self._prune_code(code)
            return self._with_table(state, code)

    def leave(self, token: str | None) -> dict[str, Any]:
        with self._lock:
            code, game = self._resolve(token)
            result = game.leave(token)
            self.seats.pop(token, None)
            self._prune_code(code)
            if isinstance(result, dict) and "version" in result:
                result["table"] = code
            return result

    def list_rooms(self, include_full: bool = False) -> list[dict[str, Any]]:
        now = time.monotonic()
        rooms: list[dict[str, Any]] = []
        with self._lock:
            self._cleanup_stale(now)
            for code, game in self.tables.items():
                with game.cv:
                    occupied = [p for p in game.seats if p is not None]
                    full = len(occupied) >= 2
                    open_room = bool(
                        occupied
                        and not full
                        and game.phase == "waiting"
                        and any(game._is_online(p, now) for p in occupied)
                    )
                    if not include_full and not open_room:
                        continue
                    room_name = self._room_display_name(code, game)
                    host_seat = occupied[0].seat if occupied else None
                    rooms.append(
                        {
                            "code": code,
                            "table": code,
                            "name": room_name,
                            "room_name": room_name,
                            "phase": game.phase,
                            "state": game.phase,
                            "full": full,
                            "open": open_room,
                            "players": [
                                {
                                    "seat": p.seat,
                                    "name": p.name,
                                    "online": game._is_online(p, now),
                                    "ready": p.ready,
                                    "host": p.seat == host_seat,
                                }
                                for p in occupied
                            ],
                        }
                    )
        return rooms

    def list_tables(self) -> list[dict[str, Any]]:
        now = time.monotonic()
        tables: list[dict[str, Any]] = []
        with self._lock:
            self._cleanup_stale(now)
            for code, game in self.tables.items():
                with game.cv:
                    occupied = [p for p in game.seats if p is not None]
                    tables.append(
                        {
                            "table": code,
                            "code": code,
                            "name": self._room_display_name(code, game),
                            "phase": game.phase,
                            "full": len(occupied) >= 2,
                            "players": [
                                {
                                    "seat": p.seat,
                                    "name": p.name,
                                    "online": game._is_online(p, now),
                                    "ready": p.ready,
                                }
                                for p in occupied
                            ],
                        }
                    )
        return tables

    def stats(self) -> dict[str, int]:
        with self._lock:
            players = 0
            for game in self.tables.values():
                with game.cv:
                    players += sum(1 for p in game.seats if p is not None)
            return {"tables": len(self.tables), "players": players}

    def close(self) -> None:
        with self._lock:
            tables = list(self.tables.values())
        for game in tables:
            with game.cv:
                game.cv.notify_all()

    # ---- HTTP-диспетчер ----

    def _account_name(self, data: dict[str, Any], raw_name: Any) -> Any:
        """Имя из JWT аккаунта, если передан действующий токен."""
        token = data.get("authToken") or data.get("accountToken")
        verifier = self.verify_account_token
        if isinstance(token, str) and token and callable(verifier):
            try:
                user = verifier(token)
            except Exception:  # noqa: BLE001
                user = None
            if isinstance(user, dict) and isinstance(user.get("username"), str):
                return user["username"]
        return raw_name

    @staticmethod
    def _parse_json(body: bytes) -> dict[str, Any]:
        if len(body) > MAX_BODY:
            raise GameError("Слишком большой запрос", 413)
        if not body:
            return {}
        try:
            data = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise GameError("Некорректный JSON") from None
        if not isinstance(data, dict):
            raise GameError("Ожидался JSON-объект")
        return data

    def handle(
        self,
        method: str,
        target: str,
        headers: dict[str, str],
        body: bytes = b"",
        public_urls: list[str] | None = None,
    ) -> tuple[int, str, bytes]:
        parsed = urlparse(target)
        path = parsed.path or "/"
        lowered = {str(k).lower(): str(v) for k, v in headers.items()}
        token_raw = lowered.get("x-player-token")
        token = token_raw.strip() if token_raw else None
        try:
            if method in ("GET", "HEAD"):
                if path == "/static/account.js":
                    payload = account_js_path().read_bytes()
                    if method == "HEAD":
                        payload = b""
                    return 200, "text/javascript; charset=utf-8", payload
                if path in STATIC_ROUTES:
                    filename, content_type = STATIC_ROUTES[path]
                    payload = asset_path(filename).read_bytes()
                    if method == "HEAD":
                        payload = b""
                    return 200, content_type, payload
                if path == "/favicon.ico":
                    return 204, "image/x-icon", b""
                if path == "/api/info":
                    urls = list(
                        self.public_urls if public_urls is None else public_urls
                    )
                    return json_response(200, {"urls": urls})
                if path == "/api/tables":
                    return json_response(200, {"tables": self.list_tables()})
                if path == "/api/rooms":
                    query = parse_qs(parsed.query)
                    all_raw = query.get("all", ["0"])[0].lower()
                    include_full = all_raw in ("1", "true", "yes")
                    return json_response(
                        200,
                        {"rooms": self.list_rooms(include_full=include_full)},
                    )
                if path == "/api/status":
                    return json_response(200, {"ok": True, **self.stats()})
                if path == "/api/state":
                    query = parse_qs(parsed.query)
                    since_raw = query.get("since", ["-1"])[0]
                    try:
                        since = int(since_raw)
                    except ValueError:
                        since = -1
                    state = self.wait_state(token, since)
                    return json_response(200, {"state": state})
                raise GameError("Страница не найдена", 404)

            if method == "POST":
                data = self._parse_json(body)
                if path == "/api/create":
                    room_name = data.get("roomName")
                    if room_name is None:
                        room_name = data.get("room_name")
                    result = self.create(
                        self._account_name(data, data.get("name")), room_name
                    )
                    return json_response(200, result)
                if path == "/api/join":
                    result = self.join(
                        self._account_name(data, data.get("name")),
                        token,
                        data.get("table"),
                        data.get("code"),
                    )
                    return json_response(200, result)
                if path == "/api/rooms":
                    all_raw = data.get("all")
                    include_full = bool(all_raw) and str(all_raw).lower() in (
                        "1",
                        "true",
                        "yes",
                    )
                    return json_response(
                        200,
                        {"rooms": self.list_rooms(include_full=include_full)},
                    )
                if path == "/api/place":
                    state = self.place_fleet(token, data.get("fleet"))
                    return json_response(200, {"state": state})
                if path == "/api/shot":
                    state = self.shot(token, data.get("cell"))
                    return json_response(200, {"state": state})
                if path == "/api/rematch":
                    state = self.request_rematch(token)
                    return json_response(200, {"state": state})
                if path == "/api/release-opponent":
                    state = self.release_opponent(token)
                    return json_response(200, {"state": state})
                if path == "/api/leave":
                    result = self.leave(token)
                    return json_response(200, result)
                raise GameError("Метод API не найден", 404)

            raise GameError("Метод не поддерживается", 405)
        except GameError as error:
            return json_response(error.status, {"error": error.message})
        except Exception:  # noqa: BLE001 - не роняем сервер из-за одного запроса
            import traceback

            traceback.print_exc()
            return json_response(500, {"error": "Внутренняя ошибка сервера"})


class GameHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, address: tuple[str, int], app: SeaApp | None = None) -> None:
        self.app = app if app is not None else SeaApp()
        self.public_urls: list[str] = []
        super().__init__(address, RequestHandler)


class RequestHandler(BaseHTTPRequestHandler):
    server_version = "SeaBattleLAN/1.1"
    sys_version = ""

    # Не засоряем консоль построчными логами каждого опроса.
    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        return

    @property
    def app(self) -> SeaApp:
        return self.server.app  # type: ignore[attr-defined]

    def _read_body(self) -> bytes:
        length_header = self.headers.get("Content-Length", "0")
        try:
            length = int(length_header)
        except ValueError:
            raise GameError("Некорректный Content-Length") from None
        if length < 0 or length > MAX_BODY:
            raise GameError("Слишком большой запрос", 413)
        return self.rfile.read(length) if length else b""

    def _send(self, status: int, content_type: str, payload: bytes) -> None:
        self.send_response(status)
        if status != 204 and content_type:
            self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        if payload:
            try:
                self.wfile.write(payload)
            except (BrokenPipeError, ConnectionResetError):
                pass

    def _dispatch(self, method: str) -> None:
        token = self.headers.get("X-Player-Token", "")
        headers = {"x-player-token": token}
        try:
            body = self._read_body() if method == "POST" else b""
            status, content_type, payload = self.app.handle(
                method,
                self.path,
                headers,
                body,
                public_urls=getattr(self.server, "public_urls", []),
            )
        except GameError as error:
            status, content_type, payload = json_response(
                error.status, {"error": error.message}
            )
        except Exception:  # noqa: BLE001
            import traceback

            traceback.print_exc()
            status, content_type, payload = json_response(
                500, {"error": "Внутренняя ошибка сервера"}
            )
        self._send(status, content_type, payload)

    def do_GET(self) -> None:  # noqa: N802
        self._dispatch("GET")

    def do_HEAD(self) -> None:  # noqa: N802
        self._dispatch("HEAD")

    def do_POST(self) -> None:  # noqa: N802
        self._dispatch("POST")


def get_local_ips() -> list[str]:
    """Возвращает вероятные адреса компьютера в локальной сети."""
    ips: list[str] = []

    def add(ip: str) -> None:
        if ip and not ip.startswith("127.") and not ip.startswith("169.254."):
            if ip not in ips:
                ips.append(ip)

    # Адрес интерфейса, через который идёт маршрут по умолчанию.
    # UDP-connect не отправляет пакетов и работает без интернета.
    for probe in ("10.255.255.255", "192.168.0.1", "172.16.0.1"):
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
                sock.connect((probe, 1))
                add(sock.getsockname()[0])
        except OSError:
            pass

    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            add(info[4][0])
    except OSError:
        pass

    return ips


def create_server(
    host: str = "0.0.0.0", port: int = 27413, app: SeaApp | None = None
) -> GameHTTPServer:
    server = GameHTTPServer((host, port), app)
    actual_port = server.server_address[1]
    if host in ("0.0.0.0", ""):
        urls = [f"http://{ip}:{actual_port}" for ip in get_local_ips()]
    else:
        urls = [f"http://{host}:{actual_port}"]
    server.public_urls = urls
    server.app.public_urls = list(urls)
    return server


def print_banner(host: str, port: int) -> None:
    print()
    print("=" * 58)
    print("  ⚓  МОРСКОЙ БОЙ — игра по локальной сети")
    print("=" * 58)
    print(f"  На этом компьютере:  http://localhost:{port}")
    if host in ("0.0.0.0", ""):
        ips = get_local_ips()
        if ips:
            print("  Для телефонов и других компьютеров в той же сети:")
            for ip in ips:
                print(f"    http://{ip}:{port}")
        else:
            print("  Не удалось определить адрес в локальной сети.")
            print("  Узнайте IP компьютера в настройках сети и добавьте :%d" % port)
    else:
        print(f"  Адрес сервера:       http://{host}:{port}")
    print()
    print("  Интернет не нужен. Оба игрока открывают адрес в браузере.")
    print("  Можно играть нескольким парам одновременно: сервер сам")
    print("  подбирает свободный стол или создаёт новый.")
    print("  Если страница не открывается с другого устройства,")
    print(f"  разрешите входящие подключения на порт {port} в брандмауэре.")
    print("  Остановка сервера: Ctrl+C")
    print("=" * 58)
    print(flush=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Морской бой по локальной сети")
    parser.add_argument("--host", default="0.0.0.0", help="адрес прослушивания (по умолчанию 0.0.0.0)")
    parser.add_argument("--port", type=int, default=27413, help="порт (по умолчанию 27413)")
    args = parser.parse_args(argv)

    if not 1 <= args.port <= 65535:
        print("Ошибка: порт должен быть от 1 до 65535", file=sys.stderr)
        return 2

    try:
        server = create_server(args.host, args.port)
    except OSError as error:
        print(f"Не удалось запустить сервер на {args.host}:{args.port}: {error}", file=sys.stderr)
        print("Возможно, порт уже занят. Попробуйте: python3 server.py --port 8080", file=sys.stderr)
        return 1

    print_banner(args.host, args.port)
    try:
        server.serve_forever(poll_interval=0.25)
    except KeyboardInterrupt:
        print("\nСервер остановлен.")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
