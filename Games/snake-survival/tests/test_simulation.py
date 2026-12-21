from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from simulation import (  # noqa: E402
    GRID_H,
    GRID_W,
    FIELD_PRESETS,
    normalize_settings,
    PlayerSpec,
    Round,
    Zone,
)


def players(count: int = 2) -> list[PlayerSpec]:
    colors = ["#5ee7ff", "#ff5e8a", "#a7ff5e", "#ffb85e"]
    return [
        PlayerSpec(id=f"p{i}", name=f"Игрок {i + 1}", color=colors[i])
        for i in range(count)
    ]


class RoundTests(unittest.TestCase):
    def setUp(self) -> None:
        self.round = Round(players(), seed=7)

    def test_initial_state(self) -> None:
        self.assertEqual(len(self.round.snakes), 2)
        self.assertTrue(all(len(s.cells) == 4 for s in self.round.snakes))
        self.assertGreaterEqual(len(self.round.foods), 4)
        self.assertFalse(self.round.finished)
        self.assertEqual(self.round.zone.width, GRID_W - 2)
        self.assertEqual(self.round.zone.height, GRID_H - 2)

    def test_moves_only_every_second_tick(self) -> None:
        snake = self.round.snakes[0]
        start = snake.head
        self.round.step()
        self.assertEqual(snake.head, start)
        self.round.step()
        self.assertEqual(snake.head, (start[0] + 1, start[1]))

    def test_turn_queue_rejects_reverse_and_duplicate(self) -> None:
        self.assertFalse(self.round.set_direction("p0", "left"))
        self.assertFalse(self.round.set_direction("p0", "right"))
        self.assertTrue(self.round.set_direction("p0", "up"))
        self.assertFalse(self.round.set_direction("p0", "down"))
        self.assertTrue(self.round.set_direction("p0", "left"))
        self.assertFalse(self.round.set_direction("p0", "up"))

    def test_queued_turns_apply_one_per_step(self) -> None:
        self.assertTrue(self.round.set_direction("p0", "up"))
        self.assertTrue(self.round.set_direction("p0", "left"))
        self.round.step()
        self.round.step()
        self.assertEqual(self.round.snakes[0].direction, "up")
        self.round.step()
        self.round.step()
        self.assertEqual(self.round.snakes[0].direction, "left")

    def test_eating_grows_snake_and_scores(self) -> None:
        snake = self.round.snakes[0]
        expected = (snake.head[0] + 1, snake.head[1])
        self.round.foods = {expected}
        self.round._replenish_food = lambda: None  # type: ignore[method-assign]
        self.round.step()
        self.round.step()
        self.assertEqual(snake.food, 1)
        self.assertEqual(len(snake.cells), 5)
        self.assertEqual(snake.head, expected)

    def test_moving_into_vacated_tail_is_allowed(self) -> None:
        snake = self.round.snakes[0]
        snake.cells = [(5, 5), (5, 6), (4, 6), (4, 5)]
        snake.direction = "left"
        self.round.foods.clear()
        self.round._replenish_food = lambda: None  # type: ignore[method-assign]
        self.round._move()
        self.assertTrue(snake.alive)
        self.assertEqual(snake.head, (4, 5))

    def test_growing_into_tail_is_collision(self) -> None:
        snake = self.round.snakes[0]
        snake.cells = [(5, 5), (5, 6), (4, 6), (4, 5)]
        snake.direction = "left"
        self.round.foods = {(4, 5)}
        self.round._replenish_food = lambda: None  # type: ignore[method-assign]
        self.round._move()
        self.assertFalse(snake.alive)
        self.assertEqual(snake.death_cause, "body")

    def test_head_on_collision_kills_both(self) -> None:
        first, second = self.round.snakes
        first.cells = [(5, 5), (4, 5), (3, 5), (2, 5)]
        first.direction = "right"
        second.cells = [(6, 5), (7, 5), (8, 5), (9, 5)]
        second.direction = "left"
        self.round.foods.clear()
        self.round._replenish_food = lambda: None  # type: ignore[method-assign]
        self.round._move()
        self.assertFalse(first.alive)
        self.assertFalse(second.alive)
        self.assertEqual(first.death_cause, "head-on")
        self.assertEqual(second.death_cause, "head-on")
        self.assertTrue(self.round.finished)
        self.assertEqual(self.round.winner_ids, [])

    def test_wall_collision(self) -> None:
        snake = self.round.snakes[0]
        self.round.zone = Zone(0, 0, GRID_W - 1, GRID_H - 1)
        snake.cells = [(1, 0), (2, 0), (3, 0), (4, 0)]
        snake.direction = "up"
        self.round.foods.clear()
        self.round._replenish_food = lambda: None  # type: ignore[method-assign]
        self.round._move()
        self.assertFalse(snake.alive)
        self.assertEqual(snake.death_cause, "wall")

    def test_zone_shrinks_after_time(self) -> None:
        self.round.tick = int(45 * 30) - 1
        self.round.elapsed = self.round.tick / 30
        self.round.next_shrink_at = 45.0
        self.round.step()
        self.assertEqual(self.round.zone.x0, 2)
        self.assertEqual(self.round.zone.y0, 2)
        self.assertEqual(self.round.zone.x1, GRID_W - 3)
        self.assertEqual(self.round.zone.y1, GRID_H - 3)
        self.assertTrue(any(e["type"] == "shrink" for e in self.round.events))

    def test_zone_kills_snake_outside_new_border(self) -> None:
        snake = self.round.snakes[0]
        snake.cells = [(1, 5), (1, 6), (1, 7), (1, 8)]
        snake.direction = "down"
        self.round.tick = int(45 * 30) - 1
        self.round.elapsed = self.round.tick / 30
        self.round.next_shrink_at = 45.0
        self.round.step()
        self.assertFalse(snake.alive)
        self.assertEqual(snake.death_cause, "zone")

    def test_remove_player_ends_round(self) -> None:
        self.round.remove_player("p1")
        self.assertTrue(self.round.finished)
        self.assertEqual(self.round.winner_ids, ["p0"])
        self.assertEqual(self.round.snake_by_id("p1").death_cause, "left")  # type: ignore[union-attr]

    def test_snapshot_is_json_serializable(self) -> None:
        self.round.step()
        self.round.step()
        encoded = json.dumps(self.round.snapshot(), ensure_ascii=False)
        self.assertIn('"snakes"', encoded)
        self.assertIn('"zone"', encoded)

    def test_food_target_uses_alive_count(self) -> None:
        self.round.remove_player("p1")
        self.assertGreaterEqual(len(self.round.foods), 4)


class SettingsTests(unittest.TestCase):
    def test_normalize_settings_accepts_valid_values(self):
        settings = normalize_settings(
            {
                "field": "large",
                "shrink": "fast",
                "speed": "slow",
                "startLength": 6,
                "targetWins": 5,
            }
        )
        self.assertEqual(settings["field"], "large")
        self.assertEqual(settings["shrink"], "fast")
        self.assertEqual(settings["speed"], "slow")
        self.assertEqual(settings["startLength"], 6)
        self.assertEqual(settings["targetWins"], 5)

    def test_normalize_settings_rejects_garbage(self):
        settings = normalize_settings(
            {
                "field": "huge",
                "shrink": 42,
                "speed": "warp",
                "startLength": "много",
                "targetWins": 99,
            }
        )
        self.assertEqual(settings["field"], "classic")
        self.assertEqual(settings["shrink"], "normal")
        self.assertEqual(settings["speed"], "normal")
        self.assertEqual(settings["startLength"], 4)
        self.assertEqual(settings["targetWins"], 3)

    def test_custom_field_changes_round_and_spawns(self):
        for field, (width, height) in FIELD_PRESETS.items():
            with self.subTest(field=field):
                round_ = Round(
                    players(),
                    seed=5,
                    settings={"field": field, "speed": "fast", "startLength": 6},
                )
                self.assertEqual(round_.width, width)
                self.assertEqual(round_.height, height)
                self.assertEqual(round_.move_every, 1)
                self.assertEqual(round_.zone.x1, width - 2)
                self.assertEqual(round_.zone.y1, height - 2)
                for snake in round_.snakes:
                    self.assertEqual(len(snake.cells), 6)
                    for x, y in snake.cells:
                        self.assertTrue(0 < x < width - 1)
                        self.assertTrue(0 < y < height - 1)

    def test_snapshot_reports_dimensions_and_settings(self):
        round_ = Round(
            players(),
            seed=6,
            settings={"field": "small", "speed": "normal", "startLength": 4},
        )
        snapshot = round_.snapshot()
        self.assertEqual(snapshot["width"], 36)
        self.assertEqual(snapshot["height"], 24)
        self.assertEqual(snapshot["settings"]["field"], "small")


if __name__ == "__main__":
    unittest.main()
