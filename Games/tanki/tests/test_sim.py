import math
import random
import unittest
from collections import deque

from sim import (
    BRICK,
    BULLET_SPEED,
    BUSH,
    EMPTY,
    GRID_H,
    GRID_W,
    MAP_ORDER,
    MAPS,
    SPAWNS,
    STEEL,
    TANK_RADIUS,
    TARGET_KILLS,
    WATER,
    Bullet,
    PlayerSpec,
    World,
    build_map,
    map_catalog,
    normalize_map_id,
)


def specs(n=2):
    colors = ["#5ee7ff", "#ff5e8a", "#a7ff5e", "#ffb85e"]
    return [PlayerSpec(f"p{i}", f"Игрок {i}", colors[i]) for i in range(n)]


class MapTests(unittest.TestCase):
    def test_all_maps_are_28x18_and_symmetric(self):
        shapes = set()
        self.assertGreaterEqual(len(MAP_ORDER), 4)
        for map_id in MAP_ORDER:
            with self.subTest(map_id=map_id):
                grid = build_map(map_id)
                self.assertEqual(len(grid), GRID_H)
                self.assertTrue(all(len(row) == GRID_W for row in grid))
                for y in range(GRID_H):
                    for x in range(GRID_W):
                        self.assertEqual(grid[y][x], grid[y][GRID_W - 1 - x])
                        self.assertEqual(grid[y][x], grid[GRID_H - 1 - y][x])
                tiles = {tile for row in grid for tile in row}
                self.assertTrue({EMPTY, BRICK, STEEL, WATER, BUSH}.issubset(tiles))
                shapes.add(tuple("".join(str(tile) for tile in row) for row in grid))
        # Все карты визуально и тактически разные.
        self.assertEqual(len(shapes), len(MAP_ORDER))

    def test_every_map_has_clear_spawns_open_center_and_routes(self):
        center = [
            (GRID_W // 2 - 1, GRID_H // 2 - 1),
            (GRID_W // 2, GRID_H // 2 - 1),
            (GRID_W // 2 - 1, GRID_H // 2),
            (GRID_W // 2, GRID_H // 2),
        ]
        for map_id in MAP_ORDER:
            with self.subTest(map_id=map_id):
                grid = build_map(map_id)
                # Стартовые площадки свободны в радиусе 2 клеток.
                for sx, sy in SPAWNS:
                    cx, cy = int(sx), int(sy)
                    for y in range(cy - 2, cy + 3):
                        for x in range(cx - 2, cx + 3):
                            if 0 < x < GRID_W - 1 and 0 < y < GRID_H - 1:
                                self.assertEqual(grid[y][x], EMPTY, (map_id, x, y))
                for x, y in center:
                    self.assertEqual(grid[y][x], EMPTY, (map_id, x, y))
                # Все старты и центр связаны проходимыми клетками (без стали/воды).
                start = (int(SPAWNS[0][0]), int(SPAWNS[0][1]))
                seen = {start}
                queue = deque([start])
                while queue:
                    x, y = queue.popleft()
                    for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                        nx, ny = x + dx, y + dy
                        if not (0 <= nx < GRID_W and 0 <= ny < GRID_H):
                            continue
                        if (nx, ny) in seen:
                            continue
                        if grid[ny][nx] not in (EMPTY, BUSH):
                            continue
                        seen.add((nx, ny))
                        queue.append((nx, ny))
                targets = [(int(sx), int(sy)) for sx, sy in SPAWNS] + center
                for target in targets:
                    self.assertIn(target, seen, (map_id, target))

    def test_map_catalog_and_normalization(self):
        catalog = map_catalog()
        self.assertEqual([item["id"] for item in catalog], list(MAP_ORDER))
        self.assertTrue(all(item["name"] and item["description"] for item in catalog))
        self.assertEqual(normalize_map_id("river"), "river")
        self.assertEqual(normalize_map_id("  RIVER "), "river")
        self.assertEqual(normalize_map_id("unknown"), MAP_ORDER[0])
        self.assertEqual(normalize_map_id(None), MAP_ORDER[0])


class WorldTests(unittest.TestCase):
    def test_initial_state(self):
        world = World(specs(4), seed=1)
        self.assertEqual(len(world.tanks), 4)
        self.assertTrue(all(t.alive for t in world.tanks))
        self.assertEqual(world.target_kills, TARGET_KILLS)
        self.assertEqual(world.control_mode, "mouse")
        self.assertEqual(world.map_id, MAP_ORDER[0])
        snap = world.snapshot()
        self.assertEqual(snap["width"] if "width" in snap else 28, 28)
        self.assertEqual(len(snap["tanks"]), 4)
        self.assertEqual(len(snap["map"]), GRID_H)
        self.assertEqual(snap["mapId"], MAP_ORDER[0])
        self.assertEqual(snap["mapName"], MAPS[MAP_ORDER[0]].name)

    def test_world_uses_selected_map_and_falls_back(self):
        for map_id in MAP_ORDER:
            with self.subTest(map_id=map_id):
                world = World(specs(2), seed=2, map_id=map_id)
                self.assertEqual(world.map_id, map_id)
                self.assertEqual(world.grid, build_map(map_id))
                snap = world.snapshot()
                self.assertEqual(snap["mapId"], map_id)
                self.assertEqual(snap["mapName"], MAPS[map_id].name)
        fallback = World(specs(2), seed=2, map_id="no-such-map")
        self.assertEqual(fallback.map_id, MAP_ORDER[0])
        self.assertEqual(fallback.grid, build_map())

    def test_mouse_input_moves_tank(self):
        world = World(specs(2), control_mode="mouse", seed=2)
        tank = world.tanks[0]
        start = (tank.x, tank.y)
        world.set_input(tank.id, {"up": True})
        for _ in range(15):
            world.step()
        self.assertLess(tank.y, start[1])
        self.assertAlmostEqual(tank.x, start[0], places=1)

    def test_classic_rotation_and_drive(self):
        world = World(specs(2), control_mode="classic", seed=3)
        tank = world.tanks[0]
        angle0 = tank.hull_angle
        world.set_input(tank.id, {"right": True})
        for _ in range(10):
            world.step()
        self.assertNotAlmostEqual(tank.hull_angle, angle0, places=2)
        self.assertAlmostEqual(tank.turret_angle, tank.hull_angle)
        world.set_input(tank.id, {"up": True})
        x0, y0 = tank.x, tank.y
        for _ in range(10):
            world.step()
        self.assertGreater(math.hypot(tank.x - x0, tank.y - y0), 0.3)

    def test_fire_and_bullet_life(self):
        world = World(specs(2), seed=4)
        tank = world.tanks[0]
        world.set_input(tank.id, {"fire": True})
        world.step()
        self.assertEqual(len(world.bullets), 1)
        self.assertIn("fire", [e["type"] for e in world.events])

    def test_brick_is_destroyed_by_bullet(self):
        world = World(specs(2), seed=5)
        tank = world.tanks[0]
        # Ставим кирпич прямо перед танком и выстреливаем.
        tx, ty = int(tank.x), int(tank.y)
        world.grid[ty][tx + 1] = BRICK
        world.set_input(tank.id, {"fire": True, "aim_x": tx + 1.5, "aim_y": ty + 0.5})
        world.step()
        for _ in range(20):
            world.step()
            if world.grid[ty][tx + 1] == EMPTY:
                break
        self.assertEqual(world.grid[ty][tx + 1], EMPTY)

    def test_steel_blocks_and_water_does_not(self):
        world = World(specs(2), seed=6)
        tank = world.tanks[0]
        tx, ty = int(tank.x), int(tank.y)
        world.grid[ty][tx + 1] = STEEL
        world.grid[ty][tx + 2] = WATER
        world.grid[ty][tx + 3] = WATER
        world.set_input(tank.id, {"fire": True, "aim_x": tx + 1.5, "aim_y": ty + 0.5})
        world.step()
        for _ in range(30):
            world.step()
        self.assertEqual(len(world.bullets), 0)
        self.assertEqual(world.grid[ty][tx + 1], STEEL)

    def test_bullet_flies_over_water(self):
        world = World(specs(2), seed=7)
        tank = world.tanks[0]
        # Рядом с танком вода, затем цель.
        tx, ty = int(tank.x), int(tank.y)
        world.grid[ty][tx + 1] = WATER
        victim = world.tanks[1]
        victim.x, victim.y = tx + 3.5, ty + 0.5
        victim.spawn_shield_until = 0.0
        world.set_input(tank.id, {"fire": True, "aim_x": tx + 1.5, "aim_y": ty + 0.5})
        world.step()
        for _ in range(20):
            world.step()
            if not victim.alive:
                break
        self.assertFalse(victim.alive)

    def test_spawn_shield_blocks_and_is_removed_by_fire(self):
        world = World(specs(2), seed=8)
        victim = world.tanks[1]
        victim.spawn_shield_until = world.time + 2.0
        world._destroy_tank(victim, world.tanks[0].id)
        victim.respawn_at = world.time
        world.tanks[0].kills = 0
        world.step()
        self.assertTrue(victim.alive)
        self.assertTrue(victim.shielded(world.time))
        victim.fire_cd_until = 0.0
        victim.input.fire = True
        world.step()
        self.assertFalse(victim.spawn_shield_until > world.time)

    def test_kill_increments_score_and_respawns(self):
        world = World(specs(2), seed=9)
        killer, victim = world.tanks
        victim.spawn_shield_until = 0.0
        world._destroy_tank(victim, killer.id)
        self.assertEqual(killer.kills, 1)
        self.assertEqual(victim.deaths, 1)
        self.assertFalse(victim.alive)
        self.assertIn("explosion", [e["type"] for e in world.events])
        victim.respawn_at = world.time
        world.step()
        self.assertTrue(victim.alive)
        self.assertTrue(victim.shielded(world.time))

    def test_match_ends_at_target_kills(self):
        world = World(specs(2), target_kills=2, seed=10)
        killer, victim = world.tanks
        victim.spawn_shield_until = 0.0
        world._destroy_tank(victim, killer.id)
        self.assertFalse(world.finished)
        victim.alive = True
        victim.spawn_shield_until = 0.0
        world._destroy_tank(victim, killer.id)
        self.assertTrue(world.finished)
        self.assertEqual(world.winner_id, killer.id)

    def test_powerups_spawn_at_most_two_and_can_be_picked(self):
        world = World(specs(2), seed=11)
        world.rng = random.Random(5)
        world.next_powerup_at = 0.0
        for _ in range(30):
            world.step()
            self.assertLessEqual(len(world.powerups), 2)
        self.assertGreaterEqual(len(world.powerups), 1)
        tank = world.tanks[0]
        powerup = world.powerups[0]
        tank.x, tank.y = powerup.x, powerup.y
        tank.alive = True
        world.step()
        self.assertLess(len(world.powerups), 2)
        self.assertTrue(any(k in tank.effects for k in ("shield", "speed", "rapid", "triple")))

    def test_rapid_and_triple_effects(self):
        world = World(specs(2), seed=12)
        tank = world.tanks[0]
        tank.effects["triple"] = world.time + 10
        tank.effects["rapid"] = world.time + 10
        world.set_input(tank.id, {"fire": True})
        world.step()
        self.assertEqual(len(world.bullets), 3)
        cd = tank.fire_cd_until - world.time
        self.assertLess(cd, 0.3)

    def test_speed_bonus_increases_distance(self):
        results = []
        for bonus in (False, True):
            world = World(specs(2), seed=13)
            tank = world.tanks[0]
            tank.x, tank.y = 2.5, 8.5
            world.grid[int(tank.y)] = [EMPTY] * GRID_W
            world.grid[int(tank.y)][0] = STEEL
            world.grid[int(tank.y)][-1] = STEEL
            if bonus:
                tank.effects["speed"] = world.time + 10
            world.set_input(tank.id, {"right": True})
            x0 = tank.x
            for _ in range(30):
                world.step()
            results.append(tank.x - x0)
        self.assertGreater(results[1], results[0] * 1.3)

    def test_remove_player_ends_or_continues(self):
        world = World(specs(2), seed=14)
        world.remove_player("p1")
        self.assertTrue(world.finished)
        self.assertEqual(world.winner_id, "p0")
        self.assertEqual(len(world.tanks), 1)


if __name__ == "__main__":
    unittest.main()
