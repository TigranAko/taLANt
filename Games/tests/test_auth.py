"""Тесты аккаунтов, JWT и прогресса (без сети и сторонних библиотек)."""

from __future__ import annotations

import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import auth  # noqa: E402


class PasswordTests(unittest.TestCase):
    def test_hash_and_verify(self) -> None:
        encoded = auth.hash_password("секретный-пароль")
        self.assertIn(auth.password_scheme(encoded), ("argon2id", "scrypt"))
        self.assertTrue(auth.verify_password(encoded, "секретный-пароль"))
        self.assertFalse(auth.verify_password(encoded, "другой-пароль"))
        self.assertNotIn("секретный-пароль", encoded)

    def test_same_password_has_different_salts(self) -> None:
        first = auth.hash_password("password-123")
        second = auth.hash_password("password-123")
        self.assertNotEqual(first, second)
        self.assertTrue(auth.verify_password(first, "password-123"))
        self.assertTrue(auth.verify_password(second, "password-123"))

    def test_bad_hash_or_types(self) -> None:
        self.assertFalse(auth.verify_password("", "password-123"))
        self.assertFalse(auth.verify_password("bcrypt$abc", "password-123"))
        self.assertFalse(auth.verify_password(None, "password-123"))  # type: ignore[arg-type]
        with self.assertRaises(auth.AuthError):
            auth.hash_password(None)  # type: ignore[arg-type]


class TokenTests(unittest.TestCase):
    def setUp(self) -> None:
        self.secret = b"test-secret-" + b"x" * 32
        self.user = {"id": 7, "username": "Ара"}

    def test_issue_and_verify(self) -> None:
        token = auth.issue_token(self.user, self.secret, now=1000, ttl=60)
        payload = auth.verify_token(token, self.secret, now=1010)
        self.assertEqual(payload["sub"], "7")
        self.assertEqual(payload["username"], "Ара")
        self.assertEqual(payload["iss"], auth.JWT_ISSUER)

    def test_expired_token_rejected(self) -> None:
        token = auth.issue_token(self.user, self.secret, now=1000, ttl=10)
        with self.assertRaises(auth.AuthError) as ctx:
            auth.verify_token(token, self.secret, now=1011)
        self.assertEqual(ctx.exception.status, 401)

    def test_tampered_token_rejected(self) -> None:
        token = auth.issue_token(self.user, self.secret, now=1000)
        head, body, sig = token.split(".")
        tampered = f"{head}.{body}.{sig[:-2]}zz"
        with self.assertRaises(auth.AuthError):
            auth.verify_token(tampered, self.secret, now=1001)
        with self.assertRaises(auth.AuthError):
            auth.verify_token(token, b"another-secret-" + b"y" * 32, now=1001)

    def test_malformed_token_rejected(self) -> None:
        for bad in ("", "abc", "a.b", "a.b.c.d", None, 123):
            with self.subTest(token=bad):
                with self.assertRaises(auth.AuthError):
                    auth.verify_token(bad, self.secret, now=1001)  # type: ignore[arg-type]


class AccountsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.accounts = auth.Accounts(data_dir=self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_register_and_login(self) -> None:
        user = self.accounts.register("Ара", "secret1")
        self.assertEqual(user["username"], "Ара")
        self.assertGreater(user["id"], 0)
        self.assertGreater(user["createdAt"], 0)

        logged = self.accounts.login("ара", "secret1")
        self.assertEqual(logged["id"], user["id"])
        self.assertEqual(logged["username"], "Ара")
        token = self.accounts.issue_token(logged)
        self.assertEqual(self.accounts.authenticate(token)["id"], user["id"])
        self.assertEqual(self.accounts.user_from_token(token)["username"], "Ара")

    def test_duplicate_login_rejected_case_insensitive(self) -> None:
        self.accounts.register("Player.One", "secret1")
        with self.assertRaises(auth.AuthError) as ctx:
            self.accounts.register("player.one", "secret2")
        self.assertEqual(ctx.exception.status, 409)

    def test_validation_errors(self) -> None:
        cases = (
            ("ab", "secret1", 400),
            ("a" * 21, "secret1", 400),
            ("bad name", "secret1", 400),
            ("Имя!", "secret1", 400),
            ("valid", "12345", 400),
            ("valid", "x" * 129, 400),
            (None, "secret1", 400),
            ("valid", None, 400),
        )
        for username, password, status in cases:
            with self.subTest(username=username, password=password):
                with self.assertRaises(auth.AuthError) as ctx:
                    self.accounts.register(username, password)
                self.assertEqual(ctx.exception.status, status)

    def test_wrong_password_and_unknown_user(self) -> None:
        self.accounts.register("Ара", "secret1")
        for username, password in (("Ара", "wrong12"), ("Нет", "secret1")):
            with self.subTest(username=username):
                with self.assertRaises(auth.AuthError) as ctx:
                    self.accounts.login(username, password)
                self.assertEqual(ctx.exception.status, 401)

    def test_token_survives_reopen_and_honours_expiry(self) -> None:
        user = self.accounts.register("Ара", "secret1")
        token = self.accounts.issue_token(user, ttl=5)
        reopened = auth.Accounts(data_dir=self.tmp.name)
        self.assertEqual(reopened.authenticate(token)["username"], "Ара")
        time.sleep(5.05)
        with self.assertRaises(auth.AuthError):
            reopened.authenticate(token)

    def test_authenticate_rejects_bad_token(self) -> None:
        for bad in (None, "", "nope", 42):
            with self.subTest(token=bad):
                with self.assertRaises(auth.AuthError) as ctx:
                    self.accounts.authenticate(bad)
                self.assertEqual(ctx.exception.status, 401)
                self.assertIsNone(self.accounts.user_from_token(bad))

    def test_token_of_deleted_user_rejected(self) -> None:
        user = self.accounts.register("Ара", "secret1")
        token = self.accounts.issue_token(user)
        conn = self.accounts._connect()
        try:
            conn.execute("DELETE FROM users WHERE id = ?", (user["id"],))
            conn.commit()
        finally:
            conn.close()
        self.assertIsNone(self.accounts.user_from_token(token))
        with self.assertRaises(auth.AuthError):
            self.accounts.authenticate(token)

    def test_progress_save_get_list_isolated(self) -> None:
        first = self.accounts.register("Первый", "secret1")
        second = self.accounts.register("Второй", "secret2")

        empty = self.accounts.get_progress(first["id"], "solitaire")
        self.assertEqual(empty, {"game": "solitaire", "data": None, "updatedAt": 0})

        saved = self.accounts.save_progress(
            first["id"], "solitaire", {"v": 1, "values": {"k": "v"}}
        )
        self.assertEqual(saved["game"], "solitaire")
        self.assertGreater(saved["updatedAt"], 0)
        loaded = self.accounts.get_progress(first["id"], "solitaire")
        self.assertEqual(loaded["data"], {"v": 1, "values": {"k": "v"}})
        self.assertEqual(self.accounts.list_progress(first["id"]),
                         [{"game": "solitaire", "updatedAt": saved["updatedAt"]}])
        self.assertEqual(self.accounts.list_progress(second["id"]), [])
        self.assertIsNone(self.accounts.get_progress(second["id"], "solitaire")["data"])

        # Повторное сохранение перезаписывает значение.
        self.accounts.save_progress(first["id"], "solitaire", {"v": 1, "values": {}})
        self.assertEqual(
            self.accounts.get_progress(first["id"], "solitaire")["data"],
            {"v": 1, "values": {}},
        )

    def test_progress_validation(self) -> None:
        user = self.accounts.register("Ара", "secret1")
        with self.assertRaises(auth.AuthError) as ctx:
            self.accounts.save_progress(user["id"], "unknown", {})
        self.assertEqual(ctx.exception.status, 404)
        with self.assertRaises(auth.AuthError) as ctx:
            self.accounts.save_progress(user["id"], "snake", ["not", "object"])
        self.assertEqual(ctx.exception.status, 400)
        with self.assertRaises(auth.AuthError) as ctx:
            self.accounts.save_progress(
                user["id"], "snake", {"big": "x" * (auth.MAX_PROGRESS_BYTES + 10)}
            )
        self.assertEqual(ctx.exception.status, 413)
        with self.assertRaises(auth.AuthError):
            self.accounts.get_progress(user["id"], "bad-game")

    def test_all_games_allowed(self) -> None:
        user = self.accounts.register("Ара", "secret1")
        self.assertEqual(
            set(auth.GAMES),
            {
                "snake", "tanki", "chess", "sea-battle",
                "solitaire", "hill-climb", "subway-runner",
            },
        )
        for game in auth.GAMES:
            result = self.accounts.save_progress(user["id"], game, {"game": game})
            self.assertEqual(result["game"], game)


if __name__ == "__main__":
    unittest.main()
