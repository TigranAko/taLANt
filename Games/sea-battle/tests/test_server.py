#!/usr/bin/env python3
"""Тесты правил и HTTP-API «Морского боя» (только стандартная библиотека)."""

from __future__ import annotations

import json
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest import mock
from urllib.error import HTTPError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import server  # noqa: E402
from server import Game, GameError, SeaApp, create_server, validate_fleet  # noqa: E402


def cells(spec: list[tuple[int, int, str, int]]) -> list[list[int]]:
    """Строит флот из (строка, столбец, направление, размер)."""
    fleet: list[list[int]] = []
    for row, col, direction, size in spec:
        ship = []
        for step in range(size):
            r = row + (step if direction == "v" else 0)
            c = col + (step if direction == "h" else 0)
            ship.append(r * 10 + c)
        fleet.append(ship)
    return fleet


# Два заведомо корректных флота: 4, 3, 3, 2, 2, 2, 1, 1, 1, 1.
FLEET_A = cells(
    [
        (0, 0, "h", 4),
        (2, 0, "h", 3),
        (4, 0, "h", 3),
        (6, 0, "h", 2),
        (6, 3, "h", 2),
        (6, 6, "h", 2),
        (8, 0, "h", 1),
        (8, 2, "h", 1),
        (8, 4, "h", 1),
        (8, 6, "h", 1),
    ]
)

FLEET_B = cells(
    [
        (0, 9, "v", 4),
        (0, 7, "v", 3),
        (0, 5, "v", 3),
        (0, 3, "v", 2),
        (0, 1, "v", 2),
        (5, 1, "h", 2),
        (5, 4, "h", 1),
        (5, 6, "h", 1),
        (5, 8, "h", 1),
        (7, 0, "h", 1),
    ]
)

CELLS_A = {cell for ship in FLEET_A for cell in ship}
CELLS_B = {cell for ship in FLEET_B for cell in ship}


class FleetValidationTests(unittest.TestCase):
    def test_valid_fleets(self) -> None:
        self.assertEqual(len(validate_fleet(FLEET_A)), 10)
        self.assertEqual(len(validate_fleet(FLEET_B)), 10)

    def test_accepts_any_ship_order(self) -> None:
        shuffled = list(reversed(FLEET_A))
        self.assertEqual(len(validate_fleet(shuffled)), 10)

    def test_rejects_wrong_ship_count(self) -> None:
        with self.assertRaisesRegex(GameError, "ровно 10"):
            validate_fleet(FLEET_A[:-1])

    def test_rejects_wrong_composition(self) -> None:
        # 10 кораблей, но состав другой: нет четвёрки, зато лишняя двойка.
        bad = [list(ship) for ship in FLEET_A]
        bad[0] = [0, 1]  # бывший четырёхпалубный стал двухпалубным
        with self.assertRaisesRegex(GameError, "флот"):
            validate_fleet(bad)

    def test_rejects_diagonal_ship(self) -> None:
        bad = [list(ship) for ship in FLEET_A]
        bad[0] = [0, 11, 20, 31]
        with self.assertRaisesRegex(GameError, "прямым|подряд"):
            validate_fleet(bad)

    def test_rejects_touching_ships(self) -> None:
        # Две однопалубные клетки касаются углом (8,0) и (7,1).
        bad = [list(ship) for ship in FLEET_A]
        # (7,1) свободна: в FLEET_A заняты (6,0),(6,1),(8,0),(8,2) и т.д.
        bad[-1] = [71]
        with self.assertRaisesRegex(GameError, "касаться"):
            validate_fleet(bad)

    def test_rejects_overlap(self) -> None:
        bad = [list(ship) for ship in FLEET_A]
        bad[-1] = [list(FLEET_A[0])[0]]  # однопалубный на клетке четвёрки
        with self.assertRaisesRegex(GameError, "пересекаются"):
            validate_fleet(bad)

    def test_rejects_out_of_bounds_and_non_int(self) -> None:
        bad = [list(ship) for ship in FLEET_A]
        bad[0] = [100, 101, 102, 103]
        with self.assertRaisesRegex(GameError, "вне поля"):
            validate_fleet(bad)

        bad = [list(ship) for ship in FLEET_A]
        bad[-1] = ["80"]
        with self.assertRaisesRegex(GameError, "вне поля"):
            validate_fleet(bad)

        bad = [list(ship) for ship in FLEET_A]
        bad[-1] = [True]
        with self.assertRaisesRegex(GameError, "вне поля"):
            validate_fleet(bad)

    def test_rejects_duplicate_cells_inside_ship(self) -> None:
        bad = [list(ship) for ship in FLEET_A]
        bad[-1] = [80, 80]
        # Состав уже неверный, но проверка дублей срабатывает раньше.
        with self.assertRaises(GameError):
            validate_fleet(bad)


class GameTests(unittest.TestCase):
    def setUp(self) -> None:
        self.game = Game()

    # ---- помощники ----

    def join(self, name: str, token: str | None = None) -> tuple[str, dict]:
        result = self.game.join(name, token)
        return result["token"], result["state"]

    def state(self, token: str) -> dict:
        return self.game.wait_state(token, -1, 0)

    def start_battle(self) -> tuple[str, str, dict, dict]:
        token_a, _ = self.join("Анна")
        token_b, _ = self.join("Борис")
        self.game.place_fleet(token_a, FLEET_A)
        self.game.place_fleet(token_b, FLEET_B)
        state_a = self.state(token_a)
        state_b = self.state(token_b)
        self.assertEqual(state_a["phase"], "battle")
        self.assertEqual(state_b["phase"], "battle")
        return token_a, token_b, state_a, state_b

    def shooter_for(self, token_a: str, token_b: str) -> tuple[str, str]:
        state_a = self.state(token_a)
        if state_a["turn"] == "you":
            return token_a, token_b
        return token_b, token_a

    # ---- лобби ----

    def test_join_waiting_and_placement(self) -> None:
        token_a, state_a = self.join("  Анна   Мария  ")
        self.assertEqual(state_a["phase"], "waiting")
        self.assertEqual(state_a["you"]["name"], "Анна Мария")
        self.assertIsNone(state_a["opponent"])
        self.assertTrue(state_a["players"][0]["online"])
        self.assertIsNone(state_a["players"][1])

        token_b, state_b = self.join("Борис")
        self.assertNotEqual(token_a, token_b)
        self.assertEqual(state_b["phase"], "placement")
        self.assertEqual(state_b["opponent"]["name"], "Анна Мария")
        self.assertEqual(state_b["you"]["name"], "Борис")

        state_a2 = self.state(token_a)
        self.assertEqual(state_a2["phase"], "placement")
        self.assertEqual(state_a2["opponent"]["name"], "Борис")
        self.assertEqual(state_a2["round"], state_b["round"])

    def test_third_player_rejected(self) -> None:
        self.join("Анна")
        self.join("Борис")
        with self.assertRaises(GameError) as ctx:
            self.join("Виктор")
        self.assertEqual(ctx.exception.status, 409)
        self.assertIn("занят", ctx.exception.message)

    def test_name_validation(self) -> None:
        for bad in ("", "   ", None, 42):
            with self.assertRaisesRegex(GameError, "имя"):
                self.game.join(bad)
        with self.assertRaisesRegex(GameError, "не длиннее 20"):
            self.game.join("А" * 21)

    # ---- расстановка ----

    def test_invalid_fleet_rejected_and_not_saved(self) -> None:
        token_a, _ = self.join("Анна")
        self.join("Борис")
        with self.assertRaises(GameError):
            self.game.place_fleet(token_a, [[0, 1]])
        state = self.state(token_a)
        self.assertFalse(state["you"]["ready"])
        self.assertEqual(state["boards"]["own"]["fleet"], [])

    def test_cannot_place_twice(self) -> None:
        token_a, _ = self.join("Анна")
        self.join("Борис")
        self.game.place_fleet(token_a, FLEET_A)
        with self.assertRaisesRegex(GameError, "уже подтверждена"):
            self.game.place_fleet(token_a, FLEET_B)

    def test_battle_starts_only_when_both_ready(self) -> None:
        token_a, _ = self.join("Анна")
        token_b, _ = self.join("Борис")
        state = self.game.place_fleet(token_a, FLEET_A)
        self.assertEqual(state["phase"], "placement")
        self.assertTrue(state["you"]["ready"])
        self.assertFalse(state["opponent"]["ready"])
        state_b = self.state(token_b)
        self.assertTrue(state_b["opponent"]["ready"])
        self.assertTrue(state_b["opponent"]["placed"])
        self.assertFalse(state_b["you"]["ready"])

        state_b = self.game.place_fleet(token_b, FLEET_B)
        self.assertEqual(state_b["phase"], "battle")
        self.assertIn(state_b["turn"], ("you", "opponent"))
        state_a = self.state(token_a)
        self.assertEqual(state_a["turn"] == "you", state_b["turn"] == "opponent")
        self.assertIsNone(state_a["winner"])

    def test_opponent_fleet_is_hidden_before_and_during_battle(self) -> None:
        token_a, token_b, state_a, state_b = self.start_battle()

        for state in (state_a, state_b):
            self.assertEqual(state["boards"]["enemy"]["fleet"], [])
            self.assertEqual(state["boards"]["enemy"]["hits"], [])
            self.assertEqual(state["boards"]["enemy"]["sunk"], [])
            self.assertEqual(len(state["boards"]["own"]["fleet"]), 10)

        # В публичных данных соперника нет координат кораблей.
        for state in (state_a, state_b):
            self.assertEqual(
                set(state["opponent"].keys()),
                {"seat", "name", "online", "ready", "placed"},
            )

        # После первого выстрела флот по-прежнему скрыт.
        shooter, _ = self.shooter_for(token_a, token_b)
        state = self.game.shot(shooter, 99)
        self.assertEqual(state["boards"]["enemy"]["fleet"], [])
        self.assertNotIn(99, CELLS_A | CELLS_B)

    # ---- бой ----

    def test_hit_keeps_turn_miss_passes_turn_and_sinking_marks_area(self) -> None:
        token_a, token_b, state_a, _ = self.start_battle()
        shooter, other = self.shooter_for(token_a, token_b)

        # Соперник shooter — это игрок B (если первый ход у A) или A.
        enemy_fleet = FLEET_B if shooter == token_a else FLEET_A
        own_fleet = FLEET_A if shooter == token_a else FLEET_B
        four_ship = max(enemy_fleet, key=len)
        self.assertEqual(len(four_ship), 4)

        # Стреляем по четырёхпалубному: каждый выстрел — попадание,
        # ход должен оставаться у shooter.
        for cell in four_ship:
            state = self.game.shot(shooter, cell)
            self.assertEqual(state["turn"], "you")
            self.assertEqual(state["phase"], "battle")

        self.assertEqual(state["boards"]["enemy"]["sunk"], [four_ship])
        # Вокруг потопленного корабля все соседние клетки (включая углы)
        # автоматически открываются как промахи.
        enemy_cells = {c for ship in enemy_fleet for c in ship}
        auto_misses: set[int] = set()
        for ship_cell in four_ship:
            auto_misses.update(server.neighbors(ship_cell))
        auto_misses -= enemy_cells
        self.assertTrue(auto_misses)
        self.assertTrue(auto_misses.issubset(set(state["boards"]["enemy"]["misses"])))

        # По автоматически отмеченной клетке стрелять нельзя.
        auto_miss_cell = sorted(auto_misses)[0]
        with self.assertRaisesRegex(GameError, "уже стреляли"):
            self.game.shot(shooter, auto_miss_cell)
        # И по клетке потопленного корабля тоже.
        with self.assertRaisesRegex(GameError, "уже стреляли"):
            self.game.shot(shooter, four_ship[0])

        # Промах по заведомо пустой клетке (9,9) передаёт ход.
        self.assertNotIn(99, {c for ship in enemy_fleet for c in ship})
        state = self.game.shot(shooter, 99)
        self.assertEqual(state["turn"], "opponent")
        self.assertEqual(state["phase"], "battle")

        # Теперь стреляет other по своему полю соперника: клетка 99 у него
        # ещё не обстреляна, это промах, и ход возвращается к shooter.
        self.assertNotIn(99, {c for ship in own_fleet for c in ship})
        state_other = self.game.shot(other, 99)
        self.assertEqual(state_other["turn"], "opponent")

        # Повторный выстрел shooter по клетке 99 запрещён.
        with self.assertRaisesRegex(GameError, "уже стреляли"):
            self.game.shot(shooter, 99)

        # shooter промахивается по клетке 97 и передаёт ход other.
        self.assertNotIn(97, {c for ship in enemy_fleet for c in ship})
        self.assertEqual(self.game.shot(shooter, 97)["turn"], "opponent")

        # other стреляет по первому кораблю флота shooter: попадание,
        # ход остаётся у other.
        target = own_fleet[0][0]
        state_other = self.game.shot(other, target)
        self.assertEqual(state_other["turn"], "you")
        self.assertEqual(state_other["boards"]["enemy"]["hits"], [target])

        # Ход shooter сейчас невозможен.
        with self.assertRaisesRegex(GameError, "ход соперника"):
            self.game.shot(shooter, 98)

    def test_shot_validation(self) -> None:
        token_a, _ = self.join("Анна")
        token_b, _ = self.join("Борис")
        with self.assertRaisesRegex(GameError, "не бой"):
            self.game.shot(token_b, 0)
        self.game.place_fleet(token_a, FLEET_A)
        self.game.place_fleet(token_b, FLEET_B)

        shooter, other = self.shooter_for(token_a, token_b)
        for bad in (-1, 100, "0", None, True, 1.5):
            with self.assertRaisesRegex(GameError, "клетка"):
                self.game.shot(shooter, bad)
        with self.assertRaisesRegex(GameError, "ход соперника"):
            self.game.shot(other, 0)

    def test_full_game_until_victory(self) -> None:
        token_a, token_b, state_a, _ = self.start_battle()
        shooter, other = self.shooter_for(token_a, token_b)
        known = {token_a: set(), token_b: set()}

        for _ in range(150):
            current = self.state(shooter)
            if current["phase"] == "finished":
                break
            enemy_board = current["boards"]["enemy"]
            known[shooter] = set(enemy_board["hits"]) | set(enemy_board["misses"])
            cell = next(c for c in range(100) if c not in known[shooter])
            known[shooter].add(cell)
            result = self.game.shot(shooter, cell)
            if result["phase"] == "finished":
                break
            if result["turn"] == "opponent":
                shooter, other = other, shooter

        final_a = self.state(token_a)
        final_b = self.state(token_b)
        for final in (final_a, final_b):
            self.assertEqual(final["phase"], "finished")
            self.assertIsNotNone(final["result"])
            self.assertEqual(final["result"]["reason"], "victory")
            self.assertIsNone(final["turn"])
            # В конце партии оба флота раскрываются.
            self.assertEqual(
                sorted(len(s) for s in final["boards"]["enemy"]["fleet"]),
                sorted(server.FLEET_SPEC),
            )

        self.assertTrue(final_a["result"]["you_won"] != final_b["result"]["you_won"])
        winner_final = final_a if final_a["result"]["you_won"] else final_b
        self.assertEqual(len(winner_final["boards"]["enemy"]["sunk"]), 10)
        self.assertTrue(final_a["can_rematch"])
        self.assertTrue(final_b["can_rematch"])

        # После победы стрелять уже нельзя.
        with self.assertRaises(GameError):
            self.game.shot(shooter, 0)

    # ---- реванш, выход, переподключение ----

    def finish_game(self, token_a: str, token_b: str) -> None:
        """Быстро доводит партию до победы первого игрока."""
        shooter, other = self.shooter_for(token_a, token_b)
        for _ in range(150):
            current = self.state(shooter)
            if current["phase"] == "finished":
                break
            board = current["boards"]["enemy"]
            known = set(board["hits"]) | set(board["misses"])
            cell = next(c for c in range(100) if c not in known)
            result = self.game.shot(shooter, cell)
            if result["phase"] == "finished":
                break
            if result["turn"] == "opponent":
                shooter, other = other, shooter
        self.assertEqual(self.state(token_a)["phase"], "finished")

    def test_rematch_resets_round_when_both_agree(self) -> None:
        token_a, token_b, _, _ = self.start_battle()
        self.finish_game(token_a, token_b)
        before = self.state(token_a)

        state = self.game.request_rematch(token_a)
        self.assertEqual(state["phase"], "finished")
        self.assertTrue(state["rematch"]["you"])
        self.assertFalse(state["rematch"]["opponent"])

        # Повторное нажатие не ломает состояние.
        state = self.game.request_rematch(token_a)
        self.assertEqual(state["phase"], "finished")

        state = self.game.request_rematch(token_b)
        self.assertEqual(state["phase"], "placement")
        self.assertGreater(state["round"], before["round"])
        self.assertEqual(state["boards"]["own"]["fleet"], [])
        self.assertFalse(state["you"]["ready"])
        self.assertIsNone(state["result"])
        state_a = self.state(token_a)
        self.assertEqual(state_a["phase"], "placement")
        self.assertFalse(state_a["you"]["ready"])
        self.assertFalse(self.state(token_b)["you"]["ready"])

        # Во время расстановки реванш недоступен.
        with self.assertRaises(GameError):
            self.game.request_rematch(token_a)

    def test_rematch_not_available_for_forfeit(self) -> None:
        token_a, token_b, _, _ = self.start_battle()
        state = self.game.leave(token_b)
        self.assertEqual(state["phase"], "finished")
        self.assertEqual(state["result"]["reason"], "forfeit")
        self.assertFalse(state["can_rematch"])
        with self.assertRaises(GameError):
            self.game.request_rematch(token_a)

    def test_leave_during_battle_is_forfeit(self) -> None:
        token_a, token_b, _, _ = self.start_battle()
        state = self.game.leave(token_b)
        self.assertEqual(state["phase"], "finished")
        self.assertTrue(state["result"]["you_won"])
        self.assertEqual(state["result"]["reason"], "forfeit")
        self.assertEqual(state["result"]["loser_name"], "Борис")
        self.assertEqual(state["winner"], "you")
        self.assertIsNone(state["opponent"])
        self.assertFalse(state["can_rematch"])

        # Вышедший игрок больше не может пользоваться старым токеном.
        with self.assertRaises(GameError) as ctx:
            self.state(token_b)
        self.assertEqual(ctx.exception.status, 401)

        # На освободившееся место может зайти новый игрок — начнётся
        # новый раунд с расстановки, а прежний победитель остаётся.
        token_c, state_c = self.join("Виктор")
        self.assertEqual(state_c["phase"], "placement")
        self.assertEqual(state_c["opponent"]["name"], "Анна")
        state_after = self.state(token_a)
        self.assertEqual(state_after["phase"], "placement")
        self.assertEqual(state_after["opponent"]["name"], "Виктор")
        self.assertFalse(state_after["you"]["ready"])
        self.assertIsNone(state_after["result"])

    def test_leave_during_placement_returns_opponent_to_waiting(self) -> None:
        token_a, _ = self.join("Анна")
        token_b, _ = self.join("Борис")
        self.game.place_fleet(token_a, FLEET_A)
        round_before = self.state(token_a)["round"]
        state = self.game.leave(token_a)
        self.assertEqual(state["phase"], "waiting")
        self.assertFalse(state["you"]["ready"])
        self.assertEqual(state["boards"]["own"]["fleet"], [])
        self.assertIsNone(state["opponent"])
        self.assertGreater(state["round"], round_before)
        with self.assertRaises(GameError):
            self.state(token_a)
        # Борис может позвать нового соперника.
        token_c, state_c = self.join("Виктор")
        self.assertEqual(state_c["phase"], "placement")
        self.assertEqual(state_c["opponent"]["name"], "Борис")

    def test_leave_from_finished_keeps_result_for_opponent(self) -> None:
        token_a, token_b, _, _ = self.start_battle()
        self.finish_game(token_a, token_b)
        state = self.game.leave(token_a)
        self.assertEqual(state["phase"], "finished")
        self.assertIsNotNone(state["result"])
        self.assertFalse(state["can_rematch"])
        self.assertIsNone(state["opponent"])
        # Оставшийся игрок может начать поиск нового соперника.
        state = self.game.release_opponent(token_b)
        self.assertEqual(state["phase"], "waiting")
        self.assertIsNone(state["opponent"])
        token_c, state_c = self.join("Виктор")
        self.assertEqual(state_c["phase"], "placement")

    def test_release_opponent_after_finish_invalidates_opponent(self) -> None:
        token_a, token_b, _, _ = self.start_battle()
        self.finish_game(token_a, token_b)
        state = self.game.release_opponent(token_a)
        self.assertEqual(state["phase"], "waiting")
        self.assertIsNone(state["opponent"])
        with self.assertRaises(GameError) as ctx:
            self.state(token_b)
        self.assertEqual(ctx.exception.status, 401)
        # Новый игрок займёт свободное место.
        token_c, state_c = self.join("Виктор")
        self.assertEqual(state_c["phase"], "placement")
        self.assertEqual(state_c["opponent"]["name"], "Анна")

    def test_release_online_opponent_forbidden_during_placement(self) -> None:
        token_a, token_b, _, _ = self.start_battle()
        with self.assertRaisesRegex(GameError, "ещё в сети"):
            self.game.release_opponent(token_a)

    def test_release_offline_opponent_during_battle_gives_forfeit_win(self) -> None:
        token_a, token_b, _, _ = self.start_battle()
        opponent = self.game.seats[1] if token_a == self.game.seats[0].token else self.game.seats[0]
        self.assertIsNotNone(opponent)
        opponent.online_until = time.monotonic() - 1.0

        state = self.state(token_a)
        self.assertFalse(state["opponent"]["online"])
        self.assertTrue(state["can_release_opponent"])

        state = self.game.release_opponent(token_a)
        self.assertEqual(state["phase"], "finished")
        self.assertEqual(state["result"]["reason"], "forfeit")
        self.assertTrue(state["result"]["you_won"])
        self.assertIsNone(state["opponent"])
        with self.assertRaises(GameError):
            self.state(token_b)
        # Место свободно — следующий игрок начнёт новый раунд.
        token_c, state_c = self.join("Виктор")
        self.assertEqual(state_c["phase"], "placement")

    def test_release_offline_opponent_during_placement(self) -> None:
        token_a, _ = self.join("Анна")
        token_b, _ = self.join("Борис")
        self.game.place_fleet(token_a, FLEET_A)
        self.game.seats[1].online_until = time.monotonic() - 1.0  # type: ignore[union-attr]
        state = self.game.release_opponent(token_a)
        self.assertEqual(state["phase"], "waiting")
        self.assertFalse(state["you"]["ready"])
        self.assertIsNone(state["opponent"])
        with self.assertRaises(GameError):
            self.state(token_b)

    def test_reconnect_with_token(self) -> None:
        token_a, state_a = self.join("Анна")
        again = self.game.join("Другое имя", token_a)
        self.assertEqual(again["token"], token_a)
        self.assertEqual(again["state"]["you"]["name"], "Анна")
        self.assertEqual(again["state"]["you"]["seat"], state_a["you"]["seat"])

        token_b, _ = self.join("Борис")
        # Переподключение после истечения ONLINE_TTL поднимает версию.
        self.game.seats[0].online_until = time.monotonic() - 1.0  # type: ignore[union-attr]
        version_before = self.state(token_b)["version"]
        self.game.join("Анна", token_a)
        self.assertGreater(self.state(token_b)["version"], version_before)

        # Чужой/просроченный токен при полном столе не даёт войти.
        with self.assertRaises(GameError) as ctx:
            self.game.join("Самозванец", "чужой-токен")
        self.assertEqual(ctx.exception.status, 409)
        # Пустой стол: неизвестный токен просто создаёт нового игрока.
        game2 = Game()
        result = game2.join("Новый", "неизвестный-токен")
        self.assertNotEqual(result["token"], "неизвестный-токен")
        self.assertEqual(result["state"]["phase"], "waiting")

    # ---- длинный опрос ----

    def test_wait_state_returns_immediately_when_version_differs(self) -> None:
        token_a, _ = self.join("Анна")
        start = time.monotonic()
        state = self.game.wait_state(token_a, -1, timeout=5)
        self.assertLess(time.monotonic() - start, 0.5)
        self.assertEqual(state["phase"], "waiting")

    def test_wait_state_times_out_without_changes(self) -> None:
        token_a, state_a = self.join("Анна")
        start = time.monotonic()
        state = self.game.wait_state(token_a, state_a["version"], timeout=0.12)
        elapsed = time.monotonic() - start
        self.assertGreaterEqual(elapsed, 0.08)
        self.assertLess(elapsed, 1.0)
        self.assertEqual(state["version"], state_a["version"])

    def test_long_poll_wakes_up_on_opponent_action(self) -> None:
        token_a, _ = self.join("Анна")
        token_b, _ = self.join("Борис")
        state = self.game.place_fleet(token_a, FLEET_A)
        waiter_started = threading.Event()
        result: dict = {}

        def waiter() -> None:
            waiter_started.set()
            result["state"] = self.game.wait_state(token_a, state["version"], timeout=5)

        thread = threading.Thread(target=waiter)
        thread.start()
        self.assertTrue(waiter_started.wait(1))
        time.sleep(0.15)
        self.assertNotIn("state", result)
        start = time.monotonic()
        self.game.place_fleet(token_b, FLEET_B)
        thread.join(3)
        self.assertFalse(thread.is_alive())
        self.assertLess(time.monotonic() - start, 2.0)
        self.assertEqual(result["state"]["phase"], "battle")
        self.assertGreater(result["state"]["version"], state["version"])

    def test_long_poll_rejects_released_session_while_waiting(self) -> None:
        token_a, state_a = self.join("Анна")
        token_b, state_b = self.join("Борис")
        result: dict = {}

        def waiter() -> None:
            try:
                self.game.wait_state(token_b, state_b["version"], timeout=5)
            except GameError as error:
                result["error"] = error

        thread = threading.Thread(target=waiter)
        thread.start()
        time.sleep(0.15)
        # Пока Борис в сети, освободить его место нельзя.
        with self.assertRaisesRegex(GameError, "ещё в сети"):
            self.game.release_opponent(token_a)
        self.assertNotIn("error", result)
        # После исчезновения Бориса его ожидающий запрос завершается 401.
        self.game.seats[1].online_until = time.monotonic() - 1.0  # type: ignore[union-attr]
        self.game.release_opponent(token_a)
        thread.join(3)
        self.assertFalse(thread.is_alive())
        self.assertIn("error", result)
        self.assertEqual(result["error"].status, 401)


class HttpApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.httpd = create_server("127.0.0.1", 0)
        cls.port = cls.httpd.server_address[1]
        cls.base = f"http://127.0.0.1:{cls.port}"
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()

    def setUp(self) -> None:
        # У каждого HTTP-теста своя чистая партия.
        self.httpd.app = SeaApp()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.thread.join(3)

    def request(
        self,
        method: str,
        path: str,
        body: dict | None = None,
        token: str | None = None,
    ) -> tuple[int, dict]:
        data = json.dumps(body).encode("utf-8") if body is not None else None
        headers = {"Content-Type": "application/json"}
        if token:
            headers["X-Player-Token"] = token
        request = Request(self.base + path, data=data, method=method, headers=headers)
        try:
            with urlopen(request, timeout=10) as response:
                return response.status, json.loads(response.read().decode("utf-8"))
        except HTTPError as error:
            return error.code, json.loads(error.read().decode("utf-8"))

    def test_static_files_served(self) -> None:
        for path, expected in (
            ("/", "Морской бой"),
            ("/index.html", "Морской бой"),
            ("/style.css", "--accent"),
            ("/app.js", "use strict"),
        ):
            with urlopen(self.base + path, timeout=5) as response:
                body = response.read().decode("utf-8")
                self.assertEqual(response.status, 200)
                self.assertIn(expected, body)
                # Никаких внешних ресурсов: только локальные файлы.
                self.assertNotIn("https://", body)
                self.assertNotIn("http://", body.replace("http://localhost", ""))

    def test_http_game_flow_and_errors(self) -> None:
        status, joined_a = self.request("POST", "/api/join", {"name": "Анна"})
        self.assertEqual(status, 200)
        token_a = joined_a["token"]
        self.assertEqual(joined_a["state"]["phase"], "waiting")

        status, joined_b = self.request("POST", "/api/join", {"name": "Борис"})
        self.assertEqual(status, 200)
        token_b = joined_b["token"]
        self.assertEqual(joined_b["state"]["phase"], "placement")

        # Явный вход за занятый стол запрещён.
        status, error = self.request(
            "POST",
            "/api/join",
            {"name": "Третий", "table": joined_a["table"]},
        )
        self.assertEqual(status, 409)
        self.assertIn("error", error)

        # Без кода стола третий игрок получает собственный стол.
        status, joined_c = self.request("POST", "/api/join", {"name": "Третий"})
        self.assertEqual(status, 200)
        self.assertNotEqual(joined_c["table"], joined_a["table"])
        self.assertEqual(joined_c["state"]["phase"], "waiting")

        status, error = self.request("GET", "/api/state?since=0")
        self.assertEqual(status, 401)
        self.assertIn("error", error)

        status, error = self.request("POST", "/api/join", {"name": "   "})
        self.assertEqual(status, 400)

        status, placed = self.request("POST", "/api/place", {"fleet": FLEET_A}, token_a)
        self.assertEqual(status, 200)
        self.assertEqual(placed["state"]["phase"], "placement")

        status, error = self.request("POST", "/api/place", {"fleet": [[0]]}, token_b)
        self.assertEqual(status, 400)

        status, placed = self.request("POST", "/api/place", {"fleet": FLEET_B}, token_b)
        self.assertEqual(status, 200)
        state_b = placed["state"]
        self.assertEqual(state_b["phase"], "battle")

        status, fetched = self.request(
            "GET", f"/api/state?since=-1", token=token_a
        )
        self.assertEqual(status, 200)
        state_a = fetched["state"]
        self.assertEqual(state_a["phase"], "battle")
        self.assertEqual(state_a["boards"]["enemy"]["fleet"], [])

        # Определяем, кто ходит первым, и делаем выстрел мимо флота.
        if state_a["turn"] == "you":
            shooter_token, other_token, enemy_cells = token_a, token_b, CELLS_B
        else:
            shooter_token, other_token, enemy_cells = token_b, token_a, CELLS_A
        miss_cell = next(c for c in range(100) if c not in enemy_cells)
        status, shot = self.request("POST", "/api/shot", {"cell": miss_cell}, shooter_token)
        self.assertEqual(status, 200)
        self.assertEqual(shot["state"]["turn"], "opponent")
        status, error = self.request("POST", "/api/shot", {"cell": miss_cell}, shooter_token)
        self.assertEqual(status, 409)

        # Проверка реванша до конца партии.
        status, error = self.request("POST", "/api/rematch", {}, shooter_token)
        self.assertEqual(status, 409)

        # Выход во время боя = техническое поражение.
        status, after_leave = self.request("POST", "/api/leave", {}, shooter_token)
        self.assertEqual(status, 200)
        status, fetched = self.request("GET", "/api/state?since=-1", token=other_token)
        self.assertEqual(status, 200)
        final = fetched["state"]
        self.assertEqual(final["phase"], "finished")
        self.assertEqual(final["result"]["reason"], "forfeit")
        self.assertTrue(final["result"]["you_won"])

    def test_tables_matchmaking_and_share_code(self) -> None:
        status, a = self.request("POST", "/api/join", {"name": "Анна"})
        self.assertEqual(status, 200)
        code = a["table"]
        self.assertEqual(len(code), 4)
        self.assertEqual(a["state"]["table"], code)

        # Второй игрок без кода автоматически садится за стол Анны.
        status, b = self.request("POST", "/api/join", {"name": "Борис"})
        self.assertEqual(status, 200)
        self.assertEqual(b["table"], code)
        self.assertEqual(b["state"]["phase"], "placement")

        # Третий и четвёртый образуют второй стол, в том числе по ссылке.
        status, c = self.request("POST", "/api/join", {"name": "Вера"})
        self.assertEqual(status, 200)
        self.assertNotEqual(c["table"], code)
        status, d = self.request(
            "POST", "/api/join", {"name": "Глеб", "table": c["table"].lower()}
        )
        self.assertEqual(status, 200)
        self.assertEqual(d["table"], c["table"])
        self.assertEqual(d["state"]["phase"], "placement")

        status, listing = self.request("GET", "/api/tables")
        self.assertEqual(status, 200)
        by_code = {item["table"]: item for item in listing["tables"]}
        self.assertEqual(set(by_code), {code, c["table"]})
        self.assertTrue(by_code[code]["full"])
        self.assertEqual(len(by_code[code]["players"]), 2)

        # Неизвестный код стола даёт понятную 404-ошибку.
        status, error = self.request(
            "POST", "/api/join", {"name": "Пятый", "table": "ZZZZ"}
        )
        self.assertEqual(status, 404)
        self.assertIn("не найден", error["error"].lower())

        # Уход обоих игроков удаляет стол из списка.
        self.request("POST", "/api/leave", {}, c["token"])
        self.request("POST", "/api/leave", {}, d["token"])
        status, listing = self.request("GET", "/api/tables")
        self.assertNotIn(c["table"], {item["table"] for item in listing["tables"]})

    def test_create_room_list_join_by_code_full_cycle(self) -> None:
        status, created = self.request(
            "POST",
            "/api/create",
            {"name": "Анна", "roomName": "  Вечерний   бой "},
        )
        self.assertEqual(status, 200)
        code = created["code"]
        self.assertEqual(created["table"], code)
        self.assertEqual(len(code), 4)
        self.assertTrue(all(ch in server.TABLE_CODE_CHARS for ch in code))
        self.assertEqual(created["room_name"], "Вечерний бой")
        self.assertEqual(created["state"]["table"], code)
        self.assertEqual(created["state"]["room_name"], "Вечерний бой")
        self.assertEqual(created["state"]["phase"], "waiting")
        token_a = created["token"]

        # Новая комната видна в списке открытых комнат (GET и POST).
        status, listing = self.request("GET", "/api/rooms")
        self.assertEqual(status, 200)
        by_code = {room["code"]: room for room in listing["rooms"]}
        self.assertIn(code, by_code)
        room = by_code[code]
        self.assertEqual(room["name"], "Вечерний бой")
        self.assertEqual(room["room_name"], "Вечерний бой")
        self.assertEqual(room["phase"], "waiting")
        self.assertEqual(room["state"], "waiting")
        self.assertTrue(room["open"])
        self.assertFalse(room["full"])
        self.assertEqual(len(room["players"]), 1)
        self.assertEqual(room["players"][0]["name"], "Анна")
        self.assertTrue(room["players"][0]["host"])

        status, posted = self.request("POST", "/api/rooms", {})
        self.assertEqual(status, 200)
        self.assertIn(code, {r["code"] for r in posted["rooms"]})

        # Вход по коду (code — новый алиас table), регистр не важен.
        status, joined_b = self.request(
            "POST", "/api/join", {"name": "Борис", "code": code.lower()}
        )
        self.assertEqual(status, 200)
        self.assertEqual(joined_b["table"], code)
        self.assertEqual(joined_b["code"], code)
        self.assertEqual(joined_b["state"]["table"], code)
        self.assertEqual(joined_b["state"]["phase"], "placement")
        self.assertEqual(joined_b["state"]["opponent"]["name"], "Анна")
        token_b = joined_b["token"]

        # Третий по тому же коду получает 409.
        status, error = self.request(
            "POST", "/api/join", {"name": "Третий", "code": code}
        )
        self.assertEqual(status, 409)
        self.assertIn("занят", error["error"])

        # Заполненная комната не считается открытой, но видна с all=1.
        status, open_list = self.request("GET", "/api/rooms")
        self.assertNotIn(code, {r["code"] for r in open_list["rooms"]})
        status, all_list = self.request("GET", "/api/rooms?all=1")
        full_room = {r["code"]: r for r in all_list["rooms"]}[code]
        self.assertTrue(full_room["full"])
        self.assertFalse(full_room["open"])
        self.assertEqual(len(full_room["players"]), 2)

        status, tables = self.request("GET", "/api/tables")
        table = {t["table"]: t for t in tables["tables"]}[code]
        self.assertTrue(table["full"])
        self.assertEqual(table["name"], "Вечерний бой")

        # Расстановка, бой, выстрел и запрет реванша до конца партии.
        status, placed_a = self.request(
            "POST", "/api/place", {"fleet": FLEET_A}, token_a
        )
        self.assertEqual(status, 200)
        self.assertEqual(placed_a["state"]["phase"], "placement")
        status, placed_b = self.request(
            "POST", "/api/place", {"fleet": FLEET_B}, token_b
        )
        self.assertEqual(status, 200)
        self.assertEqual(placed_b["state"]["phase"], "battle")

        status, fetched = self.request(
            "GET", "/api/state?since=-1", token=token_a
        )
        self.assertEqual(status, 200)
        state_a = fetched["state"]
        self.assertEqual(state_a["table"], code)
        shooter = token_a if state_a["turn"] == "you" else token_b
        other = token_b if shooter == token_a else token_a
        enemy_cells = CELLS_B if shooter == token_a else CELLS_A
        miss_cell = next(c for c in range(100) if c not in enemy_cells)
        status, shot = self.request(
            "POST", "/api/shot", {"cell": miss_cell}, shooter
        )
        self.assertEqual(status, 200)
        self.assertEqual(shot["state"]["turn"], "opponent")
        status, error = self.request(
            "POST", "/api/shot", {"cell": miss_cell}, shooter
        )
        self.assertEqual(status, 409)
        status, error = self.request("POST", "/api/rematch", {}, token_a)
        self.assertEqual(status, 409)

        # После промаха ход перешёл к other; доводим партию до победы.
        shooter, other = other, shooter
        for _ in range(160):
            status, fetched = self.request(
                "GET", "/api/state?since=-1", token=shooter
            )
            self.assertEqual(status, 200)
            current = fetched["state"]
            if current["phase"] == "finished":
                break
            if current["turn"] != "you":
                shooter, other = other, shooter
                continue
            board = current["boards"]["enemy"]
            known = set(board["hits"]) | set(board["misses"])
            cell = next(c for c in range(100) if c not in known)
            status, result = self.request(
                "POST", "/api/shot", {"cell": cell}, shooter
            )
            self.assertEqual(status, 200)
            if result["state"]["phase"] == "finished":
                break
            if result["state"]["turn"] == "opponent":
                shooter, other = other, shooter

        status, fetched = self.request(
            "GET", "/api/state?since=-1", token=token_a
        )
        final_state = fetched["state"]
        self.assertEqual(final_state["phase"], "finished")
        self.assertEqual(final_state["result"]["reason"], "victory")

        # Реванш в той же комнате: оба соглашаются -> новая расстановка.
        round_before = final_state["round"]
        status, rematch_a = self.request(
            "POST", "/api/rematch", {}, token_a
        )
        self.assertEqual(status, 200)
        self.assertEqual(rematch_a["state"]["phase"], "finished")
        self.assertTrue(rematch_a["state"]["rematch"]["you"])
        status, rematch_b = self.request(
            "POST", "/api/rematch", {}, token_b
        )
        self.assertEqual(status, 200)
        self.assertEqual(rematch_b["state"]["phase"], "placement")
        self.assertEqual(rematch_b["state"]["table"], code)
        self.assertGreater(rematch_b["state"]["round"], round_before)

        # Выход обоих удаляет комнату из списков.
        status, _ = self.request("POST", "/api/leave", {}, token_a)
        self.assertEqual(status, 200)
        status, _ = self.request("POST", "/api/leave", {}, token_b)
        self.assertEqual(status, 200)
        status, open_list = self.request("GET", "/api/rooms?all=1")
        self.assertNotIn(code, {r["code"] for r in open_list["rooms"]})
        status, tables = self.request("GET", "/api/tables")
        self.assertNotIn(code, {t["table"] for t in tables["tables"]})

    def test_create_room_validation_collision_limit_and_cleanup(self) -> None:
        app = self.httpd.app

        # Валидация имени и названия комнаты.
        status, _ = self.request("POST", "/api/create", {"name": "  "})
        self.assertEqual(status, 400)
        status, _ = self.request(
            "POST", "/api/create", {"name": "Анна", "roomName": "х" * 33}
        )
        self.assertEqual(status, 400)
        status, _ = self.request(
            "POST", "/api/create", {"name": "Анна", "roomName": 123}
        )
        self.assertEqual(status, 400)

        # Неизвестный/некорректный код и расхождение code/table.
        for bad_code in ("ZZZZ", "AB1"):
            status, error = self.request(
                "POST", "/api/join", {"name": "Борис", "code": bad_code}
            )
            self.assertEqual(status, 404)
            self.assertIn("не найден", error["error"].lower())

        # Коллизия сгенерированного кода обрабатывается повтором.
        with mock.patch.object(
            server.secrets,
            "choice",
            side_effect=list("AAAA") + list("ABCD"),
        ):
            first = app.create("Анна")
            second = app.create("Борис")
        self.assertEqual(first["code"], "AAAA")
        self.assertEqual(second["code"], "ABCD")
        self.assertNotEqual(first["code"], second["code"])

        # Несовпадающие code и table отклоняются.
        with self.assertRaisesRegex(GameError, "не совпадают"):
            app.join("Вера", table="AAAA", code="ABCD")

        # Лимит комнат.
        app2 = SeaApp()
        with mock.patch.object(server, "MAX_ROOMS", 2):
            app2.create("Анна")
            app2.create("Борис")
            with self.assertRaises(GameError) as ctx:
                app2.create("Вера")
            self.assertEqual(ctx.exception.status, 503)

        # Комната с давно не в сети единственным игроком вычищается.
        stale_app = SeaApp()
        stale = stale_app.create("Анна")
        stale_code = stale["code"]
        stale_app.tables[stale_code].seats[0].online_until = (  # type: ignore[union-attr]
            time.monotonic() - 1.0
        )
        self.assertNotIn(
            stale_code,
            {room["code"] for room in stale_app.list_rooms(include_full=True)},
        )
        self.assertNotIn(stale_code, stale_app.tables)

    def test_legacy_auto_match_still_fills_open_created_room(self) -> None:
        status, created = self.request(
            "POST", "/api/create", {"name": "Анна", "roomName": "Открытая"}
        )
        self.assertEqual(status, 200)
        status, joined = self.request(
            "POST", "/api/join", {"name": "Борис"}
        )
        self.assertEqual(status, 200)
        self.assertEqual(joined["table"], created["code"])
        self.assertEqual(joined["state"]["phase"], "placement")

    def test_http_long_poll_is_woken_by_other_player(self) -> None:
        status, joined_a = self.request("POST", "/api/join", {"name": "Анна"})
        token_a = joined_a["token"]
        status, joined_b = self.request("POST", "/api/join", {"name": "Борис"})
        token_b = joined_b["token"]
        self.assertEqual(status, 200)

        status, placed = self.request("POST", "/api/place", {"fleet": FLEET_A}, token_a)
        version = placed["state"]["version"]
        result: dict = {}

        def poll() -> None:
            result["response"] = self.request(
                "GET", f"/api/state?since={version}", token=token_a
            )

        thread = threading.Thread(target=poll)
        thread.start()
        time.sleep(0.2)
        self.assertNotIn("response", result)
        started = time.monotonic()
        self.request("POST", "/api/place", {"fleet": FLEET_B}, token_b)
        thread.join(3)
        self.assertFalse(thread.is_alive())
        self.assertLess(time.monotonic() - started, 2.0)
        status, payload = result["response"]
        self.assertEqual(status, 200)
        self.assertEqual(payload["state"]["phase"], "battle")
        self.assertGreater(payload["state"]["version"], version)

    def test_info_endpoint(self) -> None:
        status, payload = self.request("GET", "/api/info")
        self.assertEqual(status, 200)
        self.assertIn("urls", payload)
        self.assertTrue(payload["urls"])
        self.assertTrue(all(url.startswith("http://") for url in payload["urls"]))

    def test_unknown_routes(self) -> None:
        status, payload = self.request("GET", "/api/unknown")
        self.assertEqual(status, 404)
        self.assertIn("error", payload)
        status, payload = self.request("POST", "/api/unknown", {})
        self.assertEqual(status, 404)
        status, payload = self.request("POST", "/api/join", None)
        self.assertEqual(status, 400)


if __name__ == "__main__":
    unittest.main(verbosity=2)
