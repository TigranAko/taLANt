"""Сетевые тесты: комнаты, отсчёт, снимки, лимиты и переподключение."""

from __future__ import annotations

import asyncio
import time
import unittest
from typing import Any, Callable

from server import Hub
from ws_client import WSClient


class Client:
    """Обёртка над WSClient с фоновым чтением всех сообщений."""

    def __init__(self, ws: WSClient):
        self.ws = ws
        self.messages: list[dict[str, Any]] = []
        self._event = asyncio.Event()
        self._task = asyncio.create_task(self._read())

    async def _read(self) -> None:
        try:
            while True:
                self.messages.append(await self.ws.recv_json(timeout=30))
                self._event.set()
        except Exception:  # noqa: BLE001 - закрытие сокета ожидаемо
            self.messages.append({"type": "__closed__"})
            self._event.set()

    async def send(self, payload: dict[str, Any]) -> None:
        await self.ws.send_json(payload)

    async def wait_for(
        self,
        kind: str,
        timeout: float = 4.0,
        predicate: Callable[[dict[str, Any]], bool] | None = None,
    ) -> dict[str, Any]:
        deadline = time.monotonic() + timeout
        index = 0
        while True:
            while index < len(self.messages):
                message = self.messages[index]
                index += 1
                if message.get("type") == kind and (
                    predicate is None or predicate(message)
                ):
                    return message
                if message.get("type") == "__closed__":
                    raise AssertionError(f"Соединение закрылось до {kind!r}")
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise AssertionError(f"Не дождались сообщения {kind!r}")
            self._event.clear()
            try:
                await asyncio.wait_for(self._event.wait(), remaining)
            except asyncio.TimeoutError:
                raise AssertionError(f"Не дождались сообщения {kind!r}") from None

    async def close(self) -> None:
        self._task.cancel()
        try:
            await self._task
        except (asyncio.CancelledError, Exception):  # noqa: BLE001
            pass
        await self.ws.close()


class NetworkTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.hub = Hub(countdown_seconds=0.2, disconnect_grace=0.4)
        self.hub.start()
        self.server = await asyncio.start_server(
            self.hub.handle_connection, "127.0.0.1", 0
        )
        self.port = self.server.sockets[0].getsockname()[1]
        self.clients: list[Client] = []

    async def asyncTearDown(self) -> None:
        for client in self.clients:
            await client.close()
        self.server.close()
        await self.server.wait_closed()
        await self.hub.stop()

    async def connect(self) -> Client:
        client = Client(await WSClient.connect("127.0.0.1", self.port))
        self.clients.append(client)
        return client

    async def create_room(
        self,
        name: str = "Хозяин",
        room_name: str | None = None,
        token: str = "a" * 16,
        settings: dict[str, Any] | None = None,
    ) -> tuple[Client, dict]:
        client = await self.connect()
        payload: dict[str, Any] = {
            "type": "create",
            "name": name,
            "token": token,
        }
        if room_name is not None:
            payload["roomName"] = room_name
        if settings is not None:
            payload["settings"] = settings
        await client.send(payload)
        joined = await client.wait_for("joined")
        await client.wait_for("lobby")
        return client, joined

    async def join_room(
        self, code: str, name: str, token: str
    ) -> tuple[Client, dict]:
        client = await self.connect()
        await client.send(
            {"type": "join", "room": code, "name": name, "token": token}
        )
        joined = await client.wait_for("joined")
        await client.wait_for("lobby")
        return client, joined

    async def start_round(
        self, *clients: Client, round_number: int | None = None
    ) -> None:
        for client in clients:
            await client.send({"type": "ready", "ready": True})
        predicate = (
            (lambda message: message.get("round") == round_number)
            if round_number is not None
            else None
        )
        for client in clients:
            await client.wait_for(
                "round_start", timeout=5, predicate=predicate
            )
            await client.wait_for("snapshot", timeout=2)

    async def test_two_players_start_and_receive_snapshots(self) -> None:
        host, joined = await self.create_room("Ара")
        code = joined["room"]
        guest, guest_joined = await self.join_room(code, "Тигран", "b" * 16)

        self.assertNotEqual(joined["playerId"], guest_joined["playerId"])
        await self.start_round(host, guest)

        snapshot = await host.wait_for("snapshot", timeout=2)
        self.assertEqual(snapshot["type"], "snapshot")
        self.assertEqual(len(snapshot["snakes"]), 2)
        self.assertTrue(all(snake["alive"] for snake in snapshot["snakes"]))
        self.assertIn("zone", snapshot)
        self.assertIn("foods", snapshot)

        ids = {snake["id"] for snake in snapshot["snakes"]}
        self.assertIn(joined["playerId"], ids)
        self.assertIn(guest_joined["playerId"], ids)

        await host.send({"type": "turn", "dir": "up", "seq": 1})
        turned = await host.wait_for(
            "snapshot",
            timeout=2,
            predicate=lambda message: any(
                snake["id"] == joined["playerId"] and snake["dir"] == "up"
                for snake in message["snakes"]
            ),
        )
        self.assertTrue(turned["snakes"])

    async def test_snapshot_rate_is_near_server_tick(self) -> None:
        host, joined = await self.create_room()
        guest, _ = await self.join_room(joined["room"], "Гость", "b" * 16)
        await self.start_round(host, guest)

        start = len(host.messages)
        await asyncio.sleep(1.0)
        snapshots = [
            message
            for message in host.messages[start:]
            if message.get("type") == "snapshot"
        ]
        # 30 Гц, допускаем заметный запас на медленную машину.
        self.assertGreaterEqual(len(snapshots), 15)
        self.assertLessEqual(len(snapshots), 45)

    async def test_room_capacity_is_four(self) -> None:
        host, joined = await self.create_room("Один")
        code = joined["room"]
        clients = [host]
        for index in range(3):
            client, _ = await self.join_room(
                code, f"Игрок {index + 2}", f"{index + 2}" * 16
            )
            clients.append(client)

        extra = await self.connect()
        await extra.send(
            {"type": "join", "room": code, "name": "Лишний", "token": "f" * 16}
        )
        error = await extra.wait_for("error")
        self.assertIn("4", error["message"])

    async def test_join_unknown_room(self) -> None:
        client = await self.connect()
        await client.send(
            {"type": "join", "room": "ZZZZ", "name": "Кто-то", "token": "c" * 16}
        )
        error = await client.wait_for("error")
        self.assertIn("не найдена", error["message"])

    async def test_room_list_shows_new_room(self) -> None:
        observer = await self.connect()
        initial = await observer.wait_for("rooms")
        self.assertEqual(initial["rooms"], [])

        _, joined = await self.create_room("Ара", "Финал")
        self.assertEqual(joined["name"], "Финал")
        listing = await observer.wait_for(
            "rooms",
            predicate=lambda message: any(
                room["code"] == joined["room"] for room in message["rooms"]
            ),
        )
        room = next(item for item in listing["rooms"] if item["code"] == joined["room"])
        self.assertEqual(room["name"], "Финал")
        self.assertEqual(room["state"], "lobby")
        self.assertEqual(room["players"], 1)
        self.assertEqual(room["maxPlayers"], 4)
        self.assertTrue(room["joinable"])

    async def test_duplicate_room_names_get_suffix(self) -> None:
        observer = await self.connect()
        await self.create_room("Ара", "Финал")
        await self.create_room("Тигран", "Финал", token="b" * 16)
        listing = await observer.wait_for(
            "rooms", predicate=lambda message: len(message["rooms"]) == 2
        )
        self.assertEqual(
            {room["name"] for room in listing["rooms"]},
            {"Финал", "Финал 2"},
        )

    async def test_room_list_updates_on_join_and_leave(self) -> None:
        observer = await self.connect()
        host, joined = await self.create_room("Ара", "Финал")
        code = joined["room"]
        guest, _ = await self.join_room(code, "Гость", "b" * 16)

        await observer.wait_for(
            "rooms",
            predicate=lambda message: any(
                room["code"] == code and room["players"] == 2
                for room in message["rooms"]
            ),
        )

        await guest.send({"type": "leave"})
        await guest.wait_for("left")
        await observer.wait_for(
            "rooms",
            predicate=lambda message: any(
                room["code"] == code and room["players"] == 1
                for room in message["rooms"]
            ),
        )

        await host.send({"type": "leave"})
        await host.wait_for("left")
        await observer.wait_for(
            "rooms", predicate=lambda message: not message["rooms"]
        )

    async def test_room_in_round_is_listed_but_not_joinable(self) -> None:
        observer = await self.connect()
        host, joined = await self.create_room("Ара", "Финал")
        guest, _ = await self.join_room(joined["room"], "Гость", "b" * 16)
        await self.start_round(host, guest)

        listing = await observer.wait_for(
            "rooms",
            predicate=lambda message: any(
                room["code"] == joined["room"] and room["state"] == "playing"
                for room in message["rooms"]
            ),
        )
        room = next(
            item for item in listing["rooms"] if item["code"] == joined["room"]
        )
        self.assertFalse(room["joinable"])

        await observer.send(
            {
                "type": "join",
                "room": joined["room"],
                "name": "Опоздавший",
                "token": "c" * 16,
            }
        )
        error = await observer.wait_for("error")
        self.assertIn("Раунд уже идёт", error["message"])

    async def test_full_room_is_listed_as_not_joinable(self) -> None:
        observer = await self.connect()
        host, joined = await self.create_room("Игрок 1", "Финал")
        for index in range(3):
            await self.join_room(
                joined["room"], f"Игрок {index + 2}", f"{index + 2}" * 16
            )

        listing = await observer.wait_for(
            "rooms",
            predicate=lambda message: any(
                room["code"] == joined["room"] and room["players"] == 4
                for room in message["rooms"]
            ),
        )
        room = next(
            item for item in listing["rooms"] if item["code"] == joined["room"]
        )
        self.assertFalse(room["joinable"])

    async def test_reconnect_keeps_player_identity_in_lobby(self) -> None:
        host, joined = await self.create_room("Ара")
        guest, guest_joined = await self.join_room(joined["room"], "Гость", "b" * 16)

        await guest.close()
        disconnected = await host.wait_for(
            "lobby",
            timeout=2,
            predicate=lambda message: any(
                player["id"] == guest_joined["playerId"]
                and not player["connected"]
                for player in message["players"]
            ),
        )
        self.assertTrue(disconnected)

        _, again_joined = await self.join_room(
            joined["room"], "Гость", "b" * 16
        )
        self.assertEqual(again_joined["playerId"], guest_joined["playerId"])

        lobby = await host.wait_for(
            "lobby",
            timeout=2,
            predicate=lambda message: any(
                player["id"] == guest_joined["playerId"] and player["connected"]
                for player in message["players"]
            ),
        )
        self.assertEqual(len(lobby["players"]), 2)
        self.assertTrue(
            any(
                player["id"] == guest_joined["playerId"]
                and player["name"] == "Гость"
                for player in lobby["players"]
            )
        )

    async def test_reconnect_during_round_restores_snapshot(self) -> None:
        host, joined = await self.create_room("Ара")
        guest, guest_joined = await self.join_room(joined["room"], "Гость", "b" * 16)
        await self.start_round(host, guest)

        await guest.close()
        again, again_joined = await self.join_room(
            joined["room"], "Гость", "b" * 16
        )
        self.assertEqual(again_joined["playerId"], guest_joined["playerId"])
        self.assertEqual(again_joined["state"], "playing")

        round_start = await again.wait_for("round_start", timeout=2)
        self.assertGreaterEqual(round_start["round"], 1)
        snapshot = await again.wait_for("snapshot", timeout=2)
        self.assertIn(
            guest_joined["playerId"], {snake["id"] for snake in snapshot["snakes"]}
        )

    async def test_disconnect_timeout_removes_player(self) -> None:
        host, joined = await self.create_room("Ара")
        guest, guest_joined = await self.join_room(joined["room"], "Гость", "b" * 16)

        await guest.close()
        lobby = await host.wait_for(
            "lobby",
            timeout=3,
            predicate=lambda message: all(
                player["id"] != guest_joined["playerId"]
                for player in message["players"]
            ),
        )
        self.assertEqual(len(lobby["players"]), 1)

    async def test_leave_closes_room_when_empty(self) -> None:
        host, joined = await self.create_room()
        code = joined["room"]
        await host.send({"type": "leave"})
        await host.wait_for("left")
        await asyncio.sleep(0.1)
        self.assertNotIn(code, self.hub.rooms)

    async def test_second_round_finishes_after_first(self) -> None:
        host, joined = await self.create_room("Ара")
        guest, _ = await self.join_room(joined["room"], "Гость", "b" * 16)
        await self.start_round(host, guest)

        await guest.send({"type": "leave"})
        first = await host.wait_for("round_over", timeout=3)
        self.assertEqual(first["round"], 1)

        guest2, _ = await self.join_room(joined["room"], "Гость", "c" * 16)
        await self.start_round(host, guest2, round_number=2)
        await guest2.send({"type": "leave"})
        second = await host.wait_for(
            "round_over",
            timeout=3,
            predicate=lambda message: message.get("round") == 2,
        )
        self.assertEqual(second["winner"]["id"], joined["playerId"])

    async def test_match_ends_when_player_reaches_target_wins(self) -> None:
        import server

        original = server.TARGET_WINS
        server.TARGET_WINS = 1
        try:
            host, joined = await self.create_room("Ара")
            guest, _ = await self.join_room(joined["room"], "Гость", "b" * 16)
            await self.start_round(host, guest)

            await guest.send({"type": "leave"})
            result = await host.wait_for("round_over", timeout=3)
            self.assertTrue(result["matchOver"])
            self.assertEqual(result["matchWinner"]["id"], joined["playerId"])
            self.assertEqual(result["winner"]["id"], joined["playerId"])

            lobby = await host.wait_for(
                "lobby",
                timeout=2,
                predicate=lambda message: message["matchOver"],
            )
            self.assertEqual(lobby["state"], "results")
        finally:
            server.TARGET_WINS = original

    async def test_add_bot_combines_types_and_plays_round(self) -> None:
        host, joined = await self.create_room("Ара", "С ботами")
        await host.send(
            {
                "type": "add_bot",
                "types": ["collect", "roam"],
                "difficulty": "hard",
            }
        )
        lobby = await host.wait_for(
            "lobby",
            timeout=2,
            predicate=lambda message: any(
                player.get("isBot") for player in message["players"]
            ),
        )
        bot = next(
            player for player in lobby["players"] if player.get("isBot")
        )
        self.assertTrue(bot["ready"])
        self.assertTrue(bot["connected"])
        self.assertEqual(bot["botTypes"], ["roam", "collect"])
        self.assertEqual(bot["botDifficulty"], "hard")
        self.assertIn("Гуляка", bot["name"])
        self.assertEqual(len(self.hub.rooms[joined["room"]].players), 2)

        await self.start_round(host)
        snapshot = await host.wait_for(
            "snapshot",
            timeout=2,
            predicate=lambda message: any(
                snake.get("isBot") for snake in message["snakes"]
            ),
        )
        self.assertEqual(len(snapshot["snakes"]), 2)
        bot_snake = next(
            snake for snake in snapshot["snakes"] if snake.get("isBot")
        )
        self.assertEqual(bot_snake["id"], bot["id"])

        await host.send({"type": "remove_bot", "botId": bot["id"]})
        error = await host.wait_for(
            "error",
            timeout=2,
            predicate=lambda message: "во время раунда" in message["message"],
        )
        self.assertIn("во время раунда", error["message"])

        await host.send(
            {"type": "add_bot", "types": ["roam"], "difficulty": "easy"}
        )
        error = await host.wait_for(
            "error",
            timeout=2,
            predicate=lambda message: "только в лобби" in message["message"],
        )
        self.assertIn("только в лобби", error["message"])

        # Последний человек ушёл — комната с одними ботами закрывается.
        await host.send({"type": "leave"})
        await host.wait_for("left")
        await asyncio.sleep(0.05)
        self.assertNotIn(joined["room"], self.hub.rooms)

    async def test_bot_validation_capacity_and_removal(self) -> None:
        host, joined = await self.create_room("Ара")

        await host.send({"type": "add_bot", "types": [], "difficulty": "easy"})
        await host.wait_for(
            "error",
            timeout=2,
            predicate=lambda message: "хотя бы один" in message["message"],
        )

        await host.send(
            {"type": "add_bot", "types": ["roam"], "difficulty": "nightmare"}
        )
        await host.wait_for(
            "error",
            timeout=2,
            predicate=lambda message: "сложность" in message["message"],
        )

        await host.send(
            {"type": "add_bot", "types": ["dance"], "difficulty": "easy"}
        )
        await host.wait_for(
            "error",
            timeout=2,
            predicate=lambda message: "хотя бы один" in message["message"],
        )

        configs = [
            (["collect"], "easy"),
            (["attack"], "medium"),
            (["roam", "collect", "attack"], "hard"),
        ]
        for index, (types, difficulty) in enumerate(configs, start=1):
            await host.send(
                {"type": "add_bot", "types": types, "difficulty": difficulty}
            )
            await host.wait_for(
                "lobby",
                timeout=2,
                predicate=lambda message, count=index: sum(
                    1 for player in message["players"] if player.get("isBot")
                )
                == count,
            )

        lobby = await host.wait_for(
            "lobby",
            timeout=2,
            predicate=lambda message: len(message["players"]) == 4,
        )
        bots = [player for player in lobby["players"] if player.get("isBot")]
        self.assertEqual(len(bots), 3)
        self.assertEqual(
            next(
                bot for bot in bots if bot["botTypes"] == ["roam", "collect", "attack"]
            )["botDifficulty"],
            "hard",
        )
        names = [player["name"] for player in lobby["players"]]
        self.assertEqual(len(names), len(set(names)))

        await host.send(
            {"type": "add_bot", "types": ["roam"], "difficulty": "easy"}
        )
        error = await host.wait_for(
            "error",
            timeout=2,
            predicate=lambda message: "4 игрока" in message["message"],
        )
        self.assertIn("4 игрока", error["message"])

        await host.send(
            {"type": "remove_bot", "botId": joined["playerId"]}
        )
        await host.wait_for(
            "error",
            timeout=2,
            predicate=lambda message: "Бот не найден" in message["message"],
        )

        removed_id = bots[0]["id"]
        await host.send({"type": "remove_bot", "botId": removed_id})
        after = await host.wait_for(
            "lobby",
            timeout=2,
            predicate=lambda message: len(message["players"]) == 3
            and all(
                player["id"] != removed_id for player in message["players"]
            ),
        )
        self.assertEqual(len(after["players"]), 3)

    async def test_bot_can_be_added_between_rounds(self) -> None:
        host, joined = await self.create_room("Ара")
        guest, _ = await self.join_room(joined["room"], "Гость", "b" * 16)
        await self.start_round(host, guest)

        await guest.send({"type": "leave"})
        first = await host.wait_for("round_over", timeout=3)
        self.assertEqual(first["round"], 1)

        await host.send(
            {
                "type": "add_bot",
                "types": ["collect", "attack"],
                "difficulty": "medium",
            }
        )
        lobby = await host.wait_for(
            "lobby",
            timeout=2,
            predicate=lambda message: message["state"] == "results"
            and any(player.get("isBot") for player in message["players"]),
        )
        bot = next(
            player for player in lobby["players"] if player.get("isBot")
        )
        self.assertTrue(bot["ready"])

        await self.start_round(host, round_number=2)
        snapshot = await host.wait_for(
            "snapshot",
            timeout=2,
            predicate=lambda message: any(
                snake.get("isBot") for snake in message["snakes"]
            ),
        )
        self.assertEqual(len(snapshot["snakes"]), 2)

        await host.send({"type": "leave"})
        await host.wait_for("left")
        await asyncio.sleep(0.05)
        self.assertNotIn(joined["room"], self.hub.rooms)

    async def test_http_status_endpoint(self) -> None:
        reader, writer = await asyncio.open_connection("127.0.0.1", self.port)
        writer.write(b"GET /api/status HTTP/1.1\r\nHost: test\r\n\r\n")
        await writer.drain()
        data = await asyncio.wait_for(reader.read(4096), 2)
        writer.close()
        await writer.wait_closed()
        self.assertIn(b"200 OK", data)
        self.assertIn(b'"ok":true', data)


    async def test_room_settings_are_applied_to_round(self) -> None:
        client = await self.connect()
        await client.send(
            {
                "type": "create",
                "name": "Настройщик",
                "roomName": "Большая",
                "token": "s" * 16,
                "settings": {
                    "field": "large",
                    "shrink": "fast",
                    "speed": "slow",
                    "startLength": 6,
                    "targetWins": 2,
                },
            }
        )
        await client.wait_for("joined")
        lobby = await client.wait_for("lobby")
        self.assertEqual(lobby["settings"]["field"], "large")
        self.assertEqual(lobby["settings"]["startLength"], 6)
        self.assertEqual(lobby["targetWins"], 2)
        # Старый клиент без поля mode получает режим по умолчанию.
        self.assertEqual(lobby["settings"]["mode"], "survival")
        self.assertEqual(lobby["mode"], "survival")

    async def test_room_default_mode_and_invalid_mode_fallback(self) -> None:
        host, joined = await self.create_room("Ара")
        lobby = await host.wait_for(
            "lobby",
            predicate=lambda message: message.get("settings", {}).get("mode")
            == "survival",
        )
        self.assertEqual(lobby["settings"]["mode"], "survival")

        observer = await self.connect()
        await observer.wait_for("rooms")
        listing = await observer.wait_for(
            "rooms",
            predicate=lambda message: any(
                room["code"] == joined["room"] for room in message["rooms"]
            ),
        )
        room = next(
            item for item in listing["rooms"] if item["code"] == joined["room"]
        )
        self.assertEqual(room["mode"], "survival")

        other, other_joined = await self.create_room(
            "Гость", token="m" * 16, settings={"mode": "battle-royale"}
        )
        other_lobby = await other.wait_for(
            "lobby", predicate=lambda message: message["room"] == other_joined["room"]
        )
        self.assertEqual(other_lobby["settings"]["mode"], "survival")

    async def test_classic_mode_room_and_static_zone_snapshot(self) -> None:
        host, joined = await self.create_room(
            "Классик", settings={"mode": "classic", "speed": "normal"}
        )
        lobby = await host.wait_for(
            "lobby",
            predicate=lambda message: message.get("settings", {}).get("mode")
            == "classic",
        )
        self.assertEqual(lobby["settings"]["mode"], "classic")
        self.assertEqual(lobby["mode"], "classic")

        guest, _ = await self.join_room(joined["room"], "Гость", "b" * 16)
        await self.start_round(host, guest)
        round_start = await host.wait_for(
            "round_start",
            predicate=lambda message: message.get("settings", {}).get("mode")
            == "classic",
        )
        self.assertEqual(round_start["mode"], "classic")
        snapshot = await host.wait_for(
            "snapshot",
            predicate=lambda message: message.get("mode") == "classic",
        )
        self.assertEqual(snapshot["settings"]["mode"], "classic")
        self.assertIsNone(snapshot["zone"]["nextShrinkIn"])
        self.assertFalse(snapshot["zone"]["warning"])

    async def test_update_settings_mode_sync_and_lock_during_round(self) -> None:
        host, joined = await self.create_room(
            "Настройщик",
            settings={
                "field": "small",
                "shrink": "calm",
                "speed": "slow",
                "startLength": 6,
                "targetWins": 5,
                "mode": "survival",
            },
        )
        observer = await self.connect()
        await observer.wait_for("rooms")

        await host.send(
            {"type": "update_settings", "settings": {"mode": "blitz"}}
        )
        lobby = await host.wait_for(
            "lobby",
            predicate=lambda message: message.get("settings", {}).get("mode")
            == "blitz",
        )
        self.assertEqual(lobby["mode"], "blitz")
        self.assertEqual(lobby["settings"]["field"], "small")
        self.assertEqual(lobby["settings"]["shrink"], "calm")
        self.assertEqual(lobby["settings"]["speed"], "slow")
        self.assertEqual(lobby["settings"]["startLength"], 6)
        self.assertEqual(lobby["targetWins"], 5)

        listing = await observer.wait_for(
            "rooms",
            predicate=lambda message: any(
                room["code"] == joined["room"] and room.get("mode") == "blitz"
                for room in message["rooms"]
            ),
        )
        room = next(
            item for item in listing["rooms"] if item["code"] == joined["room"]
        )
        self.assertEqual(room["mode"], "blitz")

        guest, _ = await self.join_room(joined["room"], "Гость", "b" * 16)
        await self.start_round(host, guest)
        round_start = await host.wait_for(
            "round_start",
            predicate=lambda message: message.get("mode") == "blitz",
        )
        self.assertEqual(round_start["settings"]["mode"], "blitz")
        snapshot = await host.wait_for(
            "snapshot", predicate=lambda message: message.get("mode") == "blitz"
        )
        self.assertEqual(snapshot["mode"], "blitz")

        await host.send(
            {"type": "update_settings", "settings": {"mode": "classic"}}
        )
        error = await host.wait_for(
            "error",
            predicate=lambda message: "только в лобби" in message["message"],
        )
        self.assertIn("только в лобби", error["message"])


if __name__ == "__main__":
    unittest.main()
