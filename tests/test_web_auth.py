"""Tests for the web auth store + login limiter (no server/models needed).

Run: python -m unittest discover -s tests -v
"""

import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.web.auth import LoginLimiter, PostgresUserStore, UserStore, make_user_store  # noqa: E402


class TestUserStore(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.store = UserStore(Path(self._tmp.name) / "auth.db")
        self.store.ensure_user("owner", "correct horse", "owner")
        self.store.ensure_user("showcase", "demo-pass", "showcase")

    def tearDown(self):
        self._tmp.cleanup()

    def test_ensure_user_does_not_overwrite(self):
        created = self.store.ensure_user("owner", "something-else", "owner")
        self.assertFalse(created)
        self.assertIsNotNone(self.store.verify_login("owner", "correct horse"))
        self.assertIsNone(self.store.verify_login("owner", "something-else"))

    def test_verify_login_good_and_bad(self):
        user = self.store.verify_login("showcase", "demo-pass")
        self.assertIsNotNone(user)
        self.assertEqual(user.role, "showcase")
        self.assertIsNone(self.store.verify_login("showcase", "wrong"))
        self.assertIsNone(self.store.verify_login("nobody", "demo-pass"))

    def test_get_by_role_for_quick_login(self):
        owner = self.store.get_by_role("owner")
        showcase = self.store.get_by_role("showcase")
        self.assertIsNotNone(owner)
        self.assertEqual(owner.username, "owner")
        self.assertIsNotNone(showcase)
        self.assertEqual(showcase.username, "showcase")
        self.assertIsNone(self.store.get_by_role("no-such-role"))
        self.store.set_enabled("showcase", False)
        self.assertIsNone(self.store.get_by_role("showcase"))

    def test_make_user_store_backend_selection(self):
        # Selection only -- construction must not connect (checked lazily).
        self.assertIsInstance(
            make_user_store(Path(self._tmp.name) / "x.db", None), UserStore
        )
        pg_store = make_user_store(Path(self._tmp.name) / "x.db", "postgresql://fake")
        self.assertIsInstance(pg_store, PostgresUserStore)

    def test_disabled_user_cannot_login(self):
        self.store.set_enabled("showcase", False)
        self.assertIsNone(self.store.verify_login("showcase", "demo-pass"))

    def test_session_lifecycle_and_expiry(self):
        token = self.store.create_session("owner", days=1)
        user = self.store.user_for_token(token)
        self.assertIsNotNone(user)
        self.assertEqual(user.username, "owner")

        # Disabling the user kills existing sessions via set_enabled cascade:
        # expire the session manually and confirm it no longer resolves.
        token2 = self.store.create_session("owner", days=-1)
        self.assertIsNone(self.store.user_for_token(token2))

        self.store.delete_session(token)
        self.assertIsNone(self.store.user_for_token(token))
        self.assertIsNone(self.store.user_for_token(""))


class TestPostgresSessionCache(unittest.TestCase):
    def test_lookup_is_cached_until_logout(self):
        row = (datetime.now(timezone.utc) + timedelta(days=1), "owner", "owner", True)
        cur = mock.MagicMock()
        cur.__enter__.return_value = cur
        cur.fetchone.return_value = row
        conn = mock.MagicMock()
        conn.cursor.return_value = cur
        psycopg = mock.Mock()
        psycopg.connect.return_value = conn
        conn.__enter__.return_value = conn

        with mock.patch.dict(sys.modules, {"psycopg": psycopg}):
            store = PostgresUserStore("postgresql://fake")
            self.assertEqual(store.user_for_token("t").username, "owner")
            self.assertEqual(store.user_for_token("t").username, "owner")
            self.assertEqual(psycopg.connect.call_count, 1)

            store.delete_session("t")
            cur.fetchone.return_value = None
            self.assertIsNone(store.user_for_token("t"))


class TestLoginLimiter(unittest.TestCase):
    def test_lockout_after_max_attempts(self):
        limiter = LoginLimiter(max_attempts=3, window_s=60.0, lockout_s=30.0)
        now = time.monotonic()
        for _ in range(3):
            self.assertTrue(limiter.allowed("k", now=now))
            limiter.record_failure("k", now=now)
        self.assertFalse(limiter.allowed("k", now=now + 1))
        self.assertTrue(limiter.allowed("k", now=now + 31))

    def test_success_resets_failures(self):
        limiter = LoginLimiter(max_attempts=2, window_s=60.0, lockout_s=30.0)
        now = time.monotonic()
        limiter.record_failure("k", now=now)
        limiter.record_success("k")
        limiter.record_failure("k", now=now)
        self.assertTrue(limiter.allowed("k", now=now))

    def test_expired_entries_are_pruned(self):
        limiter = LoginLimiter(max_attempts=2, window_s=10.0, lockout_s=5.0)
        now = time.monotonic()
        limiter.record_failure("old", now=now)
        limiter.record_failure("old", now=now)
        self.assertEqual(len(limiter._failures), 1)
        limiter.allowed("new", now=now + 60)
        self.assertEqual(limiter._failures, {})
        self.assertEqual(limiter._locked_until, {})


if __name__ == "__main__":
    unittest.main(verbosity=2)
