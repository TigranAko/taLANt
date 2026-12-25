#!/usr/bin/env python3
"""Единая система аккаунтов, JWT и сохранения прогресса.

Только стандартная библиотека Python. Для паролей используется Argon2id через
системную библиотеку ``libargon2`` (ctypes), если она доступна; иначе —
автоматический запасной вариант на ``hashlib.scrypt``. Токены — обычные JWT
(HS256, RFC 7519), подписанные секретом сервера.
"""

from __future__ import annotations

import base64
import ctypes
import ctypes.util
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import time
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
DEFAULT_DATA_DIR = Path(os.environ.get("GAMES_DATA_DIR") or (HERE / "data"))

USERNAME_RE = re.compile(r"^[A-Za-zА-Яа-яЁё0-9_.-]{3,20}$")
GAMES = (
    "snake",
    "tanki",
    "chess",
    "sea-battle",
    "solitaire",
    "hill-climb",
    "subway-runner",
)
MIN_PASSWORD = 6
MAX_PASSWORD = 128
TOKEN_TTL_SECONDS = 30 * 24 * 3600
MAX_PROGRESS_BYTES = 60_000
JWT_ISSUER = "games-lan"


class AuthError(Exception):
    """Ошибка аутентификации/валидации с HTTP-статусом."""

    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status = status


# ----------------------------------------------------------------------
# Argon2id (libargon2 через ctypes) + запасной scrypt
# ----------------------------------------------------------------------
def _load_argon2() -> Any | None:
    for candidate in (ctypes.util.find_library("argon2"), "libargon2.so.1", "libargon2.so"):
        if not candidate:
            continue
        try:
            lib = ctypes.CDLL(candidate)
        except OSError:
            continue
        if not (
            hasattr(lib, "argon2id_hash_encoded")
            and hasattr(lib, "argon2id_verify")
            and hasattr(lib, "argon2_error_message")
        ):
            continue
        lib.argon2id_hash_encoded.argtypes = [
            ctypes.c_uint32,  # t_cost
            ctypes.c_uint32,  # m_cost (KiB)
            ctypes.c_uint32,  # parallelism
            ctypes.c_void_p,  # pwd
            ctypes.c_size_t,
            ctypes.c_void_p,  # salt
            ctypes.c_size_t,
            ctypes.c_size_t,  # hashlen
            ctypes.c_char_p,  # encoded
            ctypes.c_size_t,
        ]
        lib.argon2id_hash_encoded.restype = ctypes.c_int
        lib.argon2id_verify.argtypes = [
            ctypes.c_char_p,  # encoded
            ctypes.c_void_p,  # pwd
            ctypes.c_size_t,
        ]
        lib.argon2id_verify.restype = ctypes.c_int
        lib.argon2_error_message.argtypes = [ctypes.c_int]
        lib.argon2_error_message.restype = ctypes.c_char_p
        return lib
    return None


_ARGON2 = _load_argon2()
ARGON2_AVAILABLE = _ARGON2 is not None
_ARGON2_T_COST = 3
_ARGON2_M_COST = 65536  # 64 MiB
_ARGON2_PARALLELISM = 2
_ARGON2_HASH_LEN = 32


def _argon2_message(code: int) -> str:
    if _ARGON2 is None:
        return str(code)
    try:
        msg = _ARGON2.argon2_error_message(code)
        return msg.decode("utf-8", "replace") if msg else str(code)
    except Exception:  # noqa: BLE001
        return str(code)


def _argon2_hash(password: bytes) -> str:
    assert _ARGON2 is not None
    salt = secrets.token_bytes(16)
    out = ctypes.create_string_buffer(256)
    rc = _ARGON2.argon2id_hash_encoded(
        _ARGON2_T_COST,
        _ARGON2_M_COST,
        _ARGON2_PARALLELISM,
        password,
        len(password),
        salt,
        len(salt),
        _ARGON2_HASH_LEN,
        out,
        len(out),
    )
    if rc != 0:
        raise AuthError(f"Ошибка хеширования пароля: {_argon2_message(rc)}", 500)
    return out.value.decode("ascii")


def _argon2_verify(encoded: str, password: bytes) -> bool:
    assert _ARGON2 is not None
    try:
        rc = _ARGON2.argon2id_verify(
            encoded.encode("ascii"), password, len(password)
        )
    except Exception:  # noqa: BLE001
        return False
    return rc == 0


def _scrypt_hash(password: bytes) -> str:
    salt = secrets.token_bytes(16)
    n, r, p = 16384, 8, 1
    dk = hashlib.scrypt(password, salt=salt, n=n, r=r, p=p, dklen=32, maxmem=64 * 1024 * 1024)
    return "scrypt${}${}${}${}${}".format(
        n,
        r,
        p,
        base64.b64encode(salt).decode("ascii"),
        base64.b64encode(dk).decode("ascii"),
    )


def _scrypt_verify(encoded: str, password: bytes) -> bool:
    try:
        parts = encoded.split("$")
        if len(parts) != 6 or parts[0] != "scrypt":
            return False
        n, r, p = int(parts[1]), int(parts[2]), int(parts[3])
        if n < 1024 or n > 1 << 20 or r < 1 or r > 64 or p < 1 or p > 16:
            return False
        salt = base64.b64decode(parts[4])
        expected = base64.b64decode(parts[5])
        dk = hashlib.scrypt(
            password, salt=salt, n=n, r=r, p=p, dklen=len(expected), maxmem=128 * 1024 * 1024
        )
        return hmac.compare_digest(dk, expected)
    except Exception:  # noqa: BLE001
        return False


def hash_password(password: str) -> str:
    if not isinstance(password, str):
        raise AuthError("Пароль должен быть строкой", 400)
    raw = password.encode("utf-8")
    if _ARGON2 is not None:
        return _argon2_hash(raw)
    return _scrypt_hash(raw)


def verify_password(encoded: str, password: str) -> bool:
    if not isinstance(encoded, str) or not isinstance(password, str):
        return False
    raw = password.encode("utf-8")
    if encoded.startswith("$argon2id$"):
        return _ARGON2 is not None and _argon2_verify(encoded, raw)
    if encoded.startswith("scrypt$"):
        return _scrypt_verify(encoded, raw)
    return False


def password_scheme(encoded: str) -> str:
    if encoded.startswith("$argon2id$"):
        return "argon2id"
    if encoded.startswith("scrypt$"):
        return "scrypt"
    return "unknown"


_DUMMY_HASH: str | None = None


def _dummy_hash() -> str:
    global _DUMMY_HASH
    if _DUMMY_HASH is None:
        _DUMMY_HASH = hash_password("dummy-password-for-timing")
    return _DUMMY_HASH


# ----------------------------------------------------------------------
# JWT HS256 (без сторонних библиотек)
# ----------------------------------------------------------------------
def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(text: str) -> bytes:
    if not isinstance(text, str) or not text:
        raise ValueError("empty")
    pad = "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode(text + pad)


def issue_token(
    user: dict[str, Any],
    secret: bytes,
    ttl: int = TOKEN_TTL_SECONDS,
    now: int | None = None,
) -> str:
    issued = int(time.time() if now is None else now)
    header = {"alg": "HS256", "typ": "JWT"}
    payload = {
        "iss": JWT_ISSUER,
        "sub": str(user["id"]),
        "username": user["username"],
        "iat": issued,
        "exp": issued + int(ttl),
        "jti": secrets.token_hex(8),
    }
    head_b64 = _b64url_encode(
        json.dumps(header, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    )
    body_b64 = _b64url_encode(
        json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    )
    signing_input = f"{head_b64}.{body_b64}".encode("ascii")
    signature = hmac.new(secret, signing_input, hashlib.sha256).digest()
    return f"{head_b64}.{body_b64}.{_b64url_encode(signature)}"


def verify_token(token: str, secret: bytes, now: int | None = None) -> dict[str, Any]:
    if not isinstance(token, str) or token.count(".") != 2:
        raise AuthError("Недействительный токен", 401)
    head_b64, body_b64, sig_b64 = token.split(".")
    try:
        signing_input = f"{head_b64}.{body_b64}".encode("ascii")
        signature = _b64url_decode(sig_b64)
        expected = hmac.new(secret, signing_input, hashlib.sha256).digest()
        if not hmac.compare_digest(signature, expected):
            raise AuthError("Недействительная подпись токена", 401)
        header = json.loads(_b64url_decode(head_b64).decode("utf-8"))
        payload = json.loads(_b64url_decode(body_b64).decode("utf-8"))
    except AuthError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise AuthError("Недействительный токен", 401) from exc
    if not isinstance(header, dict) or header.get("alg") != "HS256" or header.get("typ") != "JWT":
        raise AuthError("Неподдерживаемый токен", 401)
    if not isinstance(payload, dict):
        raise AuthError("Недействительный токен", 401)
    if payload.get("iss") != JWT_ISSUER:
        raise AuthError("Недействительный токен", 401)
    exp = payload.get("exp")
    if not isinstance(exp, int) or exp <= int(time.time() if now is None else now):
        raise AuthError("Сессия истекла, войдите снова", 401)
    sub = payload.get("sub")
    username = payload.get("username")
    if not isinstance(sub, str) or not sub.isdigit() or not isinstance(username, str):
        raise AuthError("Недействительный токен", 401)
    return payload


# ----------------------------------------------------------------------
# Хранилище пользователей и прогресса
# ----------------------------------------------------------------------
def _validate_username(raw: Any) -> str:
    if not isinstance(raw, str):
        raise AuthError("Введите логин", 400)
    username = raw.strip()
    if not USERNAME_RE.match(username):
        raise AuthError(
            "Логин: 3–20 символов — буквы, цифры, точка, дефис или подчёркивание",
            400,
        )
    return username


def _validate_password(raw: Any) -> str:
    if not isinstance(raw, str):
        raise AuthError("Введите пароль", 400)
    if len(raw) < MIN_PASSWORD:
        raise AuthError(f"Пароль должен быть не короче {MIN_PASSWORD} символов", 400)
    if len(raw) > MAX_PASSWORD:
        raise AuthError(f"Пароль слишком длинный (максимум {MAX_PASSWORD})", 400)
    return raw


def _public_user(row: sqlite3.Row | dict[str, Any]) -> dict[str, Any]:
    return {
        "id": int(row["id"]),
        "username": row["username"],
        "createdAt": int(row["created_at"]) * 1000,
    }


class Accounts:
    """SQLite-хранилище аккаунтов и прогресса + выпуск/проверка JWT."""

    def __init__(
        self,
        data_dir: Path | str | None = None,
        secret: bytes | str | None = None,
    ) -> None:
        self.data_dir = Path(data_dir) if data_dir else DEFAULT_DATA_DIR
        self.data_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        try:
            self.data_dir.chmod(0o700)
        except OSError:
            pass
        self.db_path = self.data_dir / "accounts.sqlite3"
        env_secret = os.environ.get("GAMES_JWT_SECRET")
        if secret is not None:
            self.secret = secret.encode("utf-8") if isinstance(secret, str) else bytes(secret)
        elif env_secret:
            self.secret = env_secret.encode("utf-8")
        else:
            self.secret = self._load_or_create_secret()
        self._init_db()

    def _load_or_create_secret(self) -> bytes:
        path = self.data_dir / "jwt_secret.key"
        try:
            data = path.read_bytes().strip()
            if len(data) >= 32:
                return data
        except OSError:
            pass
        value = secrets.token_bytes(48)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        try:
            os.write(fd, value)
        finally:
            os.close(fd)
        try:
            path.chmod(0o600)
        except OSError:
            pass
        return value

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=8.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA busy_timeout = 8000")
        return conn

    def _init_db(self) -> None:
        conn = self._connect()
        try:
            conn.execute("PRAGMA journal_mode = WAL")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS users (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    username TEXT NOT NULL,
                    username_norm TEXT NOT NULL UNIQUE,
                    password_hash TEXT NOT NULL,
                    created_at INTEGER NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS progress (
                    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    game TEXT NOT NULL,
                    data TEXT NOT NULL,
                    updated_at INTEGER NOT NULL,
                    PRIMARY KEY (user_id, game)
                )
                """
            )
            conn.commit()
        finally:
            conn.close()
        try:
            self.db_path.chmod(0o600)
        except OSError:
            pass

    # ----------------------------- пользователи -----------------------------
    def register(self, username: Any, password: Any) -> dict[str, Any]:
        clean = _validate_username(username)
        pwd = _validate_password(password)
        norm = clean.casefold()
        conn = self._connect()
        try:
            existing = conn.execute(
                "SELECT 1 FROM users WHERE username_norm = ?", (norm,)
            ).fetchone()
            if existing is not None:
                raise AuthError("Этот логин уже занят", 409)
            encoded = hash_password(pwd)
            created = int(time.time())
            try:
                cur = conn.execute(
                    "INSERT INTO users (username, username_norm, password_hash, created_at) VALUES (?, ?, ?, ?)",
                    (clean, norm, encoded, created),
                )
                conn.commit()
            except sqlite3.IntegrityError as exc:
                raise AuthError("Этот логин уже занят", 409) from exc
            return {"id": int(cur.lastrowid), "username": clean, "createdAt": created * 1000}
        finally:
            conn.close()

    def login(self, username: Any, password: Any) -> dict[str, Any]:
        if not isinstance(username, str) or not isinstance(password, str):
            raise AuthError("Введите логин и пароль", 400)
        clean = username.strip()
        if not clean or not password:
            raise AuthError("Введите логин и пароль", 400)
        if len(password) > MAX_PASSWORD:
            raise AuthError("Неверный логин или пароль", 401)
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT id, username, password_hash, created_at FROM users WHERE username_norm = ?",
                (clean.casefold(),),
            ).fetchone()
        finally:
            conn.close()
        if row is None:
            # Постоянное по времени сравнение, чтобы не раскрывать существование логина.
            verify_password(_dummy_hash(), password)
            raise AuthError("Неверный логин или пароль", 401)
        if not verify_password(row["password_hash"], password):
            raise AuthError("Неверный логин или пароль", 401)
        return _public_user(row)

    def get_user(self, user_id: int) -> dict[str, Any] | None:
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT id, username, created_at FROM users WHERE id = ?", (int(user_id),)
            ).fetchone()
            return _public_user(row) if row is not None else None
        finally:
            conn.close()

    def issue_token(self, user: dict[str, Any], ttl: int = TOKEN_TTL_SECONDS) -> str:
        return issue_token(user, self.secret, ttl=ttl)

    def user_from_token(self, token: Any) -> dict[str, Any] | None:
        if not isinstance(token, str) or not token:
            return None
        try:
            payload = verify_token(token, self.secret)
        except AuthError:
            return None
        try:
            user = self.get_user(int(payload["sub"]))
        except (KeyError, ValueError, TypeError):
            return None
        if user is None or user["username"] != payload.get("username"):
            return None
        return user

    def authenticate(self, token: Any) -> dict[str, Any]:
        if not isinstance(token, str) or not token:
            raise AuthError("Требуется вход в аккаунт", 401)
        try:
            payload = verify_token(token, self.secret)
        except AuthError as exc:
            raise AuthError(str(exc.message), 401) from exc
        try:
            user = self.get_user(int(payload["sub"]))
        except (KeyError, ValueError, TypeError):
            user = None
        if user is None or user["username"] != payload.get("username"):
            raise AuthError("Аккаунт не найден, войдите снова", 401)
        return user

    # ------------------------------- прогресс -------------------------------
    @staticmethod
    def _validate_game(game: Any) -> str:
        if not isinstance(game, str) or game not in GAMES:
            raise AuthError("Неизвестная игра", 404)
        return game

    def get_progress(self, user_id: int, game: Any) -> dict[str, Any]:
        slug = self._validate_game(game)
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT data, updated_at FROM progress WHERE user_id = ? AND game = ?",
                (int(user_id), slug),
            ).fetchone()
        finally:
            conn.close()
        if row is None:
            return {"game": slug, "data": None, "updatedAt": 0}
        try:
            data = json.loads(row["data"])
        except ValueError:
            data = None
        return {"game": slug, "data": data, "updatedAt": int(row["updated_at"])}

    def save_progress(self, user_id: int, game: Any, data: Any) -> dict[str, Any]:
        slug = self._validate_game(game)
        if not isinstance(data, dict):
            raise AuthError("Прогресс должен быть JSON-объектом", 400)
        try:
            encoded = json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
        except (TypeError, ValueError) as exc:
            raise AuthError("Некорректные данные прогресса", 400) from exc
        if len(encoded.encode("utf-8")) > MAX_PROGRESS_BYTES:
            raise AuthError("Слишком большой объём прогресса", 413)
        updated = int(time.time() * 1000)
        conn = self._connect()
        try:
            conn.execute(
                """
                INSERT INTO progress (user_id, game, data, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(user_id, game) DO UPDATE SET
                    data = excluded.data,
                    updated_at = excluded.updated_at
                """,
                (int(user_id), slug, encoded, updated),
            )
            conn.commit()
        finally:
            conn.close()
        return {"game": slug, "updatedAt": updated}

    def list_progress(self, user_id: int) -> list[dict[str, Any]]:
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT game, updated_at FROM progress WHERE user_id = ? ORDER BY game",
                (int(user_id),),
            ).fetchall()
        finally:
            conn.close()
        return [{"game": r["game"], "updatedAt": int(r["updated_at"])} for r in rows]

    def user_count(self) -> int:
        conn = self._connect()
        try:
            row = conn.execute("SELECT COUNT(*) AS n FROM users").fetchone()
            return int(row["n"]) if row else 0
        finally:
            conn.close()

    def close(self) -> None:
        """Соединения открываются на операцию, закрывать нечего."""
        return None
