"""Серверные боты для «Танчиков по локальной сети».

Бот управляет своим танком только через то же состояние ввода, что и
человек: двигает корпус, целится, стреляет с учётом перезарядки и не
видит противника сквозь сталь и кирпич.
"""

from __future__ import annotations

import heapq
import math
import random
from typing import TYPE_CHECKING

from sim import (
    BRICK,
    BUSH,
    EMPTY,
    GRID_H,
    GRID_W,
    STEEL,
    TANK_RADIUS,
    WATER,
    normalize_angle,
)

if TYPE_CHECKING:  # pragma: no cover
    from sim import Tank, World

BLOCKED = (STEEL, WATER)


class BotBrain:
    """Поведение одного бота. Одно решение принимается ~10 раз в секунду."""

    def __init__(self, player_id: str, rng: random.Random | None = None):
        self.player_id = player_id
        self.rng = rng or random.Random()
        self.decide_at = 0.0
        self.target_id: str | None = None
        self.target_seen_at = -10.0
        self.goal: tuple[float, float] | None = None
        self.goal_at = 0.0
        self.path: list[tuple[int, int]] = []
        self.path_at = -10.0
        self.stuck_from = 0.0
        self.last_x: float | None = None
        self.last_y: float | None = None
        self.unstick_until = 0.0
        self.unstick_turn = 1.0

    # ------------------------------------------------------------------
    def update(self, world: "World") -> None:
        tank = world.tank_by_id(self.player_id)
        if tank is None or not tank.alive:
            return
        if world.time < self.decide_at:
            return
        self.decide_at = world.time + 0.09
        self._track_stuck(world, tank)
        enemy = self._pick_target(world, tank)
        if world.time < self.unstick_until:
            self._drive_unstick(world, tank)
            return
        if enemy is not None:
            self._fight(world, tank, enemy)
            return
        self._seek_powerup_or_patrol(world, tank)

    # ------------------------------------------------------------------
    def _track_stuck(self, world: "World", tank: "Tank") -> None:
        if self.last_x is None:
            self.last_x, self.last_y = tank.x, tank.y
            self.stuck_from = world.time
            return
        moved = math.hypot(tank.x - self.last_x, tank.y - self.last_y)
        if moved > 0.18:
            self.last_x, self.last_y = tank.x, tank.y
            self.stuck_from = world.time
            return
        if world.time - self.stuck_from > 1.0:
            self.unstick_until = world.time + 0.55
            self.unstick_turn = 1.0 if self.rng.random() < 0.5 else -1.0
            self.path = []
            self.goal = None
            self.stuck_from = world.time
            self.last_x, self.last_y = tank.x, tank.y

    def _drive_unstick(self, world: "World", tank: "Tank") -> None:
        inp = tank.input
        inp.up = False
        inp.down = True
        inp.left = self.unstick_turn < 0
        inp.right = self.unstick_turn > 0
        inp.fire = False

    def _pick_target(self, world: "World", tank: "Tank") -> "Tank | None":
        visible: list[tuple[float, "Tank"]] = []
        for other in world.tanks:
            if other.id == tank.id or not other.alive:
                continue
            if world.line_of_sight(tank.x, tank.y, other.x, other.y):
                visible.append((math.hypot(other.x - tank.x, other.y - tank.y), other))
        if visible:
            visible.sort(key=lambda item: item[0])
            target = visible[0][1]
            self.target_id = target.id
            self.target_seen_at = world.time
            return target
        # Несколько секунд помним, куда ушёл противник, но стреляем только
        # при прямой видимости.
        if self.target_id and world.time - self.target_seen_at < 2.5:
            remembered = world.tank_by_id(self.target_id)
            if remembered is not None and remembered.alive:
                return remembered
        return None

    # ------------------------------------------------------------------
    def _set_aim(self, tank: "Tank", x: float, y: float) -> None:
        tank.input.aim_x = x
        tank.input.aim_y = y

    def _aim_angle(self, tank: "Tank", x: float, y: float) -> float:
        return math.atan2(y - tank.y, x - tank.x)

    def _fight(self, world: "World", tank: "Tank", enemy: "Tank") -> None:
        distance = math.hypot(enemy.x - tank.x, enemy.y - tank.y)
        visible = world.line_of_sight(tank.x, tank.y, enemy.x, enemy.y)
        # Упреждение по скорости: оцениваем её по последнему движению танка.
        lead = min(0.55, distance / 10.5)
        # Простая оценка направления по ориентации корпуса/башни.
        enemy_speed = 4.0 * (1.5 if enemy.has_effect("speed", world.time) else 1.0)
        ex = enemy.x + math.cos(enemy.turret_angle) * enemy_speed * lead * 0.35
        ey = enemy.y + math.sin(enemy.turret_angle) * enemy_speed * lead * 0.35
        aim_x, aim_y = ex, ey
        target_angle = self._aim_angle(tank, aim_x, aim_y)
        self._set_aim(tank, aim_x, aim_y)

        if world.control_mode == "mouse":
            self._mouse_move_toward(world, tank, enemy.x, enemy.y, keep_range=3.2 if distance < 2.4 else 1.0)
            inp = tank.input
            inp.left = inp.right = inp.up = inp.down = False
            # Двигаемся вокруг цели, если она близко, или подходим на дистанцию.
            if distance < 2.2:
                # Отходим назад, сохраняя манёвр.
                angle = math.atan2(tank.y - enemy.y, tank.x - enemy.x)
                self._mouse_vector(world, tank, math.cos(angle), math.sin(angle), 1.0)
            elif distance > 5.5:
                angle = math.atan2(enemy.y - tank.y, enemy.x - tank.x)
                self._mouse_vector(world, tank, math.cos(angle), math.sin(angle), 1.0)
            else:
                # Круговой манёвр вокруг противника.
                angle = math.atan2(tank.y - enemy.y, tank.x - enemy.x) + 0.7
                self._mouse_vector(world, tank, math.cos(angle), math.sin(angle), 0.8)
            inp.fire = visible and abs(normalize_angle(target_angle - tank.turret_angle)) < 0.14
            self._break_brick_if_blocking(world, tank, enemy.x, enemy.y, visible)
            return

        # Классический режим: разворачиваем корпус к цели и стреляем по нему.
        inp = tank.input
        inp.left = inp.right = inp.up = inp.down = False
        diff = normalize_angle(target_angle - tank.hull_angle)
        if abs(diff) > 0.12:
            if diff > 0:
                inp.right = True
            else:
                inp.left = True
        if abs(diff) < 0.6 and distance > 2.4:
            # Проверяем, не упирается ли танк в стену.
            nx = tank.x + math.cos(tank.hull_angle) * 0.4
            ny = tank.y + math.sin(tank.hull_angle) * 0.4
            if world.aligned(nx, ny, TANK_RADIUS, ignore_tank=tank.id):
                inp.up = True
            else:
                inp.down = True
        elif distance < 1.9:
            inp.down = True
        inp.fire = visible and abs(diff) < 0.13
        if not visible:
            self._go_to(world, tank, enemy.x, enemy.y)

    def _mouse_vector(
        self, world: "World", tank: "Tank", dx: float, dy: float, weight: float = 1.0
    ) -> None:
        length = math.hypot(dx, dy)
        if length < 1e-6:
            return
        dx /= length
        dy /= length
        inp = tank.input
        inp.right = dx > 0.35
        inp.left = dx < -0.35
        inp.down = dy > 0.35
        inp.up = dy < -0.35
        if abs(dx) < 0.35:
            inp.left = inp.right = False
        if abs(dy) < 0.35:
            inp.up = inp.down = False
        # Если впереди препятствие, обходим его боком.
        nx = tank.x + dx * 0.45
        ny = tank.y + dy * 0.45
        if not world.aligned(nx, ny, TANK_RADIUS, ignore_tank=tank.id):
            # Если мешает препятствие, пробуем обойти его по другой оси
            # в сторону цели, а не наугад в противоположную сторону.
            if abs(dx) > abs(dy):
                if abs(dy) > 0.05:
                    inp.down = dy > 0
                    inp.up = not inp.down
                else:
                    inp.up = self.rng.random() < 0.5
                    inp.down = not inp.up
                inp.left = inp.right = False
            else:
                if abs(dx) > 0.05:
                    inp.right = dx > 0
                    inp.left = not inp.right
                else:
                    inp.left = self.rng.random() < 0.5
                    inp.right = not inp.left
                inp.up = inp.down = False

    def _mouse_move_toward(
        self, world: "World", tank: "Tank", x: float, y: float, keep_range: float
    ) -> None:
        dx, dy = x - tank.x, y - tank.y
        distance = math.hypot(dx, dy)
        if distance <= keep_range:
            return
        self._mouse_vector(world, tank, dx, dy)

    def _break_brick_if_blocking(
        self, world: "World", tank: "Tank", x: float, y: float, visible: bool
    ) -> None:
        if visible:
            return
        # Если между танком и целью кирпич, стреляем по нему.
        for step in range(1, 8):
            px = tank.x + math.cos(tank.turret_angle) * step * 0.5
            py = tank.y + math.sin(tank.turret_angle) * step * 0.5
            if world.tile_at(px, py) == BRICK:
                tank.input.fire = tank.input.fire or True
                return

    # ------------------------------------------------------------------
    def _path_step(self, world: "World", tank: "Tank", gx: float, gy: float) -> tuple[int, int] | None:
        start = (int(math.floor(tank.x)), int(math.floor(tank.y)))
        goal = (
            max(0, min(GRID_W - 1, int(math.floor(gx)))),
            max(0, min(GRID_H - 1, int(math.floor(gy)))),
        )
        if start == goal:
            return start
        # Если цель в непроходимой клетке, ищем ближайшую свободную рядом.
        if world.tile_at(gx, gy) in BLOCKED:
            best = None
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    tx, ty = goal[0] + dx, goal[1] + dy
                    if 0 <= tx < GRID_W and 0 <= ty < GRID_H and world.grid[ty][tx] not in BLOCKED:
                        d = abs(tx - start[0]) + abs(ty - start[1])
                        if best is None or d < best[0]:
                            best = (d, (tx, ty))
            if best is None:
                return None
            goal = best[1]
        # Дейкстра: кирпич можно разбить, но это дороже обхода; сталь и вода
        # непроходимы.
        dist: dict[tuple[int, int], float] = {start: 0.0}
        prev: dict[tuple[int, int], tuple[int, int] | None] = {start: None}
        heap: list[tuple[float, int, int]] = [(0.0, start[0], start[1])]
        while heap:
            cost, x, y = heapq.heappop(heap)
            if cost > dist.get((x, y), 1e9):
                continue
            if (x, y) == goal:
                break
            for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                nx, ny = x + dx, y + dy
                if not (0 <= nx < GRID_W and 0 <= ny < GRID_H):
                    continue
                tile = world.grid[ny][nx]
                if tile in BLOCKED:
                    continue
                step_cost = 1.0 if tile in (EMPTY, BUSH) else (8.0 if tile == BRICK else 1.0)
                new_cost = cost + step_cost
                if new_cost < dist.get((nx, ny), 1e9):
                    dist[(nx, ny)] = new_cost
                    prev[(nx, ny)] = (x, y)
                    heapq.heappush(heap, (new_cost, nx, ny))
        if goal not in dist:
            return None
        node: tuple[int, int] | None = goal
        path: list[tuple[int, int]] = []
        while node is not None:
            path.append(node)
            node = prev[node]
        path.reverse()
        return path[1] if len(path) > 1 else None

    def _go_to(self, world: "World", tank: "Tank", gx: float, gy: float) -> None:
        step = self._path_step(world, tank, gx, gy)
        inp = tank.input
        inp.up = inp.down = inp.left = inp.right = False
        if step is None:
            inp.fire = False
            return
        nx, ny = step[0] + 0.5, step[1] + 0.5
        # Если следующая клетка — кирпич, сперва разрушаем его выстрелом.
        tile = world.grid[step[1]][step[0]]
        target_angle = math.atan2(ny - tank.y, nx - tank.x)
        self._set_aim(tank, nx, ny)
        if tile == BRICK:
            if world.control_mode == "mouse":
                if abs(normalize_angle(target_angle - tank.turret_angle)) < 0.2:
                    inp.fire = True
                return
            diff = normalize_angle(target_angle - tank.hull_angle)
            if abs(diff) > 0.15:
                inp.left = diff < 0
                inp.right = diff > 0
            elif abs(normalize_angle(target_angle - tank.hull_angle)) < 0.15:
                inp.fire = True
            return
        if world.control_mode == "mouse":
            # В mouse-режиме корпус едет по мировым осям.
            dx, dy = nx - tank.x, ny - tank.y
            length = math.hypot(dx, dy) or 1.0
            self._mouse_vector(world, tank, dx / length, dy / length)
            inp.fire = False
        else:
            diff = normalize_angle(target_angle - tank.hull_angle)
            if abs(diff) > 0.15:
                inp.left = diff < 0
                inp.right = diff > 0
            else:
                inp.up = True
            inp.fire = False

    def _seek_powerup_or_patrol(self, world: "World", tank: "Tank") -> None:
        target = None
        if world.powerups:
            # Берём ближайший бонус, который сулит пользу.
            target = min(
                world.powerups,
                key=lambda p: math.hypot(p.x - tank.x, p.y - tank.y),
            )
        if target is not None:
            self.goal = (target.x, target.y)
            self._go_to(world, tank, target.x, target.y)
            return
        if (
            self.goal is None
            or world.time > self.goal_at
            or math.hypot(self.goal[0] - tank.x, self.goal[1] - tank.y) < 0.8
        ):
            # Идём в центр или в случайную точку подальше от текущей.
            if self.rng.random() < 0.45:
                self.goal = (GRID_W / 2 + self.rng.uniform(-2, 2), GRID_H / 2 + self.rng.uniform(-2, 2))
            else:
                for _ in range(20):
                    gx = self.rng.uniform(2, GRID_W - 2)
                    gy = self.rng.uniform(2, GRID_H - 2)
                    if world.tile_at(gx, gy) not in BLOCKED:
                        self.goal = (gx, gy)
                        break
            self.goal_at = world.time + 6.0
        self._go_to(world, tank, self.goal[0], self.goal[1])


def update_bots(world: "World", brains: dict[str, BotBrain]) -> None:
    for player_id, brain in brains.items():
        brain.update(world)
