"""Боты для «Змейки: Выживание».

У бота есть набор типов поведения (можно совмещать):

* ``roam``    — гуляющий: бродит по безопасным местам зоны;
* ``collect`` — собиратель: ищет ягоды и растёт;
* ``attack``  — нападающий: старается подставиться на пути чужой головы.

Сложность ``easy`` / ``medium`` / ``hard`` управляет аккуратностью,
дальностью планирования, ошибками и тем, насколько рано бот замечает
сжатие зоны.
"""

from __future__ import annotations

import random
from collections import deque
from typing import Any, Iterable

from simulation import (
    DIRECTIONS,
    TICK_RATE,
    Round,
    Snake,
    Zone,
)

BOT_TYPES = ("roam", "collect", "attack")
BOT_TYPE_LABELS = {
    "roam": "Гуляющий",
    "collect": "Собиратель",
    "attack": "Нападающий",
}
BOT_NAME_PARTS = {
    "roam": "Гуляка",
    "collect": "Сборщик",
    "attack": "Охотник",
}
BOT_DIFFICULTIES = ("easy", "medium", "hard")
BOT_DIFFICULTY_LABELS = {
    "easy": "Лёгкий",
    "medium": "Средний",
    "hard": "Тяжёлый",
}
BOT_DIFFICULTY_SHORT = {"easy": "Л", "medium": "С", "hard": "Т"}

DIRECTION_VECTORS = tuple(DIRECTIONS.values())

# Настройки сложности. Все веса подобраны так, чтобы:
#   лёгкий бот часто ошибался и почти не думал о пространстве;
#   средний — уверенно собирал еду и иногда атаковал;
#   тяжёлый — избегал ловушек, заранее уходил от сжатия и точнее бил.
DIFFICULTY_SETTINGS: dict[str, dict[str, float | int]] = {
    "easy": {
        "skip": 0.16,
        "mistake": 0.22,
        "collect": 0.7,
        "attack": 0.4,
        "roam": 0.7,
        "space": 0.025,
        "space_cap": 70,
        "trap_penalty": 0.0,
        "attack_range": 2,
        "shrink_margin": 0.0,
        "jitter": 28.0,
    },
    "medium": {
        "skip": 0.04,
        "mistake": 0.08,
        "collect": 1.0,
        "attack": 0.8,
        "roam": 0.85,
        "space": 0.14,
        "space_cap": 100,
        "trap_penalty": 30.0,
        "attack_range": 4,
        "shrink_margin": 1.2,
        "jitter": 12.0,
    },
    "hard": {
        "skip": 0.0,
        "mistake": 0.0,
        "collect": 1.15,
        "attack": 1.0,
        "roam": 0.9,
        "space": 0.32,
        "space_cap": 130,
        "trap_penalty": 70.0,
        "attack_range": 8,
        "shrink_margin": 3.0,
        "jitter": 4.0,
    },
}


def normalize_bot_types(raw: Any) -> tuple[str, ...]:
    """Оставить только известные типы в каноническом порядке."""
    if not isinstance(raw, (list, tuple, set)):
        return ()
    values = {item for item in raw if isinstance(item, str)}
    return tuple(kind for kind in BOT_TYPES if kind in values)


def normalize_difficulty(raw: Any) -> str | None:
    if isinstance(raw, str) and raw in BOT_DIFFICULTIES:
        return raw
    return None


def bot_display_name(types: Iterable[str], difficulty: str) -> str:
    selected = normalize_bot_types(list(types)) or ("roam",)
    difficulty = normalize_difficulty(difficulty) or "medium"
    parts = "+".join(BOT_NAME_PARTS[kind] for kind in selected)
    return f"Бот-{parts} ({BOT_DIFFICULTY_SHORT[difficulty]})"


class BotBrain:
    """Принимает решения за одну змейку-бота."""

    def __init__(
        self,
        player_id: str,
        types: Iterable[str],
        difficulty: str = "medium",
        rng: random.Random | None = None,
    ):
        self.player_id = player_id
        self.types = normalize_bot_types(list(types)) or ("roam",)
        self.difficulty = normalize_difficulty(difficulty) or "medium"
        self.rng = rng or random.Random()
        self.waypoint: tuple[int, int] | None = None

    def reset(self) -> None:
        self.waypoint = None

    # ------------------------------------------------------------------
    # Решение
    # ------------------------------------------------------------------
    def decide(self, round_: Round) -> bool:
        """Выбрать направление на ближайший шаг.

        Возвращает True, если бот поставил поворот в очередь.
        """
        snake = round_.snake_by_id(self.player_id)
        if (
            snake is None
            or not snake.alive
            or round_.finished
            or snake.pending
        ):
            return False

        settings = DIFFICULTY_SETTINGS[self.difficulty]
        if self.rng.random() < float(settings["skip"]):
            return False

        candidates = [
            direction
            for direction in DIRECTIONS
            if not _is_reverse(direction, snake.direction)
        ]
        analyses = self._analyze(round_)
        zone = self._effective_zone(round_, settings)
        foods = round_.foods

        safe: list[dict[str, Any]] = []
        for direction in candidates:
            dx, dy = DIRECTIONS[direction]
            target = (snake.head[0] + dx, snake.head[1] + dy)
            if not zone.contains(*target):
                continue

            blocked: set[tuple[int, int]] = set()
            for info in analyses:
                other: Snake = info["snake"]
                if other is snake:
                    # Если мы съедим ягоду, хвост не сдвинется.
                    if target in foods:
                        blocked.update(other.cells)
                    else:
                        blocked.update(other.cells[:-1])
                else:
                    blocked.update(info["solid"])

            if target in blocked:
                continue

            head_on = any(
                info["snake"] is not snake and target == info["next_head"]
                for info in analyses
            )
            if head_on:
                continue

            reach = _bfs(target, blocked, zone)
            safe.append(
                {
                    "dir": direction,
                    "target": target,
                    "blocked": blocked,
                    "reach": reach,
                }
            )

        if not safe:
            # Все варианты смертельны — делаем случайный поворот из
            # допустимых (хуже уже не будет).
            direction = self.rng.choice(candidates)
            if direction != snake.direction:
                return round_.set_direction(self.player_id, direction)
            return False

        if self.rng.random() < float(settings["mistake"]):
            choice = self.rng.choice(safe)
        else:
            choice = self._choose(
                round_, snake, analyses, safe, zone, settings
            )

        if choice["dir"] != snake.direction:
            return round_.set_direction(self.player_id, choice["dir"])
        return False

    # ------------------------------------------------------------------
    # Анализ поля
    # ------------------------------------------------------------------
    def _analyze(self, round_: Round) -> list[dict[str, Any]]:
        infos: list[dict[str, Any]] = []
        for other in round_.alive_snakes():
            d0 = other.pending[0] if other.pending else other.direction
            d1 = other.pending[1] if len(other.pending) > 1 else d0
            dx0, dy0 = DIRECTIONS[d0]
            dx1, dy1 = DIRECTIONS[d1]
            next_head = (other.head[0] + dx0, other.head[1] + dy0)
            next_next = (next_head[0] + dx1, next_head[1] + dy1)
            eaten_next = next_head in round_.foods
            solid = other.cells if eaten_next else other.cells[:-1]
            infos.append(
                {
                    "snake": other,
                    "d0": d0,
                    "d1": d1,
                    "next_head": next_head,
                    "next_next": next_next,
                    "solid": set(solid),
                }
            )
        return infos

    def _effective_zone(
        self, round_: Round, settings: dict[str, float | int]
    ) -> Zone:
        """Зона, какой она станет при скором сжатии.

        Средний и тяжёлый боты заранее перестают считать безопасной
        полосу, которая вот-вот отрежется.
        """
        zone = round_.zone
        margin = float(settings["shrink_margin"])
        min_w = getattr(round_, "zone_min_w", 20)
        min_h = getattr(round_, "zone_min_h", 12)
        if zone.width <= min_w and zone.height <= min_h:
            return zone
        step_time = (round_.tick + 1) / TICK_RATE
        if round_.next_shrink_at is not None:
            remaining = round_.next_shrink_at - step_time
            if remaining <= margin:
                check_same_step = round_.next_shrink_at <= step_time + 1e-9
                if margin > 0.0 or check_same_step:
                    x0 = zone.x0 + (1 if zone.width > min_w else 0)
                    x1 = zone.x1 - (1 if zone.width > min_w else 0)
                    y0 = zone.y0 + (1 if zone.height > min_h else 0)
                    y1 = zone.y1 - (1 if zone.height > min_h else 0)
                    return Zone(x0, y0, x1, y1)
        return zone

    def _attack_targets(
        self,
        round_: Round,
        analyses: list[dict[str, Any]],
        zone: Zone,
        settings: dict[str, float | int],
    ) -> set[tuple[int, int]]:
        """Клетки впереди чужих голов, куда стоит успеть встать."""
        targets: set[tuple[int, int]] = set()
        reach_range = int(settings["attack_range"])
        for info in analyses:
            other: Snake = info["snake"]
            if other.id == self.player_id or not other.alive:
                continue
            x, y = other.head
            dx0, dy0 = DIRECTIONS[info["d0"]]
            dx1, dy1 = DIRECTIONS[info["d1"]]
            x += dx0
            y += dy0
            for _step in range(2, reach_range + 1):
                x += dx1
                y += dy1
                if not zone.contains(x, y):
                    break
                targets.add((x, y))
        return targets

    # ------------------------------------------------------------------
    # Оценка направлений
    # ------------------------------------------------------------------
    def _choose(
        self,
        round_: Round,
        snake: Snake,
        analyses: list[dict[str, Any]],
        safe: list[dict[str, Any]],
        zone: Zone,
        settings: dict[str, float | int],
    ) -> dict[str, Any]:
        waypoint = None
        if "roam" in self.types:
            waypoint = self._ensure_waypoint(round_, snake, safe, zone)

        targets: set[tuple[int, int]] = set()
        if "attack" in self.types:
            targets = self._attack_targets(round_, analyses, zone, settings)

        best = safe[0]
        best_score = float("-inf")
        for option in safe:
            reach: dict[tuple[int, int], int] = option["reach"]
            area = len(reach)
            score = self.rng.uniform(0.0, float(settings["jitter"]))

            # Свободное место вокруг: не заходим в тупик.
            score += float(settings["space"]) * min(
                area, int(settings["space_cap"])
            )
            trap_penalty = float(settings["trap_penalty"])
            if trap_penalty > 0.0:
                need = len(snake.cells) + 2
                if area < need:
                    score -= trap_penalty * (need - area)
                elif area <= 2:
                    score -= trap_penalty * 10.0

            # Сбор ягод: чем ближе ягода, тем выше оценка.
            if "collect" in self.types and round_.foods:
                food_dist: int | None = None
                for food in round_.foods:
                    dist = reach.get(food)
                    if dist is not None and (
                        food_dist is None or dist < food_dist
                    ):
                        food_dist = dist
                if food_dist is not None:
                    score += float(settings["collect"]) * (
                        170.0 / (1 + food_dist)
                        + (140.0 if food_dist == 0 else 0.0)
                    )

            # Нападение: занимаем клетку на будущем пути врага.
            if targets:
                target_dist: int | None = None
                for target in targets:
                    dist = reach.get(target)
                    if dist is not None and (
                        target_dist is None or dist < target_dist
                    ):
                        target_dist = dist
                if target_dist is not None:
                    score += float(settings["attack"]) * (
                        240.0
                        if target_dist == 0
                        else 120.0 / (1 + target_dist)
                    )

            # Прогулка: идём к выбранной точке, пока не достигнем её.
            if waypoint is not None:
                dist = reach.get(waypoint)
                if dist is not None:
                    score += float(settings["roam"]) * (
                        95.0 if dist == 0 else 80.0 / (1 + dist)
                    )

            if score > best_score:
                best = option
                best_score = score
        return best

    def _ensure_waypoint(
        self,
        round_: Round,
        snake: Snake,
        safe: list[dict[str, Any]],
        zone: Zone,
    ) -> tuple[int, int] | None:
        current = self.waypoint
        reachable = (
            current is not None
            and zone.contains(*current)
            and current != snake.head
            and any(current in option["reach"] for option in safe)
        )
        if not reachable:
            self.waypoint = self._pick_waypoint(round_, snake, safe, zone)
        return self.waypoint

    def _pick_waypoint(
        self,
        round_: Round,
        snake: Snake,
        safe: list[dict[str, Any]],
        zone: Zone,
    ) -> tuple[int, int] | None:
        union: set[tuple[int, int]] = set()
        for option in safe:
            union.update(option["reach"])
        head = snake.head
        choices = [
            cell
            for cell in union
            if abs(cell[0] - head[0]) + abs(cell[1] - head[1]) >= 3
        ]
        if not choices:
            choices = list(union)
        if not choices:
            return None

        if self.difficulty == "hard" and len(choices) > 1:
            center_x = (zone.x0 + zone.x1) / 2.0
            center_y = (zone.y0 + zone.y1) / 2.0
            choices.sort(
                key=lambda cell: abs(cell[0] - center_x)
                + abs(cell[1] - center_y)
            )
            top = choices[: max(1, len(choices) // 3)]
            return self.rng.choice(top)
        return self.rng.choice(choices)


def prepare_bot_moves(round_: Round, brains: Iterable[BotBrain]) -> None:
    """Дать ботам принять решения перед шагом змейки.

    Змейки двигаются раз в ``MOVE_EVERY`` тиков, поэтому и боты думают
    ровно перед таким шагом.
    """
    if (round_.tick + 1) % round_.move_every != 0:
        return
    for brain in brains:
        brain.decide(round_)


def _is_reverse(direction: str, current: str) -> bool:
    dx, dy = DIRECTIONS[direction]
    cx, cy = DIRECTIONS[current]
    return dx == -cx and dy == -cy


def _bfs(
    start: tuple[int, int],
    blocked: set[tuple[int, int]],
    zone: Zone,
) -> dict[tuple[int, int], int]:
    dist: dict[tuple[int, int], int] = {start: 0}
    queue: deque[tuple[int, int]] = deque([start])
    while queue:
        x, y = queue.popleft()
        next_dist = dist[(x, y)] + 1
        for dx, dy in DIRECTION_VECTORS:
            nx, ny = x + dx, y + dy
            cell = (nx, ny)
            if cell in dist or cell in blocked or not zone.contains(nx, ny):
                continue
            dist[cell] = next_dist
            queue.append(cell)
    return dist
