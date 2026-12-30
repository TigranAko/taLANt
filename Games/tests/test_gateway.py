"""Тесты общего сервера: портал, префиксы игр и WebSocket за шлюзом."""

from __future__ import annotations

import asyncio
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tanki" / "tests"))

import server as gateway_server  # noqa: E402
from ws_client import WSClient  # noqa: E402


async def http_request(
    port: int,
    path: str,
    method: str = "GET",
    payload: dict | None = None,
    headers: dict[str, str] | None = None,
) -> tuple[int, dict[str, str], bytes]:
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    body = b""
    if payload is not None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    lines = [f"{method} {path} HTTP/1.1", "Host: 127.0.0.1"]
    for key, value in (headers or {}).items():
        lines.append(f"{key}: {value}")
    if payload is not None:
        lines.append("Content-Type: application/json")
        lines.append(f"Content-Length: {len(body)}")
    writer.write(("\r\n".join(lines) + "\r\n\r\n").encode("utf-8") + body)
    await writer.drain()
    raw = await asyncio.wait_for(reader.read(), timeout=10)
    writer.close()
    head, _, response_body = raw.partition(b"\r\n\r\n")
    head_lines = head.decode("latin-1").split("\r\n")
    status = int(head_lines[0].split(" ", 2)[1])
    response_headers: dict[str, str] = {}
    for line in head_lines[1:]:
        key, _, value = line.partition(":")
        response_headers[key.strip().lower()] = value.strip()
    return status, response_headers, response_body


async def http_get(port: int, path: str) -> tuple[int, dict[str, str], bytes]:
    return await http_request(port, path)


class GatewayTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.gateway = gateway_server.Gateway(data_dir=self.tmp.name)
        self.gateway.load()
        self.server = await asyncio.start_server(
            self.gateway.handle_connection, "127.0.0.1", 0
        )
        self.port = self.server.sockets[0].getsockname()[1]

    async def asyncTearDown(self) -> None:
        self.server.close()
        await self.server.wait_closed()
        await self.gateway.stop()
        self.tmp.cleanup()

    async def test_portal_and_health(self) -> None:
        status, headers, body = await http_get(self.port, "/")
        self.assertEqual(status, 200)
        self.assertIn("text/html", headers["content-type"])
        page = body.decode()
        self.assertIn('href="/snake/"', page)
        self.assertIn('href="/tanki/"', page)
        self.assertIn('href="/sea-battle/"', page)
        self.assertIn('href="/solitaire/"', page)
        self.assertIn('href="/hill-climb/"', page)
        self.assertIn('href="/subway-runner/"', page)
        self.assertIn('href="/chess/"', page)

        status, _, body = await http_get(self.port, "/health")
        self.assertEqual(status, 200)
        self.assertEqual(
            json.loads(body),
            {
                "ok": True,
                "games": [
                    "chess",
                    "hill-climb",
                    "sea-battle",
                    "snake",
                    "solitaire",
                    "subway-runner",
                    "tanki",
                ],
            },
        )

        status, _, body = await http_get(self.port, "/api/status")
        self.assertEqual(status, 200)
        data = json.loads(body)
        self.assertEqual(
            set(data["games"]),
            {
                "snake",
                "tanki",
                "sea-battle",
                "solitaire",
                "hill-climb",
                "subway-runner",
                "chess",
            },
        )
        self.assertEqual(data["games"]["snake"]["url"], "/snake/")
        self.assertEqual(data["games"]["tanki"]["url"], "/tanki/")
        self.assertEqual(data["games"]["sea-battle"]["url"], "/sea-battle/")
        self.assertEqual(data["games"]["solitaire"]["url"], "/solitaire/")
        self.assertTrue(data["games"]["solitaire"]["singleplayer"])
        self.assertEqual(data["games"]["hill-climb"]["url"], "/hill-climb/")
        self.assertEqual(data["games"]["subway-runner"]["url"], "/subway-runner/")
        self.assertEqual(data["games"]["chess"]["url"], "/chess/")
        self.assertIn("rooms", data["games"]["chess"])
        self.assertIn("connections", data["games"]["chess"])
        self.assertNotIn("singleplayer", data["games"]["chess"])
        self.assertNotIn("rooms", data["games"]["solitaire"])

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

        status, headers, body = await http_get(self.port, "/favicon.ico")
        self.assertEqual(status, 200)
        self.assertEqual(headers["content-type"], "image/x-icon")
        self.assertTrue(body.startswith(b"\x00\x00\x01\x00"))

        status, headers, _ = await http_get(self.port, "/snake")
        self.assertEqual(status, 301)
        self.assertEqual(headers["location"], "/snake/")
        status, _, _ = await http_get(self.port, "/other/")
        self.assertEqual(status, 404)

    async def test_solo_games_served_under_prefixes(self) -> None:
        cases = (
            ("solitaire", "Косынка", "game.js"),
            ("hill-climb", "Горный заезд", None),
            ("subway-runner", "Subway Runner", None),
        )
        for game, marker, script in cases:
            with self.subTest(game=game):
                status, headers, body = await http_get(self.port, f"/{game}/")
                self.assertEqual(status, 200)
                self.assertIn("text/html", headers["content-type"])
                page = body.decode()
                self.assertIn(marker.lower(), page.lower())
                if script:
                    status, headers, body = await http_get(
                        self.port, f"/{game}/{script}"
                    )
                    self.assertEqual(status, 200)
                    self.assertIn("javascript", headers["content-type"])
                    self.assertTrue(body)
                    status, _, _ = await http_get(self.port, f"/{game}/style.css")
                    self.assertEqual(status, 200)
                status, headers, _ = await http_get(self.port, f"/{game}")
                self.assertEqual(status, 301)
                self.assertEqual(headers["location"], f"/{game}/")
                status, _, _ = await http_get(self.port, f"/{game}/missing.js")
                self.assertEqual(status, 404)
                status, _, _ = await http_get(
                    self.port, f"/{game}/../server.py"
                )
                self.assertEqual(status, 404)

        reader, writer = await asyncio.open_connection("127.0.0.1", self.port)
        writer.write(
            b"POST /solitaire/ HTTP/1.1\r\nHost: 127.0.0.1\r\n"
            b"Content-Length: 0\r\n\r\n"
        )
        await writer.drain()
        raw = await asyncio.wait_for(reader.read(), timeout=5)
        writer.close()
        self.assertEqual(int(raw.split(b" ", 2)[1]), 405)

    async def test_chess_lan_assets_and_offline_perft(self) -> None:
        status, headers, body = await http_get(self.port, "/chess/")
        self.assertEqual(status, 200)
        self.assertIn("text/html", headers["content-type"])
        page = body.decode()
        self.assertIn("Шахматы", page)
        self.assertIn('href="style.css"', page)
        self.assertIn('src="app.js"', page)
        self.assertIn('src="engine.js"', page)

        for asset in ("engine.js", "app.js", "style.css"):
            status, headers, body = await http_get(self.port, f"/chess/{asset}")
            self.assertEqual(status, 200, asset)
            self.assertIn("javascript" if asset.endswith(".js") else "css",
                          headers["content-type"])
            self.assertTrue(body)
        status, _, test_page = await http_get(self.port, "/chess/tests/perft.html")
        self.assertEqual(status, 200)
        self.assertIn("tests.js", test_page.decode())
        status, _, tests_js = await http_get(self.port, "/chess/tests/tests.js")
        self.assertEqual(status, 200)
        self.assertIn(b"chessTestResults", tests_js)

        status, _, rooms_body = await http_get(self.port, "/chess/api/rooms")
        self.assertEqual(status, 200)
        rooms_data = json.loads(rooms_body)
        self.assertTrue(rooms_data["ok"])
        self.assertIsInstance(rooms_data["rooms"], list)

        status, _, _ = await http_get(self.port, "/chess/../server.py")
        self.assertEqual(status, 404)

    async def test_subway_runner_record_api(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            record = Path(tmp) / "record.json"
            self.gateway.record_path = record

            status, headers, body = await http_get(
                self.port, "/subway-runner/api/record"
            )
            self.assertEqual(status, 200)
            self.assertIn("application/json", headers["content-type"])
            self.assertEqual(json.loads(body), {"best": 0})

            async def post_record(payload: dict) -> tuple[int, dict]:
                data = json.dumps(payload).encode()
                reader, writer = await asyncio.open_connection(
                    "127.0.0.1", self.port
                )
                writer.write(
                    (
                        "POST /subway-runner/api/record HTTP/1.1\r\n"
                        "Host: 127.0.0.1\r\n"
                        "Content-Type: application/json\r\n"
                        f"Content-Length: {len(data)}\r\n\r\n"
                    ).encode()
                    + data
                )
                await writer.drain()
                raw = await asyncio.wait_for(reader.read(), timeout=5)
                writer.close()
                head, _, body = raw.partition(b"\r\n\r\n")
                return int(head.split(b" ", 2)[1]), json.loads(body)

            status, data = await post_record({"best": 420})
            self.assertEqual(status, 200)
            self.assertEqual(data, {"best": 420})
            status, _, body = await http_get(
                self.port, "/subway-runner/api/record"
            )
            self.assertEqual(status, 200)
            self.assertEqual(json.loads(body), {"best": 420})
            status, data = await post_record({"best": -5})
            self.assertEqual(status, 200)
            self.assertEqual(data, {"best": 0})
            status, _ = await post_record({"best": "abc"})
            self.assertEqual(status, 400)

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

    async def test_games_include_account_client_and_mobile_viewport(self) -> None:
        status, headers, body = await http_get(self.port, "/static/account.js")
        self.assertEqual(status, 200)
        self.assertIn("javascript", headers["content-type"])
        self.assertIn(b"GamesAccount", body)

        expected_name_field = {
            "snake": 'id="name-input"',
            "tanki": 'id="name-input"',
            "sea-battle": 'id="name-input"',
            "chess": 'id="lanName"',
        }
        for path in (
            "/snake/",
            "/tanki/",
            "/sea-battle/",
            "/chess/",
            "/solitaire/",
            "/hill-climb/",
            "/subway-runner/",
        ):
            with self.subTest(path=path):
                status, headers, body = await http_get(self.port, path)
                self.assertEqual(status, 200)
                self.assertIn("text/html", headers["content-type"])
                page = body.decode("utf-8")
                self.assertIn('name="viewport"', page)
                self.assertIn("width=device-width", page)
                self.assertIn('/static/account.js', page)
                self.assertIn("data-account-widget", page)
                game = path.strip("/")
                if game in expected_name_field:
                    self.assertIn("data-account-name", page)
                    marker = expected_name_field[game]
                    field_start = page.index(marker)
                    field_end = page.index(">", field_start)
                    self.assertIn(
                        "data-account-name", page[field_start:field_end], game
                    )

    async def test_tanki_mobile_touch_controls_present(self) -> None:
        status, _, body = await http_get(self.port, "/tanki/")
        self.assertEqual(status, 200)
        page = body.decode("utf-8")
        self.assertIn('id="touch-controls"', page)
        self.assertIn('id="touch-stick"', page)
        self.assertIn('id="touch-aim"', page)

        status, _, js = await http_get(self.port, "/tanki/game.js")
        self.assertEqual(status, 200)
        script = js.decode("utf-8")
        self.assertIn("touchEnabled", script)
        self.assertIn("setupTouchControls", script)

        status, _, css = await http_get(self.port, "/tanki/style.css")
        self.assertEqual(status, 200)
        styles = css.decode("utf-8")
        self.assertIn(".touch-stick", styles)
        self.assertIn("touch-action: none", styles)

    async def test_game_clients_use_account_storage_and_auth(self) -> None:
        network_scripts = {
            "/snake/game.js": "authToken",
            "/tanki/game.js": "authToken",
            "/sea-battle/app.js": "withAuthToken",
            "/chess/app.js": "authToken",
        }
        for path, token_marker in network_scripts.items():
            with self.subTest(path=path):
                status, _, body = await http_get(self.port, path)
                self.assertEqual(status, 200)
                script = body.decode("utf-8")
                self.assertIn("GamesAccount", script)
                self.assertIn("getAuthToken", script)
                self.assertIn(token_marker, script)

        solo_scripts = {
            "/solitaire/game.js": "solitaire",
            "/hill-climb/": "hill-climb",
            "/subway-runner/": "subway-runner",
        }
        for path, game in solo_scripts.items():
            with self.subTest(path=path):
                status, _, body = await http_get(self.port, path)
                self.assertEqual(status, 200)
                script = body.decode("utf-8")
                self.assertIn("GamesAccount", script)
                self.assertIn("registerGameSync", script)
                self.assertIn("queueGameSave", script)
                self.assertIn(game, script)

    async def test_standalone_game_servers_serve_account_client(self) -> None:
        account_js = (ROOT / "static" / "account.js").read_bytes()
        for game in ("snake", "tanki", "chess"):
            with self.subTest(game=game):
                module = self.gateway.modules[game]
                raw = module.static_response("/static/account.js", "GET")
                head, _, body = raw.partition(b"\r\n\r\n")
                self.assertIn(b"200 OK", head.split(b"\r\n", 1)[0])
                self.assertIn(b"javascript", head.lower())
                self.assertEqual(body, account_js)

        status, content_type, body = self.gateway.sea_app.handle(
            "GET", "/static/account.js", {}
        )
        self.assertEqual(status, 200)
        self.assertIn("javascript", content_type)
        self.assertEqual(body, account_js)

    async def test_auth_http_flow_and_progress(self) -> None:
        status, _, body = await http_request(
            self.port,
            "/api/auth/register",
            "POST",
            {"username": "ИгрокАкк", "password": "secret1"},
        )
        self.assertEqual(status, 201, body)
        registered = json.loads(body)
        token = registered["token"]
        self.assertEqual(registered["user"]["username"], "ИгрокАкк")

        status, _, body = await http_request(
            self.port,
            "/api/auth/register",
            "POST",
            {"username": "игрокакк", "password": "secret1"},
        )
        self.assertEqual(status, 409)

        status, _, body = await http_request(
            self.port, "/api/auth/me", headers={"Authorization": f"Bearer {token}"}
        )
        self.assertEqual(status, 200)
        me = json.loads(body)
        self.assertEqual(me["user"]["username"], "ИгрокАкк")
        self.assertEqual(me["progress"], [])

        progress = {"v": 1, "values": {"solitaire_save_v1": "{}"}}
        status, _, body = await http_request(
            self.port,
            "/api/progress/solitaire",
            "PUT",
            {"data": progress},
            {"Authorization": f"Bearer {token}"},
        )
        self.assertEqual(status, 200, body)
        self.assertGreater(json.loads(body)["updatedAt"], 0)

        status, _, body = await http_request(
            self.port,
            "/api/progress/solitaire",
            headers={"X-Auth-Token": token},
        )
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["data"], progress)

        status, _, body = await http_request(
            self.port,
            "/api/auth/me",
            headers={"Authorization": f"Bearer {token}"},
        )
        self.assertEqual(status, 200)
        self.assertEqual(
            [item["game"] for item in json.loads(body)["progress"]], ["solitaire"]
        )

        status, _, _ = await http_request(
            self.port, "/api/progress/solitaire", headers={"Authorization": "Bearer bad"}
        )
        self.assertEqual(status, 401)
        status, _, _ = await http_request(
            self.port,
            "/api/progress/unknown",
            "PUT",
            {"data": {}},
            {"Authorization": f"Bearer {token}"},
        )
        self.assertEqual(status, 404)
        status, _, _ = await http_request(
            self.port,
            "/api/auth/logout",
            "POST",
            {},
            {"Authorization": f"Bearer {token}"},
        )
        self.assertEqual(status, 200)

    async def test_websocket_account_token_overrides_player_name(self) -> None:
        status, _, body = await http_request(
            self.port,
            "/api/auth/register",
            "POST",
            {"username": "СетевойИгрок", "password": "secret1"},
        )
        self.assertEqual(status, 201)
        token = json.loads(body)["token"]
        for game in ("snake", "tanki"):
            with self.subTest(game=game):
                ws = await WSClient.connect("127.0.0.1", self.port, f"/{game}/ws")
                try:
                    self.assertEqual((await ws.recv_json(timeout=3))["type"], "rooms")
                    await ws.send_json(
                        {
                            "type": "create",
                            "name": "ЧужоеИмя",
                            "roomName": "Комната",
                            "token": "q" * 16,
                            "authToken": token,
                        }
                    )
                    lobby = None
                    for _ in range(8):
                        message = await ws.recv_json(timeout=3)
                        if message.get("type") == "lobby":
                            lobby = message
                            break
                    self.assertIsNotNone(lobby)
                    self.assertEqual(
                        [p["name"] for p in lobby["players"]], ["СетевойИгрок"]
                    )
                finally:
                    await ws.close()


if __name__ == "__main__":
    unittest.main()
