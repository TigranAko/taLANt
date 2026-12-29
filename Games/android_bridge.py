#!/usr/bin/env python3
"""Python-бридж для Android-обёртки (Chaquopy).

Kotlin запускает сервер через Chaquopy и вызывает ``start``/``stop``/``status``.
Бридж задаёт пути к данным и статике в приватном хранилище приложения и
пробрасывает их в ``ServerController``.
"""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Any

import server as games_server

_controller: games_server.ServerController | None = None
_lock = threading.Lock()


def start(
    host: str = "0.0.0.0",
    port: int = 27413,
    data_dir: str | Path | None = None,
    static_root: str | Path | None = None,
    source_root: str | Path | None = None,
) -> dict[str, Any]:
    """Запускает сервер (или возвращает состояние уже запущенного)."""
    global _controller
    if data_dir:
        os.environ["GAMES_DATA_DIR"] = str(data_dir)
    if static_root:
        os.environ["GAMES_STATIC_ROOT"] = str(static_root)
    if source_root:
        os.environ["GAMES_SOURCE_ROOT"] = str(source_root)
    with _lock:
        if _controller is None or not _controller.status()["running"]:
            _controller = games_server.ServerController(
                host=host,
                port=int(port),
                data_dir=str(data_dir) if data_dir else None,
                static_root=str(static_root) if static_root else None,
                source_root=str(source_root) if source_root else None,
            )
            return _controller.start()
        return _controller.status()


def stop() -> None:
    """Останавливает сервер и освобождает игровые циклы."""
    global _controller
    with _lock:
        controller = _controller
        _controller = None
    if controller is not None:
        controller.stop()


def status() -> dict[str, Any]:
    """Возвращает состояние сервера и адреса для локальной сети."""
    with _lock:
        controller = _controller
    if controller is None:
        return {
            "ok": True,
            "running": False,
            "host": "0.0.0.0",
            "port": 27413,
            "url": "http://127.0.0.1:27413/",
            "local_url": "http://127.0.0.1:27413/",
            "addresses": games_server.lan_addresses(),
            "lan_urls": [],
            "error": None,
        }
    return controller.status()


def start_json(
    host: str = "0.0.0.0",
    port: int = 27413,
    data_dir: str | Path | None = None,
    static_root: str | Path | None = None,
    source_root: str | Path | None = None,
) -> str:
    """То же, что ``start``, но возвращает JSON-строку для Kotlin."""
    return json.dumps(
        start(
            host=host,
            port=port,
            data_dir=data_dir,
            static_root=static_root,
            source_root=source_root,
        ),
        ensure_ascii=False,
    )


def status_json() -> str:
    """Состояние сервера в виде JSON-строки для Kotlin."""
    return json.dumps(status(), ensure_ascii=False)
