#!/usr/bin/env python3
"""Единый сервер для всех игр по локальной сети.

Запуск:
    python3 server.py
    python3 server.py --port 8080

Один процесс и один порт: на главной странице выбирается игра, а каждая игра
живёт по своему адресу (/snake/, /tanki/, /sea-battle/, /chess/ и одиночные игры).
Интернет и сторонние пакеты не нужны — только стандартная библиотека Python.
"""

from __future__ import annotations

import argparse
import asyncio
import importlib.util
import json
import mimetypes
import socket
import sys
import time
from http import HTTPStatus
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit

from auth import Accounts, AuthError

HERE = Path(__file__).resolve().parent
STATIC = HERE / "static"

GAMES = {
    "snake": HERE / "snake-survival",
    "tanki": HERE / "tanki",
    "sea-battle": HERE / "sea-battle",
    "chess": HERE / "chess",
}
GAME_TITLES = {
    "snake": "Змейка: выживание",
    "tanki": "Танчики",
    "sea-battle": "Морской бой",
    "chess": "Шахматы по локальной сети",
}

# Одиночные игры не требуют комнат и сети: это обычные статические сайты,
# которые общий сервер раздаёт по своему префиксу.
SOLO_GAMES = {
    "solitaire": {
        "title": "Косынка",
        "dir": HERE / "solitaire-web",
        "description": "Классический пасьянс",
    },
    "hill-climb": {
        "title": "Hill Climb Racing",
        "dir": HERE / "hill-climb",
        "description": "Аркадные гонки по холмам",
    },
    "subway-runner": {
        "title": "Subway Runner",
        "dir": HERE / "subway-runner",
        "description": "Бесконечный раннер",
    },
}
SUBWAY_RECORD = HERE / "subway-runner" / "record.json"


def log(message: str) -> None:
    print(time.strftime("[%H:%M:%S]"), message, flush=True)


# ----------------------------------------------------------------------
# Загрузка игр под уникальными именами модулей
# ----------------------------------------------------------------------
def load_module(
    name: str,
    path: Path,
    aliases: dict[str, Any] | None = None,
) -> Any:
    """Загружает файл как модуль, подменяя имена локальных зависимостей.

    Игры используют модули ``server``/``bots`` и свои ``sim``/``simulation``.
    Уникальные имена и временные псевдонимы позволяют держать их в одном
    процессе, не переписывая импорты внутри игр.
    """
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Не удалось загрузить модуль {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    saved: dict[str, Any] = {}
    for alias, target in (aliases or {}).items():
        saved[alias] = sys.modules.get(alias)
        sys.modules[alias] = target
    try:
        spec.loader.exec_module(module)
    finally:
        for alias, previous in saved.items():
            if previous is None:
                sys.modules.pop(alias, None)
            else:
                sys.modules[alias] = previous
    return module


def load_game(name: str) -> Any:
    folder = GAMES[name]
    if name == "sea-battle":
        return load_module("lan_sea_battle_server", folder / "server.py")
    if name == "chess":
        return load_module("lan_chess_server", folder / "server.py")
    if name == "snake":
        simulation = load_module(
            "lan_snake_simulation", folder / "simulation.py"
        )
        bots = load_module(
            "lan_snake_bots",
            folder / "bots.py",
            {"simulation": simulation},
        )
        return load_module(
            "lan_snake_server",
            folder / "server.py",
            {"bots": bots, "simulation": simulation},
        )
    sim = load_module("lan_tanki_sim", folder / "sim.py")
    bots = load_module("lan_tanki_bots", folder / "bots.py", {"sim": sim})
    return load_module(
        "lan_tanki_server",
        folder / "server.py",
        {"bots": bots, "sim": sim},
    )


# ----------------------------------------------------------------------
# HTTP-ответы и главная страница
# ----------------------------------------------------------------------
def read_best_score(path: Path) -> int:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return max(0, int(data.get("best", 0)))
    except (OSError, ValueError, TypeError, AttributeError):
        return 0


def write_best_score(path: Path, value: Any) -> int:
    best = max(0, min(10**9, int(value)))
    path.write_text(
        json.dumps({"best": best}, ensure_ascii=False), encoding="utf-8"
    )
    return best


def http_response(
    status: str,
    body: bytes = b"",
    content_type: str = "text/plain; charset=utf-8",
    extra_headers: dict[str, str] | None = None,
    include_body: bool = True,
) -> bytes:
    headers = [
        f"HTTP/1.1 {status}",
        f"Content-Type: {content_type}",
        f"Content-Length: {len(body)}",
        "Cache-Control: no-store",
        "X-Content-Type-Options: nosniff",
        "Connection: close",
    ]
    if extra_headers:
        headers.extend(f"{key}: {value}" for key, value in extra_headers.items())
    data = ("\r\n".join(headers) + "\r\n\r\n").encode("latin-1")
    return data + (body if include_body else b"")


def static_response(path: str, method: str) -> bytes:
    parsed = urlsplit(path)
    route = unquote(parsed.path)
    if route in ("/", "/index.html"):
        relative = "index.html"
    elif route.startswith("/static/"):
        relative = route[len("/static/"):]
    else:
        relative = route.lstrip("/")
    if not relative or relative.startswith(".") or ".." in Path(relative).parts:
        return http_response("404 Not Found", b"Not found")
    candidate = (STATIC / relative).resolve()
    try:
        candidate.relative_to(STATIC.resolve())
    except ValueError:
        return http_response("404 Not Found", b"Not found")
    if not candidate.is_file():
        return http_response("404 Not Found", b"Not found")
    body = candidate.read_bytes()
    content_type = mimetypes.guess_type(candidate.name)[0] or "application/octet-stream"
    if content_type.startswith("text/") or content_type in (
        "application/javascript",
        "application/json",
    ):
        content_type += "; charset=utf-8"
    return http_response("200 OK", body, content_type, include_body=method != "HEAD")


def solo_static_response(slug: str, target: str, method: str) -> bytes:
    """Отдаёт файл одиночной игры из её папки (только GET/HEAD)."""
    info = SOLO_GAMES[slug]
    root = info["dir"].resolve()
    route = unquote(urlsplit(target).path)
    relative = route[len(f"/{slug}"):].lstrip("/") or "index.html"
    parts = Path(relative).parts
    if any(part in ("", ".", "..") or part.startswith(".") for part in parts):
        return http_response("404 Not Found", b"Not found")
    candidate = (root / relative).resolve()
    try:
        candidate.relative_to(root)
    except ValueError:
        return http_response("404 Not Found", b"Not found")
    if candidate.is_dir():
        candidate = candidate / "index.html"
    if not candidate.is_file():
        return http_response("404 Not Found", b"Not found")
    body = candidate.read_bytes()
    content_type = (
        mimetypes.guess_type(candidate.name)[0] or "application/octet-stream"
    )
    if content_type.startswith("text/") or content_type in (
        "application/javascript",
        "application/json",
        "image/svg+xml",
    ):
        content_type += "; charset=utf-8"
    return http_response("200 OK", body, content_type, include_body=method != "HEAD")


async def read_head(
    reader: asyncio.StreamReader,
) -> tuple[str, str, dict[str, str], bytes] | None:
    """Читает строку запроса и заголовки, возвращая их обратно для игры."""
    try:
        raw = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), timeout=10)
    except (asyncio.TimeoutError, asyncio.IncompleteReadError, ConnectionError):
        return None
    except asyncio.LimitOverrunError:
        return None
    if len(raw) > 64 * 1024:
        return None
    try:
        lines = raw.decode("latin-1").split("\r\n")
        method, target, _version = lines[0].split(" ", 2)
    except (UnicodeDecodeError, ValueError, IndexError):
        return None
    headers: dict[str, str] = {}
    for line in lines[1:]:
        if not line:
            continue
        try:
            key, value = line.split(":", 1)
        except ValueError:
            continue
        headers[key.strip().lower()] = value.strip()
    return method, target, headers, raw


async def pump(reader: asyncio.StreamReader, target: asyncio.StreamReader) -> None:
    """Передаёт остаток соединения (WebSocket-кадры) загруженному приложению."""
    try:
        while True:
            chunk = await reader.read(65536)
            if not chunk:
                break
            target.feed_data(chunk)
    except (ConnectionError, OSError, asyncio.CancelledError):
        pass
    finally:
        try:
            target.feed_eof()
        except Exception:  # noqa: BLE001
            pass


class Gateway:
    MAX_BODY = 64 * 1024
    MAX_AUTH_BODY = 128 * 1024

    def __init__(self, data_dir: Path | str | None = None) -> None:
        self.hubs: dict[str, Any] = {}
        self.modules: dict[str, Any] = {}
        self.sea_app: Any = None
        self.record_path: Path = SUBWAY_RECORD
        self.accounts = Accounts(data_dir=data_dir)

    def load(self) -> None:
        for name in GAMES:
            module = load_game(name)
            self.modules[name] = module
            if name == "sea-battle":
                self.sea_app = module.SeaApp()
                self.sea_app.verify_account_token = self.accounts.user_from_token
                log(f"Игра «{GAME_TITLES[name]}» подключена на /{name}/")
                continue
            hub = module.Hub(base_path=f"/{name}")
            hub.verify_account_token = self.accounts.user_from_token
            hub.start()
            self.hubs[name] = hub
            log(f"Игра «{GAME_TITLES[name]}» подключена на /{name}/")
        for name, info in SOLO_GAMES.items():
            log(f"Одиночная игра «{info['title']}» доступна на /{name}/")

    def set_port(self, port: int) -> None:
        """Сообщает «Морскому бою» адреса для ссылки-приглашения."""
        if self.sea_app is None:
            return
        origins = [f"http://{ip}:{port}" for ip in lan_addresses()]
        if not origins:
            origins = [f"http://localhost:{port}"]
        self.sea_app.public_urls = origins

    async def stop(self) -> None:
        for hub in self.hubs.values():
            await hub.stop()
        self.hubs.clear()
        if self.sea_app is not None:
            self.sea_app.close()

    def status(self) -> dict[str, Any]:
        games: dict[str, Any] = {}
        for name, hub in self.hubs.items():
            games[name] = {
                "title": GAME_TITLES[name],
                "url": f"/{name}/",
                "rooms": len(hub.rooms),
                "connections": len(hub.connections),
            }
        if self.sea_app is not None:
            stats = self.sea_app.stats()
            games["sea-battle"] = {
                "title": GAME_TITLES["sea-battle"],
                "url": "/sea-battle/",
                "rooms": stats["tables"],
                "players": stats["players"],
            }
        for name, info in SOLO_GAMES.items():
            games[name] = {
                "title": info["title"],
                "url": f"/{name}/",
                "singleplayer": True,
            }
        return {"ok": True, "games": games}

    # ------------------------------------------------------------------
    # Аккаунты, JWT и прогресс: /api/auth/*, /api/progress/*
    # ------------------------------------------------------------------
    async def _read_json_body(
        self, reader: asyncio.StreamReader, headers: dict[str, str]
    ) -> dict[str, Any]:
        try:
            length = int(headers.get("content-length", "0") or "0")
        except ValueError as exc:
            raise AuthError("Некорректный Content-Length", 400) from exc
        if length < 0:
            raise AuthError("Некорректный Content-Length", 400)
        if length > self.MAX_AUTH_BODY:
            raise AuthError("Слишком большой запрос", 413)
        if length == 0:
            return {}
        try:
            raw = await asyncio.wait_for(reader.readexactly(length), timeout=12)
        except (asyncio.IncompleteReadError, asyncio.TimeoutError) as exc:
            raise AuthError("Не удалось прочитать запрос", 400) from exc
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as exc:
            raise AuthError("Некорректный JSON", 400) from exc
        if not isinstance(data, dict):
            raise AuthError("Ожидался JSON-объект", 400)
        return data

    @staticmethod
    def _auth_token(headers: dict[str, str]) -> str | None:
        raw = headers.get("authorization", "")
        if raw.lower().startswith("bearer "):
            token = raw[7:].strip()
            if token:
                return token
        alt = headers.get("x-auth-token", "").strip()
        return alt or None

    def _auth_user(self, headers: dict[str, str]) -> dict[str, Any]:
        token = self._auth_token(headers)
        return self.accounts.authenticate(token)

    @staticmethod
    def _write_json(
        writer: asyncio.StreamWriter,
        status: int,
        payload: dict[str, Any],
        extra_headers: dict[str, str] | None = None,
    ) -> None:
        body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        try:
            phrase = HTTPStatus(status).phrase
        except ValueError:
            phrase = "OK"
        headers = [
            f"HTTP/1.1 {status} {phrase}",
            "Content-Type: application/json; charset=utf-8",
            f"Content-Length: {len(body)}",
            "Cache-Control: no-store",
            "X-Content-Type-Options: nosniff",
            "Connection: close",
        ]
        if extra_headers:
            headers.extend(f"{key}: {value}" for key, value in extra_headers.items())
        writer.write(("\r\n".join(headers) + "\r\n\r\n").encode("latin-1") + body)

    async def _handle_api(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
        method: str,
        target: str,
        headers: dict[str, str],
    ) -> None:
        route = unquote(urlsplit(target).path)
        extra: dict[str, str] = {}
        try:
            if route == "/api/auth/register":
                if method != "POST":
                    raise AuthError("Метод не поддерживается", 405)
                body = await self._read_json_body(reader, headers)
                user = await asyncio.to_thread(
                    self.accounts.register, body.get("username"), body.get("password")
                )
                token = self.accounts.issue_token(user)
                self._write_json(writer, 201, {"ok": True, "token": token, "user": user})
            elif route == "/api/auth/login":
                if method != "POST":
                    raise AuthError("Метод не поддерживается", 405)
                body = await self._read_json_body(reader, headers)
                user = await asyncio.to_thread(
                    self.accounts.login, body.get("username"), body.get("password")
                )
                token = self.accounts.issue_token(user)
                self._write_json(writer, 200, {"ok": True, "token": token, "user": user})
            elif route == "/api/auth/me":
                if method != "GET":
                    raise AuthError("Метод не поддерживается", 405)
                user = self._auth_user(headers)
                progress = await asyncio.to_thread(
                    self.accounts.list_progress, user["id"]
                )
                self._write_json(
                    writer, 200, {"ok": True, "user": user, "progress": progress}
                )
            elif route == "/api/auth/logout":
                if method != "POST":
                    raise AuthError("Метод не поддерживается", 405)
                self._write_json(writer, 200, {"ok": True})
            elif route == "/api/progress" or route.startswith("/api/progress/"):
                user = self._auth_user(headers)
                rest = route[len("/api/progress"):].strip("/")
                if not rest:
                    if method != "GET":
                        raise AuthError("Метод не поддерживается", 405)
                    items = await asyncio.to_thread(
                        self.accounts.list_progress, user["id"]
                    )
                    self._write_json(writer, 200, {"ok": True, "progress": items})
                    return
                game = rest.split("/")[0]
                if "/" in rest:
                    raise AuthError("Неизвестный адрес", 404)
                if method == "GET":
                    result = await asyncio.to_thread(
                        self.accounts.get_progress, user["id"], game
                    )
                    self._write_json(writer, 200, {"ok": True, **result})
                elif method in ("PUT", "POST"):
                    body = await self._read_json_body(reader, headers)
                    data = body.get("data") if "data" in body else body
                    result = await asyncio.to_thread(
                        self.accounts.save_progress, user["id"], game, data
                    )
                    self._write_json(writer, 200, {"ok": True, **result})
                else:
                    raise AuthError("Метод не поддерживается", 405)
            else:
                raise AuthError("Неизвестный адрес API", 404)
        except AuthError as exc:
            if exc.status == 401:
                extra["WWW-Authenticate"] = "Bearer"
            self._write_json(
                writer,
                exc.status,
                {"ok": False, "error": exc.message},
                extra,
            )
        except Exception:  # noqa: BLE001 - не роняем общий сервер
            self._write_json(
                writer,
                500,
                {"ok": False, "error": "Внутренняя ошибка сервера"},
            )
        await writer.drain()

    async def _handle_record(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
        method: str,
        headers: dict[str, str],
    ) -> None:
        """Рекорд Subway Runner: GET/POST /subway-runner/api/record."""
        if method in ("GET", "HEAD"):
            payload = json.dumps(
                {"best": read_best_score(self.record_path)},
                separators=(",", ":"),
            ).encode("utf-8")
            writer.write(
                http_response(
                    "200 OK",
                    payload,
                    "application/json; charset=utf-8",
                    include_body=method != "HEAD",
                )
            )
            await writer.drain()
            return
        if method != "POST":
            writer.write(
                http_response("405 Method Not Allowed", b"Method not allowed")
            )
            await writer.drain()
            return
        try:
            length = int(headers.get("content-length", "0") or "0")
        except ValueError:
            writer.write(http_response("400 Bad Request", b"Bad Content-Length"))
            await writer.drain()
            return
        if length < 0 or length > self.MAX_BODY:
            writer.write(http_response("413 Payload Too Large", b"Too large"))
            await writer.drain()
            return
        try:
            body = (
                await asyncio.wait_for(reader.readexactly(length), timeout=10)
                if length
                else b"{}"
            )
            payload = json.loads(body.decode("utf-8") or "{}")
            best = write_best_score(self.record_path, payload.get("best", 0))
        except (asyncio.IncompleteReadError, asyncio.TimeoutError):
            return
        except (ValueError, TypeError, AttributeError, UnicodeDecodeError, OSError):
            writer.write(
                http_response(
                    "400 Bad Request",
                    json.dumps({"error": "bad record"}).encode("utf-8"),
                    "application/json; charset=utf-8",
                )
            )
            await writer.drain()
            return
        response = json.dumps({"best": best}, separators=(",", ":")).encode("utf-8")
        writer.write(
            http_response("200 OK", response, "application/json; charset=utf-8")
        )
        await writer.drain()

    async def _handle_sea_battle(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
        method: str,
        target: str,
        headers: dict[str, str],
    ) -> None:
        if method not in ("GET", "HEAD", "POST"):
            writer.write(
                http_response("405 Method Not Allowed", b"Method not allowed")
            )
            await writer.drain()
            return
        length_header = headers.get("content-length", "0") or "0"
        try:
            length = int(length_header)
        except ValueError:
            writer.write(http_response("400 Bad Request", b"Bad Content-Length"))
            await writer.drain()
            return
        if length < 0 or length > self.MAX_BODY:
            writer.write(http_response("413 Payload Too Large", b"Too large"))
            await writer.drain()
            return
        if length:
            try:
                body = await asyncio.wait_for(reader.readexactly(length), timeout=10)
            except (asyncio.IncompleteReadError, asyncio.TimeoutError):
                return
        else:
            body = b""

        parsed = urlsplit(target)
        rest = parsed.path[len("/sea-battle"):] or "/"
        local_target = rest + (f"?{parsed.query}" if parsed.query else "")
        if self.sea_app is None:
            writer.write(http_response("503 Service Unavailable", b"Not ready"))
            await writer.drain()
            return

        status, content_type, payload = await asyncio.to_thread(
            self.sea_app.handle,
            method,
            local_target,
            headers,
            body,
        )
        if method == "HEAD":
            payload = b""
        try:
            phrase = HTTPStatus(status).phrase
        except ValueError:
            phrase = "OK"
        response_headers = [
            f"HTTP/1.1 {status} {phrase}",
            f"Content-Type: {content_type}",
            f"Content-Length: {len(payload)}",
            "Cache-Control: no-store",
            "X-Content-Type-Options: nosniff",
            "Connection: close",
        ]
        writer.write(
            ("\r\n".join(response_headers) + "\r\n\r\n").encode("latin-1")
            + payload
        )
        await writer.drain()

    async def handle_connection(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        try:
            head = await read_head(reader)
            if head is None:
                writer.write(http_response("400 Bad Request", b"Bad request"))
                await writer.drain()
                return
            method, target, headers, raw = head
            route = unquote(urlsplit(target).path)

            if route == "/health":
                payload = json.dumps(
                    {
                        "ok": True,
                        "games": sorted([*self.modules, *SOLO_GAMES]),
                    },
                    separators=(",", ":"),
                ).encode()
                writer.write(
                    http_response("200 OK", payload, "application/json; charset=utf-8")
                )
                await writer.drain()
                return
            if route == "/api/status":
                payload = json.dumps(
                    self.status(), ensure_ascii=False, separators=(",", ":")
                ).encode("utf-8")
                writer.write(
                    http_response("200 OK", payload, "application/json; charset=utf-8")
                )
                await writer.drain()
                return
            if route.startswith("/api/"):
                await self._handle_api(reader, writer, method, target, headers)
                return
            if route == "/favicon.ico":
                icon = STATIC / "favicon.ico"
                if icon.is_file():
                    writer.write(
                        http_response("200 OK", icon.read_bytes(), "image/x-icon")
                    )
                else:
                    writer.write(http_response("404 Not Found", b"Not found"))
                await writer.drain()
                return

            solo = route.split("/", 2)[1] if route.startswith("/") else ""
            if solo in SOLO_GAMES:
                if route == f"/{solo}":
                    writer.write(
                        http_response(
                            "301 Moved Permanently",
                            b"",
                            extra_headers={"Location": f"/{solo}/"},
                        )
                    )
                    await writer.drain()
                    return
                if route == "/subway-runner/api/record":
                    await self._handle_record(reader, writer, method, headers)
                    return
                if method not in ("GET", "HEAD"):
                    writer.write(
                        http_response("405 Method Not Allowed", b"Only GET is allowed")
                    )
                else:
                    writer.write(solo_static_response(solo, target, method))
                await writer.drain()
                return

            game = route.split("/", 2)[1] if route.startswith("/") else ""
            if game in GAMES:
                if route == f"/{game}":
                    writer.write(
                        http_response(
                            "301 Moved Permanently",
                            b"",
                            extra_headers={"Location": f"/{game}/"},
                        )
                    )
                    await writer.drain()
                    return
                if route == f"/{game}/" or route.startswith(f"/{game}/"):
                    if game == "sea-battle":
                        await self._handle_sea_battle(
                            reader, writer, method, target, headers
                        )
                        return
                    forwarded = asyncio.StreamReader()
                    forwarded.feed_data(raw)
                    relay = asyncio.create_task(pump(reader, forwarded))
                    try:
                        await self.hubs[game].handle_connection(forwarded, writer)
                    finally:
                        relay.cancel()
                        try:
                            await relay
                        except asyncio.CancelledError:
                            pass
                    return

            if method not in ("GET", "HEAD"):
                writer.write(
                    http_response("405 Method Not Allowed", b"Only GET is allowed")
                )
            else:
                writer.write(static_response(target, method))
            await writer.drain()
        except (ConnectionError, OSError, asyncio.CancelledError):
            pass
        finally:
            try:
                writer.close()
                await writer.wait_closed()
            except (ConnectionError, OSError):
                pass


# ----------------------------------------------------------------------
# Запуск
# ----------------------------------------------------------------------
def lan_addresses() -> list[str]:
    addresses: set[str] = set()
    try:
        for info in socket.getaddrinfo(
            socket.gethostname(), None, socket.AF_INET, socket.SOCK_STREAM
        ):
            ip = info[4][0]
            if ip and not ip.startswith("127."):
                addresses.add(ip)
    except OSError:
        pass
    return sorted(addresses)


async def run_server(host: str, port: int) -> None:
    gateway = Gateway()
    gateway.load()
    try:
        server = await asyncio.start_server(gateway.handle_connection, host, port)
    except OSError as exc:
        log(f"Не удалось открыть порт {port}: {exc}")
        log("Попробуйте другой порт: python3 server.py --port 8080")
        await gateway.stop()
        raise SystemExit(1) from exc

    actual_port = server.sockets[0].getsockname()[1] if server.sockets else port
    gateway.set_port(actual_port)
    addresses = lan_addresses()
    log("Игровой сервер запущен")
    log(f"Главная:     http://localhost:{actual_port}/")
    log(f"Змейка:      http://localhost:{actual_port}/snake/")
    log(f"Танчики:     http://localhost:{actual_port}/tanki/")
    log(f"Морской бой: http://localhost:{actual_port}/sea-battle/")
    log(f"Шахматы:     http://localhost:{actual_port}/chess/")
    for name, info in SOLO_GAMES.items():
        log(f"{info['title']}: http://localhost:{actual_port}/{name}/")
    loopback_only = host in ("localhost", "::1") or host.startswith("127.")
    if loopback_only:
        log("Внимание: сервер слушает только этот компьютер.")
        log("Другие устройства не смогут подключиться при --host 127.0.0.1.")
    else:
        for address in addresses:
            log(f"По сети:     http://{address}:{actual_port}/")
        if addresses:
            log(f"Проверка:    http://{addresses[0]}:{actual_port}/health")
        else:
            log("Локальный IP не определён. Узнайте его командой `hostname -I`.")
    log("Остановка: Ctrl+C")

    try:
        async with server:
            await server.serve_forever()
    except asyncio.CancelledError:
        pass
    finally:
        server.close()
        await server.wait_closed()
        await gateway.stop()


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Единый локальный сервер для сетевых и одиночных браузерных игр"
    )
    parser.add_argument("--host", default="0.0.0.0", help="адрес прослушивания")
    parser.add_argument("--port", type=int, default=27413, help="порт (по умолчанию 27413)")
    args = parser.parse_args()
    try:
        asyncio.run(run_server(args.host, args.port))
    except KeyboardInterrupt:
        print()


if __name__ == "__main__":
    main()
