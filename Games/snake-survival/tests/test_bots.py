from __future__ import annotations

import json
import random
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from bots import (  # noqa: E402
    BOT_DIFFICULTIES,
    BOT_TYPES,
    BotBrain,
    bot_display_name,
    normalize_bot_types,
    normalize_difficulty,
    prepare_bot_moves,
)
from simulation import PlayerSpec, Round  # noqa: E402

COLORS = ["#5ee7ff", "#ff5e8a", "#a7ff5e", "#ffb85e"]


def make_round(*ids: str) -> Round:
    specs = [
        PlayerSpec(
            id=player_id,
            name=f"Змейка {index + 1}",
            color=COLORS[index % len(COLORS)],
            is_bot=player_id.startswith("bot"),
        )
        for index, player_id in enumerate(ids)
    ]
    return Round(specs, seed=11)


def run_bots(round_: Round, brains: list[BotBrain], ticks: int) -> None:
    for _ in range(ticks):
        if round_.finished:
            break
        prepare_bot_moves(round_, brains)
        round_.step()


class BotConfigTests(unittest.TestCase):
    def test_three_types_and_difficulties(self) -> None:
        self.assertEqual(BOT_TYPES, ("roam", "collect", "attack"))
        self.assertEqual(BOT_DIFFICULTIES, ("easy", "medium", "hard"))

    def test_types_can_be_combined_and_keep_canonical_order(self) -> None:
        self.assertEqual(
            normalize_bot_types(["attack", "roam", "attack"]),
            ("roam", "attack"),
        )
        self.assertEqual(
            normalize_bot_types(["collect", "roam", "attack"]),
            ("roam", "collect", "attack"),
        )
        self.assertEqual(normalize_bot_types(["unknown"]), ())
        self.assertEqual(normalize_bot_types("roam"), ())

    def test_display_name_mentions_types_and_difficulty(self) -> None:
        self.assertEqual(normalize_difficulty("hard"), "hard")
        self.assertIsNone(normalize_difficulty("nightmare"))
        self.assertIn("Гуляка", bot_display_name(["roam"], "easy"))
        self.assertIn("+", bot_display_name(["collect", "attack"], "hard"))
        self.assertTrue(bot_display_name(["roam", "collect", "attack"], "medium").startswith("Бот-"))


class BotBehaviourTests(unittest.TestCase):
    def test_collector_moves_to_food_and_eats(self) -> None:
        round_ = make_round("bot", "other")
        round_.foods = {(5, 8)}
        round_._replenish_food = lambda: None  # type: ignore[method-assign]
        bot = round_.snakes[0]
        bot.cells = [(5, 5), (4, 5), (3, 5), (2, 5)]
        bot.direction = "right"
        other = round_.snakes[1]
        other.cells = [(40, 25), (41, 25), (42, 25), (43, 25)]
        other.direction = "left"

        brain = BotBrain("bot", ("collect",), "hard", rng=random.Random(2))
        run_bots(round_, [brain], 6)

        self.assertTrue(bot.alive)
        self.assertGreaterEqual(bot.food, 1)
        self.assertEqual(bot.head, (5, 8))
        self.assertGreater(len(bot.cells), 4)

    def test_attacker_cuts_off_opponent_without_dying(self) -> None:
        round_ = make_round("bot", "victim")
        round_.foods.clear()
        round_._replenish_food = lambda: None  # type: ignore[method-assign]
        attacker = round_.snakes[0]
        victim = round_.snakes[1]
        attacker.cells = [(12, 4), (11, 4), (10, 4), (9, 4)]
        attacker.direction = "right"
        victim.cells = [(10, 5), (9, 5), (8, 5), (7, 5)]
        victim.direction = "right"

        brain = BotBrain("bot", ("attack",), "hard", rng=random.Random(1))
        run_bots(round_, [brain], 6)

        self.assertTrue(round_.finished)
        self.assertTrue(attacker.alive)
        self.assertEqual(attacker.cells[0], (13, 5))
        self.assertFalse(victim.alive)
        self.assertEqual(victim.death_cause, "body")
        self.assertEqual(round_.winner_ids, ["bot"])

    def test_roamer_survives_and_changes_direction(self) -> None:
        round_ = make_round("bot1", "bot2")
        brains = [
            BotBrain("bot1", ("roam",), "hard", rng=random.Random(3)),
            BotBrain("bot2", ("roam",), "hard", rng=random.Random(4)),
        ]
        first = round_.snakes[0]
        start = first.head
        seen = {start}
        for _ in range(320):
            prepare_bot_moves(round_, brains)
            round_.step()
            if first.alive:
                seen.add(first.head)
            if round_.finished:
                break
        self.assertFalse(round_.finished)
        self.assertTrue(first.alive)
        self.assertGreater(len(seen), 8)
        self.assertNotEqual(first.head, start)

    def test_bots_work_in_all_game_modes(self) -> None:
        for mode in ("survival", "classic", "blitz"):
            with self.subTest(mode=mode):
                specs = [
                    PlayerSpec(
                        id="bot1",
                        name="Бот 1",
                        color=COLORS[0],
                        is_bot=True,
                    ),
                    PlayerSpec(
                        id="bot2",
                        name="Бот 2",
                        color=COLORS[1],
                        is_bot=True,
                    ),
                ]
                round_ = Round(specs, seed=17, settings={"mode": mode})
                brains = [
                    BotBrain("bot1", ("collect",), "medium", rng=random.Random(5)),
                    BotBrain("bot2", ("roam",), "easy", rng=random.Random(6)),
                ]
                run_bots(round_, brains, 80)
                snapshot = round_.snapshot()
                self.assertEqual(snapshot["mode"], mode)
                self.assertEqual(snapshot["settings"]["mode"], mode)
                self.assertEqual(len(snapshot["snakes"]), 2)

    def test_all_types_and_difficulties_work_and_combine(self) -> None:
        combinations = [
            ("roam",),
            ("collect",),
            ("attack",),
            ("roam", "collect"),
            ("roam", "attack"),
            ("collect", "attack"),
            ("roam", "collect", "attack"),
        ]
        for difficulty in BOT_DIFFICULTIES:
            for index, types in enumerate(combinations):
                with self.subTest(difficulty=difficulty, types=types):
                    round_ = make_round("bot1", "bot2")
                    brains = [
                        BotBrain(
                            "bot1",
                            types,
                            difficulty,
                            rng=random.Random(100 + index),
                        ),
                        BotBrain(
                            "bot2",
                            list(reversed(types)),
                            difficulty,
                            rng=random.Random(200 + index),
                        ),
                    ]
                    run_bots(round_, brains, 180)
                    snapshot = round_.snapshot()
                    encoded = json.dumps(snapshot, ensure_ascii=False)
                    decoded = json.loads(encoded)
                    self.assertEqual(len(decoded["snakes"]), 2)
                    self.assertTrue(
                        all(snake["isBot"] for snake in decoded["snakes"])
                    )
                    self.assertIn("isBot", decoded["snakes"][0])


if __name__ == "__main__":
    unittest.main()
