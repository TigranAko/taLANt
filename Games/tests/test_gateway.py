"""Тесты общего сервера: портал, префиксы игр и WebSocket за шлюзом."""

from __future__ import annotations

import asyncio
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tanki" / "tests"))

import server as gateway_server  # noqa: E402
from ws_client import WSClient  # noqa: E402


async def http_get(port: int, path: str) -> tuple[int, dict[str, str], bytes]:
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    writer.write(f"GET {path} HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n".encode())
    await writer.drain()
    raw = await asyncio.wait_for(reader.read(), timeout=5)
    writer.close()
    head, _, body = raw.partition(b"\r\n\r\n")
    lines = head.decode("latin-1").split("\r\n")
    status = int(lines[0].split(" ", 2)[1])
    headers: dict[str, str] = {}
    for line in lines[1:]:
        key, _, value = line.partition(":")
        headers[key.strip().lower()] = value.strip()
    return status, headers, body


class GatewayTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.gateway = gateway_server.Gateway()
        self.gateway.load()
        self.server = await asyncio.start_server(
            self.gateway.handle_connection, "127.0.0.1", 0
        )
        self.port = self.server.sockets[0].getsockname()[1]

    async def asyncTearDown(self) -> None:
        self.server.close()
        await self.server.wait_closed()
        await self.gateway.stop()

    async def test_portal_and_health(self) -> None:
        status, headers, body = await http_get(self.port, "/")
        self.assertEqual(status, 200)
        self.assertIn("text/html", headers["content-type"])
        page = body.decode()
        self.assertIn('href="/snake/"', page)
        self.assertIn('href="/tanki/"', page)
        self.assertIn('href="/sea-battle/"', page)

        status, _, body = await http_get(self.port, "/health")
        self.assertEqual(status, 200)
        self.assertEqual(
            json.loads(body),
            {"ok": True, "games": ["sea-battle", "snake", "tanki"]},
        )

        status, _, body = await http_get(self.port, "/api/status")
        self.assertEqual(status, 200)
        data = json.loads(body)
        self.assertEqual(set(data["games"]), {"snake", "tanki", "sea-battle"})
        self.assertEqual(data["games"]["snake"]["url"], "/snake/")
        self.assertEqual(data["games"]["tanki"]["url"], "/tanki/")
        self.assertEqual(data["games"]["sea-battle"]["url"], "/sea-battle/")

    async def test_games_served_under_prefixes(self) -> None:
        for game, marker, script in (
            ("snake", "Змейка", "game.js"),
            ("tanki", "ТАНЧИКИ", "game.js"),
            ("sea-battle", "Морской бой", "app.js"),
        ):
            with self.subTest(game=game):
                status, headers, body = await http_get(self.port, f"/{game}/")
                self.assertEqual(status, 200)
                self.assertIn("text/html", headers["content-type"])
                page = body.decode()
                self.assertIn(marker.lower(), page.lower())
                self.assertIn('href="style.css"', page)
                self.assertIn(f'src="{script}"', page)

                for asset in ("style.css", script):
                    status, _, body = await http_get(
                        self.port, f"/{game}/{asset}"
                    )
                    self.assertEqual(status, 200, asset)
                    self.assertTrue(body)

                status, _, _ = await http_get(self.port, f"/{game}/api/status")
                self.assertEqual(status, 200)
                status, _, _ = await http_get(self.port, f"/{game}/no-such-file")
                self.assertEqual(status, 404)

        status, headers, _ = await http_get(self.port, "/snake")
        self.assertEqual(status, 301)
        self.assertEqual(headers["location"], "/snake/")
        status, _, _ = await http_get(self.port, "/other/")
        self.assertEqual(status, 404)

    async def test_sea_battle_tables_behind_gateway(self) -> None:
        self.gateway.set_port(self.port)

        async def post(path: str, payload: dict, token: str | None = None):
            reader, writer = await asyncio.open_connection("127.0.0.1", self.port)
            data = json.dumps(payload).encode()
            headers = [
                f"POST /sea-battle{path} HTTP/1.1",
                "Host: 127.0.0.1",
                "Content-Type: application/json",
                f"Content-Length: {len(data)}",
            ]
            if token:
                headers.append(f"X-Player-Token: {token}")
            writer.write(("\r\n".join(headers) + "\r\n\r\n").encode() + data)
            await writer.drain()
            raw = await asyncio.wait_for(reader.read(), timeout=5)
            writer.close()
            head, _, body = raw.partition(b"\r\n\r\n")
            status = int(head.split(b" ", 2)[1])
            return status, json.loads(body)

        status, joined = await post("/api/join", {"name": "Анна"})
        self.assertEqual(status, 200)
        self.assertEqual(joined["state"]["phase"], "waiting")
        self.assertEqual(len(joined["table"]), 4)

        status, second = await post("/api/join", {"name": "Борис"})
        self.assertEqual(status, 200)
        self.assertEqual(second["table"], joined["table"])
        self.assertEqual(second["state"]["phase"], "placement")

        reader, writer = await asyncio.open_connection("127.0.0.1", self.port)
        writer.write(
            b"GET /sea-battle/api/info HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n"
        )
        await writer.drain()
        raw = await asyncio.wait_for(reader.read(), timeout=5)
        writer.close()
        head, _, body = raw.partition(b"\r\n\r\n")
        self.assertEqual(int(head.split(b" ", 2)[1]), 200)
        payload = json.loads(body)
        self.assertTrue(payload["urls"])
        self.assertTrue(all(f":{self.port}" in url for url in payload["urls"]))

        status, _, body = await http_get(self.port, "/api/status")
        self.assertEqual(status, 200)
        status_data = json.loads(body)
        self.assertEqual(status_data["games"]["sea-battle"]["rooms"], 1)

    async def test_websocket_rooms_isolated_behind_prefixes(self) -> None:
        for game, kind in (("snake", "create"), ("tanki", "create")):
            with self.subTest(game=game):
                ws = await WSClient.connect("127.0.0.1", self.port, f"/{game}/ws")
                try:
                    first = await ws.recv_json(timeout=3)
                    self.assertEqual(first["type"], "rooms")
                    await ws.send_json(
                        {
                            "type": kind,
                            "name": f"Тест-{game}",
                            "roomName": "Комната",
                            "token": "z" * 16,
                        }
                    )
                    self.assertEqual((await ws.recv_json(timeout=3))["type"], "joined")
                    lobby = await ws.recv_json(timeout=3)
                    self.assertEqual(lobby["type"], "lobby")
                    self.assertEqual(len(lobby["players"]), 1)
                finally:
                    await ws.close()


if __name__ == "__main__":
    unittest.main()
