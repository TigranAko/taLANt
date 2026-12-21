import random
import unittest

from bots import BotBrain, update_bots
from sim import BRICK, EMPTY, GRID_H, GRID_W, STEEL, WATER, PlayerSpec, World


def make_open_world(mode="mouse", target=7, seed=1):
    world = World(
        [
            PlayerSpec("bot", "Бот", "#5ee7ff", is_bot=True),
            PlayerSpec("human", "Игрок", "#ff5e8a"),
        ],
        control_mode=mode,
        target_kills=target,
        seed=seed,
    )
    for y in range(1, GRID_H - 1):
        for x in range(1, GRID_W - 1):
            world.grid[y][x] = EMPTY
    bot, human = world.tanks
    bot.x, bot.y = 5.5, 8.5
    bot.hull_angle = bot.turret_angle = 0.0
    human.x, human.y = 11.5, 8.5
    human.hull_angle = human.turret_angle = 0.0
    human.spawn_shield_until = 0.0
    return world


class BotTests(unittest.TestCase):
    def test_bot_mouse_sees_shoots_and_scores(self):
        world = make_open_world("mouse", seed=2)
        bot, human = world.tanks
        brain = BotBrain(bot.id, random.Random(2))
        for _ in range(150):
            update_bots(world, {bot.id: brain})
            world.step()
            if bot.kills > 0:
                break
        self.assertGreaterEqual(bot.kills, 1)
        self.assertGreaterEqual(human.deaths, 1)

    def test_bot_classic_turns_hull_and_fires_forward(self):
        world = make_open_world("classic", seed=3)
        bot, human = world.tanks
        bot.hull_angle = bot.turret_angle = 3.14159  # смотрит в другую сторону
        brain = BotBrain(bot.id, random.Random(3))
        fired = False
        for _ in range(240):
            update_bots(world, {bot.id: brain})
            world.step()
            if any(e.get("id") == bot.id for e in world.events if e.get("type") == "fire"):
                # В классике выстрел идёт строго по направлению корпуса.
                self.assertAlmostEqual(bot.turret_angle, bot.hull_angle, places=5)
                fired = True
            if bot.kills > 0:
                break
        self.assertTrue(fired)
        self.assertGreaterEqual(bot.kills, 1)

    def test_bot_breaks_brick_blocking_path(self):
        world = make_open_world("mouse", seed=4)
        bot, human = world.tanks
        world.grid[8][8] = BRICK
        human.x, human.y = 11.5, 8.5
        # Полная стальная стена, оставляющая единственный проход через кирпич.
        for y in range(1, GRID_H - 1):
            if y != 8:
                world.grid[y][8] = STEEL
        brain = BotBrain(bot.id, random.Random(4))
        destroyed = False
        for _ in range(180):
            update_bots(world, {bot.id: brain})
            world.step()
            if world.grid[8][8] == EMPTY:
                destroyed = True
                break
        self.assertTrue(destroyed)

    def test_bot_never_enters_blocked_tiles(self):
        world = make_open_world("mouse", seed=5)
        bot, human = world.tanks
        # Кладём воду и сталь на пути и запускаем бота на несколько секунд.
        for y in range(4, 13):
            world.grid[y][7] = WATER
            world.grid[y][8] = STEEL
        brain = BotBrain(bot.id, random.Random(5))
        for _ in range(180):
            update_bots(world, {bot.id: brain})
            world.step()
            self.assertNotEqual(world.tile_at(bot.x, bot.y), WATER)
            self.assertNotEqual(world.tile_at(bot.x, bot.y), STEEL)

    def test_full_match_with_two_bots_finishes(self):
        world = World(
            [
                PlayerSpec("b1", "Бот 1", "#5ee7ff", is_bot=True),
                PlayerSpec("b2", "Бот 2", "#ff5e8a", is_bot=True),
            ],
            control_mode="mouse",
            target_kills=2,
            seed=6,
        )
        brains = {
            "b1": BotBrain("b1", random.Random(6)),
            "b2": BotBrain("b2", random.Random(7)),
        }
        for _ in range(30 * 90):
            update_bots(world, brains)
            world.step()
            if world.finished:
                break
        self.assertTrue(world.finished)
        self.assertIn(world.winner_id, ("b1", "b2"))

    def test_bots_finish_match_on_every_map(self):
        from sim import MAP_ORDER

        for map_id in MAP_ORDER:
            with self.subTest(map_id=map_id):
                world = World(
                    [
                        PlayerSpec("b1", "Бот 1", "#5ee7ff", is_bot=True),
                        PlayerSpec("b2", "Бот 2", "#ff5e8a", is_bot=True),
                    ],
                    control_mode="mouse",
                    target_kills=1,
                    seed=10,
                    map_id=map_id,
                )
                brains = {
                    "b1": BotBrain("b1", random.Random(10)),
                    "b2": BotBrain("b2", random.Random(11)),
                }
                for _ in range(30 * 90):
                    update_bots(world, brains)
                    world.step()
                    for tank in world.tanks:
                        self.assertNotIn(world.tile_at(tank.x, tank.y), (STEEL, WATER))
                    if world.finished:
                        break
                self.assertTrue(world.finished, map_id)


if __name__ == "__main__":
    unittest.main()
