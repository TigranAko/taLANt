"""Правила боя «Танчики по локальной сети».

Чистая серверная симуляция без сети и браузера. Мир авторитетный:
клиенты присылают только состояние управления, а движение, столкновения,
выстрелы, разрушение кирпича, бонусы и счёт считает этот модуль.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from typing import Callable, Iterable

GRID_W = 28
GRID_H = 18
TICK_RATE = 30
DT = 1.0 / TICK_RATE

TARGET_KILLS = 7
RESPAWN_TIME = 2.0
SPAWN_SHIELD_TIME = 2.0
SHIELD_TIME = 8.0
SPEED_TIME = 8.0
RAPID_TIME = 8.0
TRIPLE_TIME = 8.0
POWERUP_DURATION = {
    "shield": SHIELD_TIME,
    "speed": SPEED_TIME,
    "rapid": RAPID_TIME,
    "triple": TRIPLE_TIME,
}
POWERUP_TYPES = ("shield", "speed", "rapid", "triple")
POWERUP_MAX = 2
POWERUP_INTERVAL = 6.0
POWERUP_FIRST_AT = 4.0

TANK_RADIUS = 0.33
TANK_SPEED = 4.0
TANK_REVERSE_SPEED = 2.6
TANK_TURN_SPEED = 3.0
FIRE_COOLDOWN = 0.68
RAPID_COOLDOWN = 0.22
BULLET_SPEED = 10.5
BULLET_LIFE = 3.0
BULLET_RADIUS = 0.1
TRIPLE_SPREAD = 0.2

CONTROL_MODES = ("mouse", "classic")

EMPTY = 0
BRICK = 1
STEEL = 2
WATER = 3
BUSH = 4

TILE_CHARS = {EMPTY: ".", BRICK: "B", STEEL: "#", WATER: "~", BUSH: "*"}
CHAR_TILES = {value: key for key, value in TILE_CHARS.items()}

SPAWNS = [
    (2.5, 2.5),
    (GRID_W - 2.5, GRID_H - 2.5),
    (GRID_W - 2.5, 2.5),
    (2.5, GRID_H - 2.5),
]
SPAWN_CLEAR_RADIUS = 2


@dataclass(frozen=True)
class PlayerSpec:
    id: str
    name: str
    color: str
    is_bot: bool = False


@dataclass
class InputState:
    up: bool = False
    down: bool = False
    left: bool = False
    right: bool = False
    fire: bool = False
    aim_x: float = 0.0
    aim_y: float = 0.0


@dataclass
class Tank:
    id: str
    name: str
    color: str
    is_bot: bool
    x: float
    y: float
    hull_angle: float
    turret_angle: float
    spawn_index: int
    alive: bool = True
    kills: int = 0
    deaths: int = 0
    respawn_at: float = 0.0
    shield_until: float = 0.0
    spawn_shield_until: float = 0.0
    fire_cd_until: float = 0.0
    effects: dict[str, float] = field(default_factory=dict)
    input: InputState = field(default_factory=InputState)

    def has_effect(self, name: str, now: float) -> bool:
        return self.effects.get(name, 0.0) > now

    def shielded(self, now: float) -> bool:
        return (
            self.shield_until > now
            or self.spawn_shield_until > now
            or self.has_effect("shield", now)
        )


@dataclass
class Bullet:
    id: int
    owner: str
    x: float
    y: float
    vx: float
    vy: float
    life: float = BULLET_LIFE


@dataclass
class Powerup:
    id: int
    kind: str
    x: float
    y: float


def _new_grid() -> list[list[int]]:
    """Пустая арена с внешней стальной рамкой."""
    grid = [[EMPTY for _ in range(GRID_W)] for _ in range(GRID_H)]
    for x in range(GRID_W):
        grid[0][x] = STEEL
        grid[GRID_H - 1][x] = STEEL
    for y in range(GRID_H):
        grid[y][0] = STEEL
        grid[y][GRID_W - 1] = STEEL
    return grid


def _put_sym(grid: list[list[int]], x: int, y: int, tile: int) -> None:
    """Ставит клетку и все её отражения по горизонтали и вертикали."""
    for px, py in (
        (x, y),
        (GRID_W - 1 - x, y),
        (x, GRID_H - 1 - y),
        (GRID_W - 1 - x, GRID_H - 1 - y),
    ):
        if 0 <= px < GRID_W and 0 <= py < GRID_H:
            grid[py][px] = tile


def _clear_spawns(grid: list[list[int]]) -> None:
    """Стартовые площадки должны быть свободны."""
    for sx, sy in SPAWNS:
        cx, cy = int(sx), int(sy)
        for y in range(cy - SPAWN_CLEAR_RADIUS, cy + SPAWN_CLEAR_RADIUS + 1):
            for x in range(cx - SPAWN_CLEAR_RADIUS, cx + SPAWN_CLEAR_RADIUS + 1):
                if 0 < x < GRID_W - 1 and 0 < y < GRID_H - 1:
                    grid[y][x] = EMPTY


def _build_classic(grid: list[list[int]]) -> None:
    """Базовая арена: стальные укрытия, кирпич, вода и кусты."""
    # Стальные укрытия по диагонали от центра.
    for x, y in ((6, 4), (20, 12)):
        _put_sym(grid, x, y, STEEL)
        _put_sym(grid, x + 1, y, STEEL)
        _put_sym(grid, x, y + 1, STEEL)
        _put_sym(grid, x + 1, y + 1, STEEL)
    for x, y in ((10, 2), (17, 2), (10, 14), (17, 14)):
        _put_sym(grid, x, y, STEEL)

    # Разрушаемые кирпичные стены.
    for x, y in ((4, 5), (5, 5), (8, 6), (9, 6), (11, 5), (12, 5), (15, 5), (16, 5)):
        _put_sym(grid, x, y, BRICK)
    for y in (8, 9):
        for x in (9, 10):
            _put_sym(grid, x, y, BRICK)
    for x, y in ((3, 8), (24, 9), (3, 9), (24, 8)):
        _put_sym(grid, x, y, BRICK)

    # Вода непроходима для танков, но снаряды летят над ней.
    for x, y in ((13, 5), (14, 5), (13, 12), (14, 12)):
        _put_sym(grid, x, y, WATER)

    # Кусты скрывают танки, не мешая движению и выстрелам.
    for x, y in ((5, 7), (6, 7), (7, 7), (5, 8), (6, 8), (7, 8)):
        _put_sym(grid, x, y, BUSH)
    for x, y in ((20, 9), (21, 9), (22, 9), (20, 10), (21, 10), (22, 10)):
        _put_sym(grid, x, y, BUSH)
    for x, y in ((11, 8), (12, 8), (15, 8), (16, 8)):
        _put_sym(grid, x, y, BUSH)


def _build_crossroads(grid: list[list[int]]) -> None:
    """Открытые фланги, стальные доты и кирпичные арки вокруг центра."""
    for x in (8, 9):
        for y in (5, 6):
            _put_sym(grid, x, y, STEEL)
    for x in range(11, 17):
        _put_sym(grid, x, 4, BRICK)
    for y in range(7, 11):
        _put_sym(grid, 5, y, BRICK)
    for x, y in ((12, 7), (15, 7)):
        _put_sym(grid, x, y, STEEL)
    for x, y in ((12, 8), (12, 9), (15, 8), (15, 9)):
        _put_sym(grid, x, y, BUSH)
    for x, y in ((3, 8), (3, 9)):
        _put_sym(grid, x, y, WATER)
    for x, y in ((9, 8), (9, 9), (10, 3), (10, 4)):
        _put_sym(grid, x, y, BRICK)


def _build_river(grid: list[list[int]]) -> None:
    """Река поперёк арены с тремя бродами и кустами на берегах."""
    for x in range(3, 13):
        if x in (7, 8):
            continue
        for y in (8, 9):
            _put_sym(grid, x, y, WATER)
    for x in (5, 6, 10, 11):
        _put_sym(grid, x, 7, BUSH)
    for x, y in ((5, 5), (6, 5), (7, 5), (10, 4), (11, 4), (12, 4)):
        _put_sym(grid, x, y, BRICK)
    for x, y in ((13, 6), (14, 6)):
        _put_sym(grid, x, y, STEEL)
    for x, y in ((3, 8), (3, 9)):
        _put_sym(grid, x, y, STEEL)
    for x, y in ((7, 7), (8, 7)):
        _put_sym(grid, x, y, STEEL)


def _build_fortress(grid: list[list[int]]) -> None:
    """Центральная кирпичная твердыня с воротами и стальными бастионами."""
    for x in (11, 12, 15, 16):
        _put_sym(grid, x, 6, BRICK)
    for y in range(7, 11):
        _put_sym(grid, 11, y, BRICK)
        _put_sym(grid, 16, y, BRICK)
    for x, y in ((12, 7), (15, 7), (12, 10), (15, 10)):
        _put_sym(grid, x, y, STEEL)
    for x in (6, 7):
        for y in (5, 6):
            _put_sym(grid, x, y, STEEL)
    for y in range(7, 11):
        _put_sym(grid, 4, y, BRICK)
    for x in (9, 10):
        for y in (8, 9):
            _put_sym(grid, x, y, BUSH)
    for x, y in ((3, 5), (3, 12)):
        _put_sym(grid, x, y, WATER)
    for x in (13, 14):
        _put_sym(grid, x, 4, BRICK)


def _build_islands(grid: list[list[int]]) -> None:
    """Пруды, кирпичные причалы и кусты-острова для манёвра."""
    for x in range(6, 9):
        for y in (4, 5):
            _put_sym(grid, x, y, WATER)
    for x, y in ((5, 8), (5, 9)):
        _put_sym(grid, x, y, WATER)
    for y in range(6, 12):
        _put_sym(grid, 10, y, BRICK)
    for x, y in ((11, 4), (12, 4), (11, 13), (12, 13)):
        _put_sym(grid, x, y, BRICK)
    for x, y in ((12, 7), (15, 7), (12, 10), (15, 10)):
        _put_sym(grid, x, y, STEEL)
    for x in (8, 9):
        for y in (7, 8):
            _put_sym(grid, x, y, BUSH)
    for x in (5, 6, 7):
        _put_sym(grid, x, 12, BUSH)
    for x, y in ((13, 6), (14, 6)):
        _put_sym(grid, x, y, BRICK)
    for x, y in ((8, 14), (9, 14)):
        _put_sym(grid, x, y, STEEL)


@dataclass(frozen=True)
class MapDef:
    id: str
    name: str
    description: str
    builder: Callable[[list[list[int]]], None]


MAP_ORDER = ("classic", "crossroads", "river", "fortress", "islands")
DEFAULT_MAP_ID = MAP_ORDER[0]
MAPS: dict[str, MapDef] = {
    "classic": MapDef(
        "classic",
        "Полигон",
        "Базовая арена: кирпичные стены, стальные укрытия, вода и кусты.",
        _build_classic,
    ),
    "crossroads": MapDef(
        "crossroads",
        "Перекрёсток",
        "Открытые фланги, стальные доты и кирпичные арки вокруг центра.",
        _build_crossroads,
    ),
    "river": MapDef(
        "river",
        "Река",
        "Вода делит арену пополам; три брода и кусты у берегов.",
        _build_river,
    ),
    "fortress": MapDef(
        "fortress",
        "Крепость",
        "Центральная кирпичная твердыня с воротами и стальными бастионами.",
        _build_fortress,
    ),
    "islands": MapDef(
        "islands",
        "Острова",
        "Пруды, кирпичные причалы и кусты-острова для манёвра.",
        _build_islands,
    ),
}

def normalize_map_id(raw: object) -> str:
    """Возвращает известный id карты или карту по умолчанию."""
    if isinstance(raw, str):
        key = raw.strip().lower()
        if key in MAPS:
            return key
    return DEFAULT_MAP_ID


def map_catalog() -> list[dict[str, str]]:
    """Список карт для интерфейса и протокола."""
    return [
        {
            "id": map_id,
            "name": MAPS[map_id].name,
            "description": MAPS[map_id].description,
        }
        for map_id in MAP_ORDER
    ]


def build_map(map_id: str = DEFAULT_MAP_ID) -> list[list[int]]:
    """Симметричная арена 28×18 для выбранной карты."""
    chosen = normalize_map_id(map_id)
    grid = _new_grid()
    MAPS[chosen].builder(grid)
    _clear_spawns(grid)
    return grid

def angle_to(ax: float, ay: float, bx: float, by: float) -> float:
    return math.atan2(by - ay, bx - ax)


def normalize_angle(angle: float) -> float:
    while angle > math.pi:
        angle -= math.tau
    while angle < -math.pi:
        angle += math.tau
    return angle


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


class World:
    """Один матч: арена, танки, снаряды, бонусы и счёт."""

    def __init__(
        self,
        players: Iterable[PlayerSpec],
        control_mode: str = "mouse",
        target_kills: int = TARGET_KILLS,
        seed: int | None = None,
        map_id: str = DEFAULT_MAP_ID,
    ):
        self.players = list(players)
        if not 2 <= len(self.players) <= 4:
            raise ValueError("В матче должно быть от 2 до 4 участников")
        if control_mode not in CONTROL_MODES:
            control_mode = "mouse"
        try:
            target_kills = int(target_kills)
        except (TypeError, ValueError):
            target_kills = TARGET_KILLS
        self.control_mode = control_mode
        self.target_kills = max(1, target_kills)
        self.rng = random.Random(seed)
        self.map_id = normalize_map_id(map_id)
        self.map_name = MAPS[self.map_id].name
        self.grid = build_map(self.map_id)
        self.time = 0.0
        self.tick = 0
        self.finished = False
        self.winner_id: str | None = None
        self.bullets: list[Bullet] = []
        self.powerups: list[Powerup] = []
        self.events: list[dict] = []
        self._next_bullet_id = 1
        self._next_powerup_id = 1
        self.next_powerup_at = POWERUP_FIRST_AT
        self.tanks: list[Tank] = []

        for index, spec in enumerate(self.players):
            sx, sy = SPAWNS[index]
            angle = angle_to(sx, sy, GRID_W / 2, GRID_H / 2)
            self.tanks.append(
                Tank(
                    id=spec.id,
                    name=spec.name,
                    color=spec.color,
                    is_bot=spec.is_bot,
                    x=sx,
                    y=sy,
                    hull_angle=angle,
                    turret_angle=angle,
                    spawn_index=index,
                    input=InputState(aim_x=GRID_W / 2, aim_y=GRID_H / 2),
                )
            )

    # ------------------------------------------------------------------
    # Доступ к состоянию
    # ------------------------------------------------------------------
    def tank_by_id(self, player_id: str) -> Tank | None:
        for tank in self.tanks:
            if tank.id == player_id:
                return tank
        return None

    def aligned(self, x: float, y: float, radius: float, ignore_tank: str | None = None) -> bool:
        """Свободна ли точка с учётом радиуса танка."""
        for dx, dy in ((-radius, -radius), (radius, -radius), (-radius, radius), (radius, radius)):
            px, py = x + dx, y + dy
            tx, ty = int(math.floor(px)), int(math.floor(py))
            if tx < 0 or ty < 0 or tx >= GRID_W or ty >= GRID_H:
                return False
            if self.grid[ty][tx] in (BRICK, STEEL, WATER):
                return False
        if ignore_tank is not None:
            for other in self.tanks:
                if other.id == ignore_tank or not other.alive:
                    continue
                if math.hypot(other.x - x, other.y - y) < TANK_RADIUS * 2:
                    return False
        return True

    def tile_at(self, x: float, y: float) -> int:
        tx, ty = int(math.floor(x)), int(math.floor(y))
        if tx < 0 or ty < 0 or tx >= GRID_W or ty >= GRID_H:
            return STEEL
        return self.grid[ty][tx]

    def line_of_sight(self, ax: float, ay: float, bx: float, by: float) -> bool:
        """Прямая видимость между точками: мешают только сталь и кирпич."""
        distance = math.hypot(bx - ax, by - ay)
        steps = max(1, int(distance / 0.15))
        for index in range(1, steps):
            t = index / steps
            if self.tile_at(ax + (bx - ax) * t, ay + (by - ay) * t) in (STEEL, BRICK):
                return False
        return True

    # ------------------------------------------------------------------
    # Ввод и управление
    # ------------------------------------------------------------------
    def set_input(self, player_id: str, payload: object) -> bool:
        tank = self.tank_by_id(player_id)
        if tank is None or not isinstance(payload, dict):
            return False
        data = payload.get("input", payload)
        if not isinstance(data, dict):
            return False
        inp = tank.input
        inp.up = bool(data.get("up"))
        inp.down = bool(data.get("down"))
        inp.left = bool(data.get("left"))
        inp.right = bool(data.get("right"))
        inp.fire = bool(data.get("fire"))
        for key in ("aim_x", "aim_y"):
            raw = data.get(key)
            if isinstance(raw, (int, float)) and math.isfinite(raw):
                setattr(inp, key, _clamp(float(raw), 0.0, float(max(GRID_W, GRID_H))))
        return True

    def remove_player(self, player_id: str) -> None:
        tank = self.tank_by_id(player_id)
        if tank is None:
            return
        self.tanks.remove(tank)
        self.events.append(
            {"type": "leave", "id": tank.id, "x": tank.x, "y": tank.y, "color": tank.color}
        )
        # Если в бою остался один танк, матч завершается его победой.
        if len(self.tanks) <= 1 and not self.finished:
            self.finished = True
            self.winner_id = self.tanks[0].id if self.tanks else None

    # ------------------------------------------------------------------
    # Шаг симуляции
    # ------------------------------------------------------------------
    def step(self, dt: float = DT) -> None:
        if self.finished:
            return
        self.tick += 1
        self.time += dt
        self.events = []

        for tank in self.tanks:
            if not tank.alive and self.time >= tank.respawn_at:
                self._respawn(tank)
            if tank.alive:
                self._move_tank(tank, dt)
                self._update_tank_actions(tank)

        self._move_bullets(dt)
        self._spawn_powerups()
        self._check_finished()

    def _respawn(self, tank: Tank) -> None:
        # Выбираем стартовую точку, максимально удалённую от живых врагов.
        best_point = SPAWNS[tank.spawn_index]
        best_score = -1.0
        for index, (sx, sy) in enumerate(SPAWNS):
            if any(
                other.alive and other.id != tank.id and math.hypot(other.x - sx, other.y - sy) < 1.0
                for other in self.tanks
            ):
                continue
            score = min(
                (
                    math.hypot(other.x - sx, other.y - sy)
                    for other in self.tanks
                    if other.alive and other.id != tank.id
                ),
                default=10.0,
            )
            # Небольшой бонус своей точке, чтобы танки не менялись местами постоянно.
            if index == tank.spawn_index:
                score += 0.5
            if score > best_score:
                best_score = score
                best_point = (sx, sy)
        tank.x, tank.y = best_point
        angle = angle_to(tank.x, tank.y, GRID_W / 2, GRID_H / 2)
        tank.hull_angle = angle
        tank.turret_angle = angle
        tank.alive = True
        tank.spawn_shield_until = self.time + SPAWN_SHIELD_TIME
        tank.shield_until = 0.0
        tank.fire_cd_until = self.time + 0.25
        tank.effects.clear()
        tank.input.fire = False
        tank.input = InputState(aim_x=GRID_W / 2, aim_y=GRID_H / 2)
        self.events.append(
            {"type": "respawn", "id": tank.id, "x": tank.x, "y": tank.y, "color": tank.color}
        )

    def _move_tank(self, tank: Tank, dt: float) -> None:
        inp = tank.input
        speed = TANK_SPEED * (1.5 if tank.has_effect("speed", self.time) else 1.0)
        if self.control_mode == "mouse":
            mx = (1.0 if inp.right else 0.0) - (1.0 if inp.left else 0.0)
            my = (1.0 if inp.down else 0.0) - (1.0 if inp.up else 0.0)
            length = math.hypot(mx, my)
            if length > 0.0:
                mx /= length
                my /= length
                # Двигаем корпус по направлению движения и отдельно по осям,
                # чтобы танк плавно скользил вдоль стен.
                nx = tank.x + mx * speed * dt
                if self.aligned(nx, tank.y, TANK_RADIUS, ignore_tank=tank.id):
                    tank.x = nx
                ny = tank.y + my * speed * dt
                if self.aligned(tank.x, ny, TANK_RADIUS, ignore_tank=tank.id):
                    tank.y = ny
                if math.hypot(mx, my) > 0.01:
                    target_hull = math.atan2(my, mx)
                    diff = normalize_angle(target_hull - tank.hull_angle)
                    tank.hull_angle += _clamp(diff, -8.0 * dt, 8.0 * dt)
            tank.turret_angle = normalize_angle(
                angle_to(tank.x, tank.y, inp.aim_x, inp.aim_y)
            )
        else:
            turn = (1.0 if inp.right else 0.0) - (1.0 if inp.left else 0.0)
            throttle = (1.0 if inp.up else 0.0) - (1.0 if inp.down else 0.0)
            if turn:
                tank.hull_angle = normalize_angle(
                    tank.hull_angle + turn * TANK_TURN_SPEED * dt
                )
            if throttle:
                move_speed = speed if throttle > 0 else TANK_REVERSE_SPEED * (
                    1.5 if tank.has_effect("speed", self.time) else 1.0
                )
                dx = math.cos(tank.hull_angle) * throttle * move_speed * dt
                dy = math.sin(tank.hull_angle) * throttle * move_speed * dt
                nx, ny = tank.x + dx, tank.y + dy
                if self.aligned(nx, ny, TANK_RADIUS, ignore_tank=tank.id):
                    tank.x, tank.y = nx, ny
                else:
                    # Пробуем проехать только по одной оси (скольжение вдоль стены).
                    if self.aligned(tank.x + dx, tank.y, TANK_RADIUS, ignore_tank=tank.id):
                        tank.x += dx
                    elif self.aligned(tank.x, tank.y + dy, TANK_RADIUS, ignore_tank=tank.id):
                        tank.y += dy
            tank.turret_angle = tank.hull_angle

    def _update_tank_actions(self, tank: Tank) -> None:
        # Подбор бонусов.
        for powerup in list(self.powerups):
            if math.hypot(powerup.x - tank.x, powerup.y - tank.y) <= 0.72:
                self.powerups.remove(powerup)
                tank.effects[powerup.kind] = self.time + POWERUP_DURATION[powerup.kind]
                self.events.append(
                    {
                        "type": "powerup",
                        "id": tank.id,
                        "kind": powerup.kind,
                        "x": powerup.x,
                        "y": powerup.y,
                        "color": tank.color,
                    }
                )
        # Уборка истёкших эффектов.
        for kind in list(tank.effects):
            if tank.effects[kind] <= self.time:
                del tank.effects[kind]
        if tank.input.fire and self.time >= tank.fire_cd_until:
            self._fire(tank)

    def _fire(self, tank: Tank) -> None:
        rapid = tank.has_effect("rapid", self.time)
        triple = tank.has_effect("triple", self.time)
        tank.fire_cd_until = self.time + (RAPID_COOLDOWN if rapid else FIRE_COOLDOWN)
        # Защита после возрождения снимается при первом выстреле.
        if tank.spawn_shield_until > self.time:
            tank.spawn_shield_until = 0.0
        angles = (
            [tank.turret_angle - TRIPLE_SPREAD, tank.turret_angle, tank.turret_angle + TRIPLE_SPREAD]
            if triple
            else [tank.turret_angle]
        )
        for angle in angles:
            vx = math.cos(angle) * BULLET_SPEED
            vy = math.sin(angle) * BULLET_SPEED
            self.bullets.append(
                Bullet(
                    id=self._next_bullet_id,
                    owner=tank.id,
                    x=tank.x + math.cos(angle) * (TANK_RADIUS + 0.12),
                    y=tank.y + math.sin(angle) * (TANK_RADIUS + 0.12),
                    vx=vx,
                    vy=vy,
                )
            )
            self._next_bullet_id += 1
        self.events.append(
            {
                "type": "fire",
                "id": tank.id,
                "x": tank.x,
                "y": tank.y,
                "angle": tank.turret_angle,
                "triple": triple,
                "color": tank.color,
            }
        )

    def _move_bullets(self, dt: float) -> None:
        remaining: list[Bullet] = []
        for bullet in self.bullets:
            bullet.life -= dt
            if bullet.life <= 0.0:
                continue
            # Дробим перемещение на несколько шагов, чтобы быстрый снаряд не
            # проскакивал танк или тонкий кирпич.
            distance = math.hypot(bullet.vx, bullet.vy) * dt
            steps = max(1, int(math.ceil(distance / 0.2)))
            sdt = dt / steps
            removed = False
            for _ in range(steps):
                bullet.x += bullet.vx * sdt
                bullet.y += bullet.vy * sdt
                if not (0.0 <= bullet.x < GRID_W and 0.0 <= bullet.y < GRID_H):
                    removed = True
                    break
                tx, ty = int(math.floor(bullet.x)), int(math.floor(bullet.y))
                tile = self.grid[ty][tx]
                if tile == BRICK:
                    self.grid[ty][tx] = EMPTY
                    self.events.append(
                        {"type": "brick", "x": tx + 0.5, "y": ty + 0.5, "by": bullet.owner}
                    )
                    removed = True
                    break
                if tile == STEEL:
                    self.events.append(
                        {"type": "spark", "x": bullet.x, "y": bullet.y, "by": bullet.owner}
                    )
                    removed = True
                    break
                hit_tank = None
                for tank in self.tanks:
                    if not tank.alive or tank.id == bullet.owner:
                        continue
                    if math.hypot(tank.x - bullet.x, tank.y - bullet.y) <= TANK_RADIUS + BULLET_RADIUS:
                        hit_tank = tank
                        break
                if hit_tank is not None:
                    if hit_tank.shielded(self.time):
                        self.events.append(
                            {
                                "type": "shield",
                                "id": hit_tank.id,
                                "x": bullet.x,
                                "y": bullet.y,
                                "color": hit_tank.color,
                            }
                        )
                    else:
                        self._destroy_tank(hit_tank, bullet.owner)
                    removed = True
                    break
            if not removed:
                remaining.append(bullet)
        self.bullets = remaining

    def _destroy_tank(self, victim: Tank, killer_id: str | None) -> None:
        victim.alive = False
        victim.deaths += 1
        victim.respawn_at = self.time + RESPAWN_TIME
        victim.shield_until = 0.0
        victim.spawn_shield_until = 0.0
        victim.effects.clear()
        killer = self.tank_by_id(killer_id) if killer_id else None
        if killer is not None and killer.id != victim.id:
            killer.kills += 1
        self.events.append(
            {
                "type": "explosion",
                "id": victim.id,
                "x": victim.x,
                "y": victim.y,
                "color": victim.color,
                "by": killer.id if killer is not None else None,
                "killer": killer.name if killer is not None else None,
            }
        )
        if killer is not None and killer.id != victim.id and killer.kills >= self.target_kills:
            self.finished = True
            self.winner_id = killer.id
            self.events.append(
                {
                    "type": "match_over",
                    "winner": killer.id,
                    "name": killer.name,
                    "color": killer.color,
                }
            )

    def _spawn_powerups(self) -> None:
        if self.time < self.next_powerup_at:
            return
        self.next_powerup_at = self.time + POWERUP_INTERVAL
        if len(self.powerups) >= POWERUP_MAX:
            return
        spots = [
            (GRID_W / 2 - 0.5, GRID_H / 2 - 0.5),
            (GRID_W / 2 + 0.5, GRID_H / 2 - 0.5),
            (GRID_W / 2 - 0.5, GRID_H / 2 + 0.5),
            (GRID_W / 2 + 0.5, GRID_H / 2 + 0.5),
        ]
        free = [
            (x, y)
            for x, y in spots
            if self.tile_at(x, y) == EMPTY
            and all(math.hypot(p.x - x, p.y - y) > 0.8 for p in self.powerups)
        ]
        if not free:
            return
        x, y = self.rng.choice(free)
        kind = self.rng.choice(POWERUP_TYPES)
        self.powerups.append(Powerup(self._next_powerup_id, kind, x, y))
        self._next_powerup_id += 1
        self.events.append(
            {"type": "powerup_spawn", "kind": kind, "x": x, "y": y}
        )

    def _check_finished(self) -> None:
        if self.finished:
            return
        alive = [tank for tank in self.tanks if tank.alive]
        # Если остался один участник (остальные вышли), матч завершается.
        if len(self.tanks) >= 2 and len(alive) == 1 and all(
            tank.deaths > 0 for tank in self.tanks if not tank.alive
        ):
            # Это не конец матча: танки возрождаются. Проверяем только
            # реальное отсутствие игроков (remove_player помечает leave).
            pass

    # ------------------------------------------------------------------
    # Снимок состояния
    # ------------------------------------------------------------------
    def map_rows(self) -> list[str]:
        return ["".join(TILE_CHARS[tile] for tile in row) for row in self.grid]

    def standings(self) -> list[dict]:
        ordered = sorted(
            self.tanks,
            key=lambda tank: (-tank.kills, tank.deaths, tank.name.casefold()),
        )
        return [
            {
                "id": tank.id,
                "name": tank.name,
                "color": tank.color,
                "kills": tank.kills,
                "deaths": tank.deaths,
                "alive": tank.alive,
                "isBot": tank.is_bot,
            }
            for tank in ordered
        ]

    def snapshot(self) -> dict:
        now = self.time
        return {
            "tick": self.tick,
            "time": round(self.time, 3),
            "controlMode": self.control_mode,
            "targetKills": self.target_kills,
            "mapId": self.map_id,
            "mapName": self.map_name,
            "map": self.map_rows(),
            "tanks": [
                {
                    "id": tank.id,
                    "name": tank.name,
                    "color": tank.color,
                    "isBot": tank.is_bot,
                    "x": round(tank.x, 3),
                    "y": round(tank.y, 3),
                    "hull": round(tank.hull_angle, 4),
                    "turret": round(tank.turret_angle, 4),
                    "alive": tank.alive,
                    "shield": tank.shielded(now),
                    "kills": tank.kills,
                    "deaths": tank.deaths,
                    "respawnIn": (
                        round(max(0.0, tank.respawn_at - now), 2)
                        if not tank.alive
                        else 0.0
                    ),
                    "effects": {
                        kind: round(max(0.0, until - now), 2)
                        for kind, until in tank.effects.items()
                        if until > now
                    },
                }
                for tank in self.tanks
            ],
            "bullets": [
                {
                    "id": bullet.id,
                    "x": round(bullet.x, 3),
                    "y": round(bullet.y, 3),
                    "vx": round(bullet.vx, 2),
                    "vy": round(bullet.vy, 2),
                }
                for bullet in self.bullets
            ],
            "powerups": [
                {"id": p.id, "kind": p.kind, "x": p.x, "y": p.y}
                for p in self.powerups
            ],
            "events": list(self.events),
            "finished": self.finished,
            "winnerId": self.winner_id,
        }
