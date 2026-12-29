"""Тесты подготовки сервера к Android-обёртке (Chaquopy).

Проверяют настраиваемый корень статики, перенос record.json в каталог
данных, управляемый запуск/остановку сервера и Python-бридж.
"""

from __future__ import annotations

import asyncio
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import android_bridge  # noqa: E402
import server as gateway_server  # noqa: E402


async def http_get(port: int, path: str) -> tuple[int, dict[str, str], bytes]:
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    writer.write(
        f"GET {path} HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: close\r\n\r\n".encode()
    )
    await writer.drain()
    raw = await asyncio.wait_for(reader.read(), timeout=10)
    writer.close()
    head, _, body = raw.partition(b"\r\n\r\n")
    lines = head.decode("latin-1").split("\r\n")
    status = int(lines[0].split(" ", 2)[1])
    headers: dict[str, str] = {}
    for line in lines[1:]:
        key, _, value = line.partition(":")
        headers[key.strip().lower()] = value.strip()
    return status, headers, body


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def make_static_tree(root: Path) -> None:
    files = {
        "static/index.html": "<html>custom-portal</html>",
        "static/account.js": "window.customAccount = true;",
        "static/favicon.ico": "ico",
        "solitaire-web/index.html": "<html>custom-solitaire</html>",
        "hill-climb/index.html": "<html>custom-hill</html>",
        "subway-runner/index.html": "<html>custom-subway</html>",
        "snake-survival/static/index.html": "<html>custom-snake</html>",
        "tanki/static/index.html": "<html>custom-tanki</html>",
        "chess/index.html": "<html>custom-chess</html>",
        "sea-battle/index.html": "<html>custom-sea</html>",
    }
    for relative, content in files.items():
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")


class StaticRootTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.static_root = self.base / "games"
        make_static_tree(self.static_root)
        self.gateway = gateway_server.Gateway(
            data_dir=self.base / "data",
            static_root=self.static_root,
        )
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

    async def test_static_and_games_served_from_custom_root(self) -> None:
        checks = {
            "/": b"custom-portal",
            "/static/account.js": b"window.customAccount",
            "/solitaire/": b"custom-solitaire",
            "/hill-climb/": b"custom-hill",
            "/subway-runner/": b"custom-subway",
            "/snake/": b"custom-snake",
            "/tanki/": b"custom-tanki",
            "/chess/": b"custom-chess",
            "/sea-battle/": b"custom-sea",
        }
        for path, marker in checks.items():
            with self.subTest(path=path):
                status, _, body = await http_get(self.port, path)
                self.assertEqual(status, 200, body[:200])
                self.assertIn(marker, body)

    async def test_games_static_root_env_is_used(self) -> None:
        with mock.patch.dict(
            os.environ, {"GAMES_STATIC_ROOT": str(self.static_root)}
        ):
            gateway = gateway_server.Gateway(data_dir=self.base / "env-data")
            gateway.load()
            server = await asyncio.start_server(
                gateway.handle_connection, "127.0.0.1", 0
            )
            port = server.sockets[0].getsockname()[1]
            try:
                status, _, body = await http_get(port, "/snake/")
                self.assertEqual(status, 200)
                self.assertIn(b"custom-snake", body)
                status, _, body = await http_get(port, "/")
                self.assertEqual(status, 200)
                self.assertIn(b"custom-portal", body)
            finally:
                server.close()
                await server.wait_closed()
                await gateway.stop()


class SourceRootTests(unittest.TestCase):
    def test_load_game_uses_custom_source_root(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            chess_dir = Path(tmp) / "chess"
            chess_dir.mkdir()
            (chess_dir / "server.py").write_text(
                'CUSTOM_MARKER = "from-custom-root"\n', encoding="utf-8"
            )
            module = gateway_server.load_game("chess", source_root=tmp)
            self.assertEqual(module.CUSTOM_MARKER, "from-custom-root")

    def test_source_root_env_is_resolved(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.dict(os.environ, {"GAMES_SOURCE_ROOT": tmp}):
                self.assertEqual(
                    gateway_server.resolve_source_root(), Path(tmp).resolve()
                )


class RecordPathTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.data_dir = self.base / "data"

    async def asyncTearDown(self) -> None:
        self.tmp.cleanup()

    def test_default_record_path_stays_in_games(self) -> None:
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("GAMES_DATA_DIR", None)
            gateway = gateway_server.Gateway()
            self.assertEqual(
                gateway.record_path,
                ROOT / "subway-runner" / "record.json",
            )

    async def test_explicit_data_dir_moves_record(self) -> None:
        gateway = gateway_server.Gateway(data_dir=self.data_dir)
        self.assertEqual(
            gateway.record_path, self.data_dir / "subway-record.json"
        )
        gateway.record_path.parent.mkdir(parents=True, exist_ok=True)
        gateway.record_path.write_text('{"best": 42}', encoding="utf-8")
        server = await asyncio.start_server(
            gateway.handle_connection, "127.0.0.1", 0
        )
        port = server.sockets[0].getsockname()[1]
        try:
            status, _, body = await http_get(
                port, "/subway-runner/api/record"
            )
            self.assertEqual(status, 200)
            self.assertEqual(json.loads(body), {"best": 42})
        finally:
            server.close()
            await server.wait_closed()

    def test_env_data_dir_moves_record(self) -> None:
        with mock.patch.dict(
            os.environ, {"GAMES_DATA_DIR": str(self.data_dir)}
        ):
            gateway = gateway_server.Gateway()
            self.assertEqual(
                gateway.record_path, self.data_dir / "subway-record.json"
            )
            self.assertEqual(gateway.accounts.data_dir, self.data_dir)


class ControllerTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.static_root = self.base / "games"
        make_static_tree(self.static_root)
        self.port = free_port()

    async def asyncTearDown(self) -> None:
        self.tmp.cleanup()

    async def test_start_stop_restart(self) -> None:
        controller = gateway_server.ServerController(
            host="127.0.0.1",
            port=self.port,
            data_dir=self.base / "data",
            static_root=self.static_root,
        )
        try:
            info = controller.start(timeout=15)
            self.assertTrue(info["running"])
            self.assertEqual(info["port"], self.port)
            self.assertEqual(info["url"], f"http://127.0.0.1:{self.port}/")

            status, _, body = await http_get(self.port, "/health")
            self.assertEqual(status, 200)
            self.assertTrue(json.loads(body)["ok"])
            status, _, body = await http_get(self.port, "/")
            self.assertEqual(status, 200)
            self.assertIn(b"custom-portal", body)

            again = controller.start(timeout=15)
            self.assertEqual(again["port"], self.port)

            controller.stop(timeout=15)
            self.assertFalse(controller.status()["running"])
            with self.assertRaises(OSError):
                await http_get(self.port, "/health")

            info = controller.start(timeout=15)
            self.assertTrue(info["running"])
            status, _, _ = await http_get(self.port, "/health")
            self.assertEqual(status, 200)
        finally:
            controller.stop(timeout=15)
        self.assertFalse(controller.status()["running"])

    async def test_bind_error_is_reported(self) -> None:
        blocker = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        blocker.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        blocker.bind(("127.0.0.1", self.port))
        blocker.listen(1)
        controller = gateway_server.ServerController(
            host="127.0.0.1",
            port=self.port,
            data_dir=self.base / "data",
            static_root=self.static_root,
        )
        try:
            with self.assertRaises(RuntimeError):
                controller.start(timeout=10)
            self.assertFalse(controller.status()["running"])
        finally:
            controller.stop(timeout=5)
            blocker.close()


class BridgeTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.static_root = self.base / "games"
        make_static_tree(self.static_root)
        self.port = free_port()

    async def asyncTearDown(self) -> None:
        android_bridge.stop()
        self.tmp.cleanup()

    async def test_bridge_start_status_stop(self) -> None:
        with mock.patch.dict(os.environ, {}, clear=False):
            info = android_bridge.start(
                host="127.0.0.1",
                port=self.port,
                data_dir=str(self.base / "data"),
                static_root=str(self.static_root),
                source_root=str(ROOT),
            )
            try:
                self.assertTrue(info["running"])
                self.assertEqual(
                    os.environ["GAMES_DATA_DIR"], str(self.base / "data")
                )
                self.assertEqual(
                    os.environ["GAMES_STATIC_ROOT"], str(self.static_root)
                )
                self.assertEqual(os.environ["GAMES_SOURCE_ROOT"], str(ROOT))
                self.assertTrue(android_bridge.status()["running"])
                status, _, body = await http_get(self.port, "/health")
                self.assertEqual(status, 200)
                self.assertTrue(json.loads(body)["ok"])
            finally:
                android_bridge.stop()
            self.assertFalse(android_bridge.status()["running"])

    async def test_bridge_json_helpers(self) -> None:
        with mock.patch.dict(os.environ, {}, clear=False):
            try:
                raw = android_bridge.start_json(
                    host="127.0.0.1",
                    port=self.port,
                    data_dir=str(self.base / "json-data"),
                    static_root=str(self.static_root),
                    source_root=str(ROOT),
                )
                info = json.loads(raw)
                self.assertTrue(info["running"])
                self.assertEqual(info["port"], self.port)
                status = json.loads(android_bridge.status_json())
                self.assertTrue(status["running"])
            finally:
                android_bridge.stop()
            stopped = json.loads(android_bridge.status_json())
            self.assertFalse(stopped["running"])


class CliTests(unittest.TestCase):
    def test_cli_server_still_starts_with_env_overrides(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            static_root = base / "games"
            make_static_tree(static_root)
            port = free_port()
            env = os.environ.copy()
            env.update(
                {
                    "PYTHONDONTWRITEBYTECODE": "1",
                    "GAMES_DATA_DIR": str(base / "data"),
                    "GAMES_STATIC_ROOT": str(static_root),
                }
            )
            process = subprocess.Popen(
                [
                    sys.executable,
                    str(ROOT / "server.py"),
                    "--host",
                    "127.0.0.1",
                    "--port",
                    str(port),
                ],
                cwd=ROOT,
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
            )
            try:
                deadline = time.time() + 10
                status = 0
                while time.time() < deadline:
                    if process.poll() is not None:
                        break
                    try:
                        with socket.create_connection(
                            ("127.0.0.1", port), timeout=0.3
                        ):
                            status = 200
                            break
                    except OSError:
                        time.sleep(0.1)
                self.assertEqual(status, 200, process.poll())
                status, _, body = asyncio.run(http_get(port, "/"))
                self.assertEqual(status, 200)
                self.assertIn(b"custom-portal", body)
            finally:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)


if __name__ == "__main__":
    unittest.main()
