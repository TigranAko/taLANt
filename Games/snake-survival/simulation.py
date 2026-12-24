"""Правила раунда «Змейка: выживание».

Модуль не знает ничего про сеть и браузер: только сетка, змейки, еда,
столкновения и сжимающаяся безопасная зона. Это позволяет тестировать
правила отдельно от WebSocket-сервера.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import Iterable

GRID_W = 48
GRID_H = 32
TICK_RATE = 30
MOVE_EVERY = 2
START_LENGTH = 4

FOOD_TARGET_MIN = 4
FOOD_TARGET_MAX = 7

SHRINK_START = 45.0
SHRINK_INTERVAL = 8.0
SHRINK_WARNING = 3.0
ZONE_MIN_W = 20
ZONE_MIN_H = 12

TARGET_WINS = 3

MODES = ("survival", "classic", "blitz")
DEFAULT_MODE = "survival"

# «Блиц»: быстрый аркадный режим. Змейки ходят каждый тик, зона сжимается
# раньше и чаще, еды больше, а по истечении лимита раунд завершается и
# побеждают выжившие с наибольшим числом съеденной еды.
BLITZ_MOVE_EVERY = 1
BLITZ_SHRINK_START = 15.0
BLITZ_SHRINK_INTERVAL = 4.0
BLITZ_SHRINK_WARNING = 2.0
BLITZ_MAX_SECONDS = 90.0
BLITZ_FOOD_BONUS = 2

FIELD_PRESETS: dict[str, tuple[int, int]] = {
    "small": (36, 24),
    "classic": (48, 32),
    "large": (60, 40),
}
SHRINK_PRESETS: dict[str, tuple[float, float]] = {
    "calm": (60.0, 12.0),
    "normal": (45.0, 8.0),
    "fast": (30.0, 6.0),
}
SPEED_PRESETS: dict[str, int] = {"slow": 3, "normal": 2, "fast": 1}
START_LENGTH_CHOICES = (3, 4, 6)
TARGET_WINS_CHOICES = (2, 3, 5)
DEFAULT_SETTINGS: dict[str, object] = {
    "field": "classic",
    "shrink": "normal",
    "speed": "normal",
    "startLength": 4,
    "targetWins": 3,
    "mode": DEFAULT_MODE,
}


def normalize_settings(raw: object) -> dict[str, object]:
    """Привести настройки комнаты к допустимым значениям."""
    data = raw if isinstance(raw, dict) else {}
    field = data.get("field", "classic")
    if field not in FIELD_PRESETS:
        field = "classic"
    shrink = data.get("shrink", "normal")
    if shrink not in SHRINK_PRESETS:
        shrink = "normal"
    speed = data.get("speed", "normal")
    if speed not in SPEED_PRESETS:
        speed = "normal"
    start_length = data.get("startLength", 4)
    try:
        start_length = int(start_length)
    except (TypeError, ValueError):
        start_length = 4
    if start_length not in START_LENGTH_CHOICES:
        start_length = 4
    target_wins = data.get("targetWins", 3)
    try:
        target_wins = int(target_wins)
    except (TypeError, ValueError):
        target_wins = 3
    if target_wins not in TARGET_WINS_CHOICES:
        target_wins = 3
    mode = data.get("mode", DEFAULT_MODE)
    if mode not in MODES:
        mode = DEFAULT_MODE
    return {
        "field": field,
        "shrink": shrink,
        "speed": speed,
        "startLength": start_length,
        "targetWins": target_wins,
        "mode": mode,
    }


DIRECTIONS: dict[str, tuple[int, int]] = {
    "up": (0, -1),
    "down": (0, 1),
    "left": (-1, 0),
    "right": (1, 0),
}

DIR_NAMES = {vector: name for name, vector in DIRECTIONS.items()}

# Четыре стартовые площадки по углам: змейки движутся по периметру
# «по часовой стрелке», поэтому при старте они не летят друг на друга.
SPAWNS: list[tuple[tuple[int, int], str]] = [
    ((4, 4), "right"),
    ((43, 27), "left"),
    ((43, 4), "down"),
    ((4, 27), "up"),
]


@dataclass(frozen=True)
class PlayerSpec:
    id: str
    name: str
    color: str
    is_bot: bool = False


@dataclass
class Zone:
    x0: int
    y0: int
    x1: int
    y1: int

    @property
    def width(self) -> int:
        return self.x1 - self.x0 + 1

    @property
    def height(self) -> int:
        return self.y1 - self.y0 + 1

    def contains(self, x: int, y: int) -> bool:
        return self.x0 <= x <= self.x1 and self.y0 <= y <= self.y1

    def as_dict(self) -> dict:
        return {"x0": self.x0, "y0": self.y0, "x1": self.x1, "y1": self.y1}


@dataclass
class Snake:
    id: str
    name: str
    color: str
    cells: list[tuple[int, int]]
    direction: str
    is_bot: bool = False
    pending: list[str] = field(default_factory=list)
    alive: bool = True
    food: int = 0
    death_cause: str | None = None
    death_pos: tuple[int, int] | None = None

    @property
    def head(self) -> tuple[int, int]:
        return self.cells[0]

    def turn(self, direction: str) -> bool:
        """Поставить поворот в очередь. Возвращает False для недопустимого."""
        if not self.alive or direction not in DIRECTIONS:
            return False
        if len(self.pending) >= 2:
            return False
        reference = self.pending[-1] if self.pending else self.direction
        if direction == reference:
            return False
        dx, dy = DIRECTIONS[direction]
        rx, ry = DIRECTIONS[reference]
        if (dx, dy) == (-rx, -ry):
            return False
        self.pending.append(direction)
        return True


class Round:
    """Один раунд до последнего выжившего."""

    def __init__(
        self,
        players: Iterable[PlayerSpec],
        rng: random.Random | None = None,
        seed: int | None = None,
        settings: object = None,
    ):
        self.players = list(players)
        if not 2 <= len(self.players) <= 4:
            raise ValueError("В раунде должно быть от 2 до 4 игроков")

        self.settings = normalize_settings(settings)
        self.mode = str(self.settings["mode"])
        self.width, self.height = FIELD_PRESETS[str(self.settings["field"])]
        self.move_every = SPEED_PRESETS[str(self.settings["speed"])]
        self.start_length = int(self.settings["startLength"])
        self.shrink_start, self.shrink_interval = SHRINK_PRESETS[
            str(self.settings["shrink"])
        ]
        self.shrink_warning = SHRINK_WARNING
        self.time_limit: float | None = None
        if self.mode == "classic":
            self.next_shrink_at: float | None = None
        elif self.mode == "blitz":
            self.move_every = BLITZ_MOVE_EVERY
            self.shrink_start = BLITZ_SHRINK_START
            self.shrink_interval = BLITZ_SHRINK_INTERVAL
            self.shrink_warning = BLITZ_SHRINK_WARNING
            self.time_limit = BLITZ_MAX_SECONDS
            self.next_shrink_at = self.shrink_start
        else:
            self.next_shrink_at = self.shrink_start
        self.zone_min_w = max(12, round(self.width * ZONE_MIN_W / GRID_W))
        self.zone_min_h = max(8, round(self.height * ZONE_MIN_H / GRID_H))
        self.rng = rng or random.Random(seed)
        self.tick = 0
        self.elapsed = 0.0
        self.zone = Zone(1, 1, self.width - 2, self.height - 2)
        self.finished = False
        self.winner_ids: list[str] = []
        self.foods: set[tuple[int, int]] = set()
        self.events: list[dict] = []
        self.snakes: list[Snake] = []
        # Длинная змейка сдвигается от края так, чтобы хвост не вылез за поле.
        inset = self.start_length - 4
        spawns = [
            ((4 + inset, 4), "right"),
            ((self.width - 5 - inset, self.height - 5), "left"),
            ((self.width - 5, 4 + inset), "down"),
            ((4, self.height - 5 - inset), "up"),
        ]

        for index, player in enumerate(self.players):
            (head_x, head_y), direction = spawns[index]
            dx, dy = DIRECTIONS[direction]
            cells = [
                (head_x - dx * i, head_y - dy * i)
                for i in range(self.start_length)
            ]
            self.snakes.append(
                Snake(
                    id=player.id,
                    name=player.name,
                    color=player.color,
                    cells=cells,
                    direction=direction,
                    is_bot=player.is_bot,
                )
            )

        self._replenish_food()

    # ------------------------------------------------------------------
    # Публичный API
    # ------------------------------------------------------------------
    def snake_by_id(self, player_id: str) -> Snake | None:
        for snake in self.snakes:
            if snake.id == player_id:
                return snake
        return None

    def alive_snakes(self) -> list[Snake]:
        return [snake for snake in self.snakes if snake.alive]

    def set_direction(self, player_id: str, direction: str) -> bool:
        snake = self.snake_by_id(player_id)
        if snake is None:
            return False
        return snake.turn(direction)

    def remove_player(self, player_id: str, cause: str = "left") -> None:
        """Убрать змейку из активного раунда (выход игрока)."""
        snake = self.snake_by_id(player_id)
        if snake is not None and snake.alive:
            self._kill(snake, cause)
            self._replenish_food()
            self._check_finished()

    def step(self) -> None:
        """Продвинуть симуляцию на один тик 1/30 секунды."""
        if self.finished:
            return

        self.tick += 1
        self.elapsed = self.tick / TICK_RATE
        self.events = []

        self._update_zone()
        self._check_finished()
        if self.finished:
            return

        if self.tick % self.move_every == 0:
            self._move()

    # ------------------------------------------------------------------
    # Внутренняя логика
    # ------------------------------------------------------------------
    @property
    def warning(self) -> bool:
        return (
            not self.finished
            and self.next_shrink_at is not None
            and 0 < self.next_shrink_at - self.elapsed <= self.shrink_warning
        )

    def _can_shrink(self) -> bool:
        return (
            self.zone.width > self.zone_min_w
            or self.zone.height > self.zone_min_h
        )

    def _update_zone(self) -> None:
        if self.next_shrink_at is None or self.elapsed + 1e-9 < self.next_shrink_at:
            return

        if not self._can_shrink():
            self.next_shrink_at = None
            return

        if self.zone.width > self.zone_min_w:
            self.zone.x0 += 1
            self.zone.x1 -= 1
        if self.zone.height > self.zone_min_h:
            self.zone.y0 += 1
            self.zone.y1 -= 1

        self.next_shrink_at += self.shrink_interval
        self.events.append({"type": "shrink", "zone": self.zone.as_dict()})
        self.foods = {pos for pos in self.foods if self.zone.contains(*pos)}

        for snake in self.alive_snakes():
            if any(not self.zone.contains(x, y) for x, y in snake.cells):
                self._kill(snake, "zone")

        self._replenish_food()

    def _move(self) -> None:
        alive = self.alive_snakes()
        if not alive:
            return

        for snake in alive:
            if snake.pending:
                direction = snake.pending.pop(0)
                dx, dy = DIRECTIONS[direction]
                rx, ry = DIRECTIONS[snake.direction]
                # На всякий случай не даём развернуться даже при повреждённой
                # очереди.
                if (dx, dy) != (-rx, -ry):
                    snake.direction = direction

        new_heads: dict[str, tuple[int, int]] = {}
        eating: dict[str, bool] = {}
        for snake in alive:
            dx, dy = DIRECTIONS[snake.direction]
            head = (snake.head[0] + dx, snake.head[1] + dy)
            new_heads[snake.id] = head
            eating[snake.id] = head in self.foods

        new_bodies: dict[str, list[tuple[int, int]]] = {}
        for snake in alive:
            # При росте хвост остаётся на месте, иначе он освобождается.
            tail = snake.cells if eating[snake.id] else snake.cells[:-1]
            new_bodies[snake.id] = [new_heads[snake.id], *tail]

        deaths: dict[str, str] = {}

        # Стены и сжимающаяся зона.
        for snake in alive:
            x, y = new_heads[snake.id]
            if not self.zone.contains(x, y):
                inside_arena = 0 <= x < self.width and 0 <= y < self.height
                deaths[snake.id] = "zone" if inside_arena else "wall"

        # Лоб в лоб: две головы в одной клетке.
        head_cells: dict[tuple[int, int], list[Snake]] = {}
        for snake in alive:
            head_cells.setdefault(new_heads[snake.id], []).append(snake)
        for group in head_cells.values():
            if len(group) > 1:
                for snake in group:
                    deaths.setdefault(snake.id, "head-on")

        # Голова в чужое или своё тело. Проверяем все новые тела одновременно,
        # поэтому обмен клетками двумя встречными змейками тоже считается
        # столкновением.
        new_body_sets = {
            snake.id: set(new_bodies[snake.id][1:])
            for snake in alive
        }
        for snake in alive:
            head = new_heads[snake.id]
            if head in new_body_sets[snake.id]:
                deaths.setdefault(snake.id, "body")
                continue
            for other_id, body in new_body_sets.items():
                if other_id != snake.id and head in body:
                    deaths.setdefault(snake.id, "body")
                    break

        # Встречные змейки могут поменяться клетками за один тик. Для игроков
        # это выглядит как столкновение «лоб в лоб», а не как безобидный обмен.
        for index, first in enumerate(alive):
            for second in alive[index + 1 :]:
                if (
                    new_heads[first.id] == second.head
                    and new_heads[second.id] == first.head
                ):
                    deaths[first.id] = "head-on"
                    deaths[second.id] = "head-on"

        for snake in alive:
            cause = deaths.get(snake.id)
            if cause is not None:
                self._kill(snake, cause)

        # Выжившие занимают новые клетки и только они получают еду.
        for snake in alive:
            if not snake.alive:
                continue
            snake.cells = new_bodies[snake.id]
            if eating[snake.id]:
                self.foods.discard(new_heads[snake.id])
                snake.food += 1
                self.events.append(
                    {
                        "type": "eat",
                        "id": snake.id,
                        "x": new_heads[snake.id][0],
                        "y": new_heads[snake.id][1],
                        "color": snake.color,
                    }
                )

        self._replenish_food()
        self._check_finished()

    def _kill(self, snake: Snake, cause: str) -> None:
        if not snake.alive:
            return
        snake.alive = False
        snake.death_cause = cause
        snake.death_pos = snake.head
        self.events.append(
            {
                "type": "death",
                "id": snake.id,
                "x": snake.head[0],
                "y": snake.head[1],
                "color": snake.color,
                "cause": cause,
                "cells": [[x, y] for x, y in snake.cells],
            }
        )

    def _check_finished(self) -> None:
        if self.finished:
            return
        alive = self.alive_snakes()
        if len(alive) <= 1:
            self.finished = True
            self.winner_ids = [alive[0].id] if alive else []
            return
        if self.time_limit is not None and self.elapsed + 1e-9 >= self.time_limit:
            # В блице по лимиту времени побеждают выжившие с лучшим счётом.
            self.finished = True
            best_food = max(snake.food for snake in alive)
            self.winner_ids = [
                snake.id for snake in alive if snake.food == best_food
            ]
            self.events.append({"type": "timeout"})

    def _free_cells(self) -> list[tuple[int, int]]:
        occupied: set[tuple[int, int]] = set(self.foods)
        for snake in self.snakes:
            if snake.alive:
                occupied.update(snake.cells)
        free: list[tuple[int, int]] = []
        for y in range(self.zone.y0, self.zone.y1 + 1):
            for x in range(self.zone.x0, self.zone.x1 + 1):
                if (x, y) not in occupied:
                    free.append((x, y))
        return free

    def _replenish_food(self) -> None:
        target = max(
            FOOD_TARGET_MIN,
            min(FOOD_TARGET_MAX, len(self.alive_snakes()) + 3),
        )
        if self.mode == "blitz":
            target += BLITZ_FOOD_BONUS
        if len(self.foods) >= target:
            return
        free = self._free_cells()
        while len(self.foods) < target and free:
            pos = self.rng.choice(free)
            free.remove(pos)
            self.foods.add(pos)

    # ------------------------------------------------------------------
    # Представление для клиента
    # ------------------------------------------------------------------
    def snapshot(self) -> dict:
        return {
            "tick": self.tick,
            "elapsed": round(self.elapsed, 3),
            "width": self.width,
            "height": self.height,
            "mode": self.mode,
            "settings": dict(self.settings),
            "zone": {
                **self.zone.as_dict(),
                "nextShrinkIn": (
                    round(max(0.0, self.next_shrink_at - self.elapsed), 2)
                    if self.next_shrink_at is not None
                    else None
                ),
                "warning": self.warning,
            },
            "foods": [[x, y] for x, y in sorted(self.foods)],
            "snakes": [
                {
                    "id": snake.id,
                    "name": snake.name,
                    "color": snake.color,
                    "cells": (
                        [[x, y] for x, y in snake.cells] if snake.alive else []
                    ),
                    "dir": snake.direction,
                    "alive": snake.alive,
                    "food": snake.food,
                    "deathCause": snake.death_cause,
                    "isBot": snake.is_bot,
                }
                for snake in self.snakes
            ],
            "events": self.events,
            "finished": self.finished,
            "winners": list(self.winner_ids),
        }

    def standings(self) -> list[dict]:
        ordered = sorted(
            self.snakes,
            key=lambda snake: (
                not snake.alive,
                -snake.food,
                snake.name.casefold(),
            ),
        )
        return [
            {
                "id": snake.id,
                "name": snake.name,
                "color": snake.color,
                "alive": snake.alive,
                "food": snake.food,
                "deathCause": snake.death_cause,
                "isBot": snake.is_bot,
            }
            for snake in ordered
        ]
