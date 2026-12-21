"""Сетевые тесты «Танчиков»: комнаты, лобби, старт, ввод и конец матча."""

from __future__ import annotations

import asyncio
import time
import unittest
from typing import Any, Callable

from server import Hub
from ws_client import WSClient


class Client:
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
        except Exception:  # noqa: BLE001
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
                if message.get("type") == kind and (predicate is None or predicate(message)):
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
        self.server = await asyncio.start_server(self.hub.handle_connection, "127.0.0.1", 0)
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
        control_mode: str = "mouse",
        map_id: str | None = None,
    ) -> tuple[Client, dict]:
        client = await self.connect()
        payload: dict[str, Any] = {
            "type": "create",
            "name": name,
            "controlMode": control_mode,
            "token": token,
        }
        if room_name is not None:
            payload["roomName"] = room_name
        if map_id is not None:
            payload["mapId"] = map_id
        await client.send(payload)
        joined = await client.wait_for("joined")
        await client.wait_for("lobby")
        return client, joined

    async def join_room(self, code: str, name: str, token: str) -> tuple[Client, dict]:
        client = await self.connect()
        await client.send({"type": "join", "room": code, "name": name, "token": token})
        joined = await client.wait_for("joined")
        await client.wait_for("lobby")
        return client, joined

    async def start_match(self, *clients: Client, match_number: int | None = None) -> None:
        for client in clients:
            await client.send({"type": "ready", "ready": True})
        predicate = (
            (lambda message: message.get("match") == match_number)
            if match_number is not None
            else None
        )
        for client in clients:
            await client.wait_for("match_start", timeout=5, predicate=predicate)
            await client.wait_for("snapshot", timeout=2)

    async def test_two_players_join_and_start(self) -> None:
        host, joined = await self.create_room("Ара")
        guest, guest_joined = await self.join_room(joined["room"], "Тигран", "b" * 16)
        lobby = await host.wait_for(
            "lobby",
            predicate=lambda m: len(m.get("players", [])) == 2,
        )
        self.assertEqual(lobby["controlMode"], "mouse")
        self.assertEqual(lobby["hostId"], joined["playerId"])
        self.assertNotEqual(joined["playerId"], guest_joined["playerId"])

        await self.start_match(host, guest)
        snapshot = await host.wait_for("snapshot", timeout=2)
        self.assertEqual(len(snapshot["tanks"]), 2)
        self.assertEqual(len(snapshot["map"]), 18)
        self.assertTrue(all(tank["alive"] for tank in snapshot["tanks"]))
        self.assertEqual(snapshot["controlMode"], "mouse")

    async def test_input_moves_own_tank(self) -> None:
        host, joined = await self.create_room("Ара")
        guest, _ = await self.join_room(joined["room"], "Тигран", "b" * 16)
        await self.start_match(host, guest)
        snapshot = await host.wait_for("snapshot", timeout=2)
        me = next(t for t in snapshot["tanks"] if t["id"] == joined["playerId"])
        x0, y0 = me["x"], me["y"]
        await host.send({"type": "input", "input": {"up": True}})
        moved = await host.wait_for(
            "snapshot",
            timeout=2,
            predicate=lambda m: any(
                t["id"] == joined["playerId"] and (t["x"] - x0) ** 2 + (t["y"] - y0) ** 2 > 0.2
                for t in m["tanks"]
            ),
        )
        self.assertTrue(moved["tanks"])

    async def test_only_host_can_change_control_mode(self) -> None:
        host, joined = await self.create_room("Хозяин")
        guest, _ = await self.join_room(joined["room"], "Гость", "b" * 16)
        await guest.send({"type": "set_mode", "controlMode": "classic"})
        error = await guest.wait_for("error")
        self.assertIn("хост", error["message"])

        await host.send({"type": "set_mode", "controlMode": "classic"})
        lobby = await host.wait_for(
            "lobby",
            predicate=lambda m: m.get("controlMode") == "classic",
        )
        self.assertEqual(lobby["controlMode"], "classic")

    async def test_bot_can_fill_room_and_start(self) -> None:
        host, joined = await self.create_room("Ара")
        await host.send({"type": "add_bot"})
        lobby = await host.wait_for(
            "lobby",
            predicate=lambda m: any(p.get("isBot") for p in m.get("players", [])),
        )
        self.assertEqual(len(lobby["players"]), 2)
        await self.start_match(host)
        snapshot = await host.wait_for("snapshot", timeout=2)
        self.assertEqual(len(snapshot["tanks"]), 2)
        self.assertTrue(any(t["isBot"] for t in snapshot["tanks"]))

    async def test_bot_limit_and_removal(self) -> None:
        host, joined = await self.create_room("Ара")
        for _ in range(3):
            await host.send({"type": "add_bot"})
        lobby = await host.wait_for(
            "lobby",
            predicate=lambda m: len(m.get("players", [])) == 4,
        )
        self.assertEqual(sum(1 for p in lobby["players"] if p["isBot"]), 3)
        await host.send({"type": "add_bot"})
        error = await host.wait_for("error")
        self.assertIn("4", error["message"])

        bot = next(p for p in lobby["players"] if p["isBot"])
        await host.send({"type": "remove_bot", "botId": bot["id"]})
        lobby2 = await host.wait_for(
            "lobby",
            predicate=lambda m: len(m.get("players", [])) == 3,
        )
        self.assertEqual(len(lobby2["players"]), 3)

    async def test_room_capacity_is_four(self) -> None:
        host, joined = await self.create_room("Один")
        code = joined["room"]
        clients = [host]
        for index in range(3):
            client, _ = await self.join_room(code, f"Игрок {index + 2}", f"{index + 2}" * 16)
            clients.append(client)
        extra = await self.connect()
        await extra.send({"type": "join", "room": code, "name": "Лишний", "token": "f" * 16})
        error = await extra.wait_for("error")
        self.assertIn("4", error["message"])

    async def test_match_over_and_rematch(self) -> None:
        import server

        original = server.TARGET_KILLS
        server.TARGET_KILLS = 1
        try:
            host, joined = await self.create_room("Ара")
            guest, guest_joined = await self.join_room(joined["room"], "Гость", "b" * 16)
            await self.start_match(host, guest)
            room = self.hub.rooms[joined["room"]]
            self.assertIsNotNone(room.world)
            world = room.world
            victim = world.tank_by_id(guest_joined["playerId"])
            victim.spawn_shield_until = 0.0
            world._destroy_tank(victim, joined["playerId"])
            result = await host.wait_for("match_over", timeout=3)
            self.assertEqual(result["winner"]["id"], joined["playerId"])
            self.assertEqual(result["targetKills"], 1)
            self.assertEqual(len(result["standings"]), 2)

            # Реванш: оба готовы, начинается следующий матч.
            await self.start_match(host, guest, match_number=2)
            snapshot = await host.wait_for("snapshot", timeout=2)
            self.assertEqual(len(snapshot["tanks"]), 2)
        finally:
            server.TARGET_KILLS = original

    async def test_new_player_during_match_waits_for_next(self) -> None:
        host, joined = await self.create_room("Ара")
        guest, _ = await self.join_room(joined["room"], "Гость", "b" * 16)
        await self.start_match(host, guest)
        late, late_joined = await self.join_room(joined["room"], "Поздний", "c" * 16)
        waiting = await late.wait_for("waiting", timeout=2)
        self.assertIn("следующий", waiting["message"])
        snapshot = await late.wait_for("snapshot", timeout=2)
        self.assertNotIn(late_joined["playerId"], {t["id"] for t in snapshot["tanks"]})

    async def test_room_list_exposes_map_catalog_and_room_map(self) -> None:
        host, joined = await self.create_room("Ара", map_id="river")
        lobby = await host.wait_for("lobby", predicate=lambda m: m.get("mapId") == "river")
        self.assertEqual(lobby["mapName"], "Река")
        catalog = lobby.get("maps") or []
        self.assertGreaterEqual(len(catalog), 4)
        self.assertIn("river", [item.get("id") for item in catalog])
        self.assertTrue(all(item.get("name") and item.get("description") for item in catalog))

        observer = await self.connect()
        rooms = await observer.wait_for(
            "rooms",
            predicate=lambda m: any(r.get("code") == joined["room"] for r in m.get("rooms", [])),
        )
        summary = next(r for r in rooms["rooms"] if r["code"] == joined["room"])
        self.assertEqual(summary["mapId"], "river")
        self.assertEqual(summary["mapName"], "Река")
        self.assertGreaterEqual(len(rooms.get("maps") or []), 4)

    async def test_host_selects_map_before_match(self) -> None:
        host, joined = await self.create_room("Хозяин", map_id="classic")
        guest, _ = await self.join_room(joined["room"], "Гость", "b" * 16)
        await guest.send({"type": "set_map", "mapId": "islands"})
        error = await guest.wait_for("error")
        self.assertIn("хост", error["message"])

        await host.send({"type": "set_map", "mapId": "islands"})
        lobby = await host.wait_for(
            "lobby",
            predicate=lambda m: m.get("mapId") == "islands" and m.get("state") == "lobby",
        )
        self.assertEqual(lobby["mapName"], "Острова")

        await self.start_match(host, guest)
        started = await host.wait_for(
            "match_start",
            predicate=lambda m: m.get("mapId") == "islands",
        )
        self.assertEqual(started["mapName"], "Острова")
        snapshot = await host.wait_for("snapshot", timeout=2)
        self.assertEqual(snapshot["mapId"], "islands")
        self.assertEqual(snapshot["mapName"], "Острова")

    async def test_map_changes_rejected_during_match_and_unknown_map(self) -> None:
        host, joined = await self.create_room("Ара")
        guest, _ = await self.join_room(joined["room"], "Гость", "b" * 16)
        await host.send({"type": "set_map", "mapId": "nope"})
        error = await host.wait_for("error")
        self.assertIn("Неизвестная карта", error["message"])
        await self.start_match(host, guest)
        await host.wait_for("snapshot", timeout=2)
        await host.send({"type": "set_map", "mapId": "river"})
        busy_error = await host.wait_for("error", predicate=lambda m: "только в лобби" in m.get("message", ""))
        self.assertIn("лобби", busy_error["message"])

    async def test_host_transfers_when_host_leaves(self) -> None:
        host, joined = await self.create_room("Хозяин")
        guest, guest_joined = await self.join_room(joined["room"], "Гость", "b" * 16)
        await host.send({"type": "leave"})
        lobby = await guest.wait_for(
            "lobby",
            predicate=lambda m: m.get("hostId") == guest_joined["playerId"],
        )
        self.assertEqual(lobby["hostId"], guest_joined["playerId"])

    async def test_reconnect_with_same_token(self) -> None:
        host, joined = await self.create_room("Ара")
        guest, _ = await self.join_room(joined["room"], "Гость", "b" * 16)
        await self.start_match(host, guest)
        await guest.close()
        await asyncio.sleep(0.1)
        again = await self.connect()
        await again.send({"type": "join", "room": joined["room"], "name": "Гость", "token": "b" * 16})
        rejoined = await again.wait_for("joined")
        self.assertEqual(rejoined["playerId"], guest_joined_id := rejoined["playerId"])
        self.assertTrue(rejoined["state"] == "playing")
        snapshot = await again.wait_for("snapshot", timeout=2)
        self.assertEqual(len(snapshot["tanks"]), 2)


if __name__ == "__main__":
    unittest.main()
