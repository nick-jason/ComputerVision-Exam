"""Two-account auth for the hosted web version.

Only two seeded users exist (``owner`` and ``showcase``) -- there is no public
registration. Passwords are hashed with PBKDF2-HMAC-SHA256 (stdlib, no extra
dependency); sessions are opaque tokens whose SHA-256 hash is stored in
SQLite alongside an expiry. This module has no FastAPI/OpenCV imports so it
stays unit-testable on its own.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import sqlite3
import threading
import time
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

_ITERATIONS = 600_000
_SALT_BYTES = 16
_SESSION_CACHE_S = 30.0


@dataclass(slots=True)
class User:
    username: str
    role: str  # "owner" | "showcase"
    enabled: bool = True


def hash_password(password: str) -> str:
    salt = os.urandom(_SALT_BYTES)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, _ITERATIONS)
    return f"pbkdf2_sha256${_ITERATIONS}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, iterations, salt_hex, hash_hex = stored.split("$", 3)
        if scheme != "pbkdf2_sha256":
            return False
        digest = hashlib.pbkdf2_hmac(
            "sha256",
            password.encode("utf-8"),
            bytes.fromhex(salt_hex),
            int(iterations),
        )
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(digest.hex(), hash_hex)


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


class UserStore:
    """SQLite-backed users + sessions (single-process server is fine)."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS users (
                    username TEXT PRIMARY KEY,
                    password_hash TEXT NOT NULL,
                    role TEXT NOT NULL,
                    enabled INTEGER NOT NULL DEFAULT 1,
                    created_at REAL NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS sessions (
                    token_hash TEXT PRIMARY KEY,
                    username TEXT NOT NULL,
                    expires_at REAL NOT NULL
                )
                """
            )

    @contextmanager
    def _connect(self):
        # NOTE: `with sqlite3.connect(...)` alone only commits/rolls back --
        # it does not close the connection (file stays locked on Windows).
        # This helper wraps the transaction and always closes.
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    # --------------------------------------------------------------- users

    def ensure_user(self, username: str, password: str, role: str) -> bool:
        """Create the user if absent. Returns True when created.

        Existing users are never overwritten, so changing the password later
        means deleting the row / using an admin reset, not just editing .env.
        """
        with self._lock, self._connect() as conn:
            exists = conn.execute(
                "SELECT 1 FROM users WHERE username = ?", (username,)
            ).fetchone()
            if exists is not None:
                return False
            conn.execute(
                "INSERT INTO users (username, password_hash, role, enabled, created_at) "
                "VALUES (?, ?, ?, 1, ?)",
                (username, hash_password(password), role, time.time()),
            )
            return True

    def set_enabled(self, username: str, enabled: bool) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                "UPDATE users SET enabled = ? WHERE username = ?",
                (1 if enabled else 0, username),
            )
            if not enabled:
                conn.execute("DELETE FROM sessions WHERE username = ?", (username,))

    def get_user(self, username: str) -> Optional[User]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT username, role, enabled FROM users WHERE username = ?",
                (username,),
            ).fetchone()
            data = (row["username"], row["role"], bool(row["enabled"])) if row else None
        if data is None:
            return None
        return User(data[0], data[1], data[2])

    def get_by_role(self, role: str) -> Optional[User]:
        """First enabled user with this role (used by gated quick-login)."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT username, role, enabled FROM users "
                "WHERE role = ? AND enabled = 1 ORDER BY created_at ASC LIMIT 1",
                (role,),
            ).fetchone()
            data = (row["username"], row["role"], bool(row["enabled"])) if row else None
        if data is None:
            return None
        return User(data[0], data[1], data[2])

    def verify_login(self, username: str, password: str) -> Optional[User]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT username, password_hash, role, enabled FROM users WHERE username = ?",
                (username,),
            ).fetchone()
            data = (
                (row["username"], row["password_hash"], row["role"], bool(row["enabled"]))
                if row
                else None
            )
        if data is None or not data[3]:
            return None
        if not verify_password(password, data[1]):
            return None
        return User(data[0], data[2], True)

    # ------------------------------------------------------------ sessions

    def create_session(self, username: str, days: float = 7.0) -> str:
        token = secrets.token_urlsafe(32)
        expires_at = time.time() + float(days) * 86400.0
        with self._lock, self._connect() as conn:
            conn.execute(
                "INSERT INTO sessions (token_hash, username, expires_at) VALUES (?, ?, ?)",
                (_token_hash(token), username, expires_at),
            )
        return token

    def user_for_token(self, token: str) -> Optional[User]:
        if not token:
            return None
        now = time.time()
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT username, expires_at FROM sessions WHERE token_hash = ?",
                (_token_hash(token),),
            ).fetchone()
            if row is None:
                return None
            if row["expires_at"] <= now:
                conn.execute(
                    "DELETE FROM sessions WHERE token_hash = ?", (_token_hash(token),)
                )
                return None
            username = row["username"]
        return self.get_user(username)

    def delete_session(self, token: str) -> None:
        if not token:
            return
        with self._lock, self._connect() as conn:
            conn.execute(
                "DELETE FROM sessions WHERE token_hash = ?", (_token_hash(token),)
            )


class PostgresUserStore:
    """Supabase/Postgres-backed twin of UserStore (same public interface).

    Tables are created if absent (see supabase/schema.sql for the canonical
    version including RLS). Connections are opened per operation -- fine at
    this scale (a handful of logins/session checks) and safe across threads.
    `psycopg` is imported lazily so SQLite-only runs/tests don't need it.
    """

    def __init__(self, database_url: str) -> None:
        if not database_url:
            raise ValueError("database_url is required for PostgresUserStore")
        self._dsn = database_url
        self._lock = threading.Lock()
        self._schema_ready = False
        # token hash -> (cached until, user). Saves a TLS connection per request.
        # shortcut: single process only, and a change made directly in the
        # database takes up to _SESSION_CACHE_S to apply.
        self._sessions: dict[str, tuple[float, User]] = {}
        self._revocations = 0

    def _forget_sessions(self) -> None:
        self._revocations += 1
        self._sessions.clear()

    @contextmanager
    def _connection(self):
        try:
            import psycopg
        except ImportError as exc:
            raise RuntimeError(
                "psycopg is required for the Postgres user store; "
                "run: python -m pip install -r requirements-web.txt"
            ) from exc
        with closing(psycopg.connect(self._dsn)) as conn:
            with conn:
                yield conn

    def _ensure_schema(self, conn) -> None:
        if self._schema_ready:
            return
        with conn.cursor() as cur:
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS users (
                    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
                    username text NOT NULL UNIQUE,
                    password_hash text NOT NULL,
                    role text NOT NULL CHECK (role IN ('owner', 'showcase')),
                    enabled boolean NOT NULL DEFAULT true,
                    created_at timestamptz NOT NULL DEFAULT now()
                )
                """
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS sessions (
                    token_hash text PRIMARY KEY,
                    user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    expires_at timestamptz NOT NULL,
                    created_at timestamptz NOT NULL DEFAULT now()
                )
                """
            )
        self._schema_ready = True

    # --------------------------------------------------------------- users

    def ensure_user(self, username: str, password: str, role: str) -> bool:
        password_hash = hash_password(password)
        with self._lock, self._connection() as conn:
            self._ensure_schema(conn)
            with conn.cursor() as cur:
                cur.execute(
                    "INSERT INTO users (username, password_hash, role, enabled) "
                    "VALUES (%s, %s, %s, true) ON CONFLICT (username) DO NOTHING "
                    "RETURNING username",
                    (username, password_hash, role),
                )
                return cur.fetchone() is not None

    def set_enabled(self, username: str, enabled: bool) -> None:
        with self._lock, self._connection() as conn:
            self._ensure_schema(conn)
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE users SET enabled = %s WHERE username = %s",
                    (bool(enabled), username),
                )
                if not enabled:
                    cur.execute(
                        "DELETE FROM sessions WHERE user_id = "
                        "(SELECT id FROM users WHERE username = %s)",
                        (username,),
                    )
        self._forget_sessions()

    def get_user(self, username: str) -> Optional[User]:
        with self._connection() as conn:
            self._ensure_schema(conn)
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT username, role, enabled FROM users WHERE username = %s",
                    (username,),
                )
                row = cur.fetchone()
                data = (row[0], row[1], bool(row[2])) if row else None
        if data is None:
            return None
        return User(data[0], data[1], data[2])

    def get_by_role(self, role: str) -> Optional[User]:
        with self._connection() as conn:
            self._ensure_schema(conn)
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT username, role, enabled FROM users "
                    "WHERE role = %s AND enabled ORDER BY created_at ASC LIMIT 1",
                    (role,),
                )
                row = cur.fetchone()
                data = (row[0], row[1], bool(row[2])) if row else None
        if data is None:
            return None
        return User(data[0], data[1], data[2])

    def verify_login(self, username: str, password: str) -> Optional[User]:
        with self._connection() as conn:
            self._ensure_schema(conn)
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT username, password_hash, role, enabled "
                    "FROM users WHERE username = %s",
                    (username,),
                )
                row = cur.fetchone()
                data = (row[0], row[1], row[2], bool(row[3])) if row else None
        if data is None or not data[3]:
            return None
        if not verify_password(password, data[1]):
            return None
        return User(data[0], data[2], True)

    # ------------------------------------------------------------ sessions

    def create_session(self, username: str, days: float = 7.0) -> str:
        token = secrets.token_urlsafe(32)
        expires_at = datetime.now(timezone.utc) + timedelta(days=float(days))
        with self._lock, self._connection() as conn:
            self._ensure_schema(conn)
            with conn.cursor() as cur:
                cur.execute("SELECT id FROM users WHERE username = %s", (username,))
                row = cur.fetchone()
                if row is None:
                    raise ValueError(f"unknown user: {username}")
                cur.execute(
                    "INSERT INTO sessions (token_hash, user_id, expires_at) "
                    "VALUES (%s, %s, %s)",
                    (_token_hash(token), row[0], expires_at),
                )
        return token

    def user_for_token(self, token: str) -> Optional[User]:
        if not token:
            return None
        now = datetime.now(timezone.utc)
        key = _token_hash(token)
        cached = self._sessions.get(key)
        if cached is not None and time.monotonic() < cached[0]:
            return cached[1]
        revocations = self._revocations
        with self._connection() as conn:
            self._ensure_schema(conn)
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT s.expires_at, u.username, u.role, u.enabled "
                    "FROM sessions s JOIN users u ON u.id = s.user_id "
                    "WHERE s.token_hash = %s",
                    (_token_hash(token),),
                )
                row = cur.fetchone()
                if row is None:
                    return None
                expires_at, username, role, enabled = row[0], row[1], row[2], bool(row[3])
                if expires_at <= now:
                    cur.execute(
                        "DELETE FROM sessions WHERE token_hash = %s",
                        (_token_hash(token),),
                    )
                    return None
        user = User(username, role, enabled)
        # Skip caching if a logout/disable happened while we were reading.
        if revocations == self._revocations:
            ttl = min(_SESSION_CACHE_S, (expires_at - now).total_seconds())
            self._sessions[key] = (time.monotonic() + ttl, user)
        return user

    def delete_session(self, token: str) -> None:
        if not token:
            return
        with self._lock, self._connection() as conn:
            self._ensure_schema(conn)
            with conn.cursor() as cur:
                cur.execute(
                    "DELETE FROM sessions WHERE token_hash = %s", (_token_hash(token),)
                )
        self._forget_sessions()


def make_user_store(sqlite_path, database_url: Optional[str] = None):
    """Postgres when a database URL is configured, else the SQLite store."""
    if database_url:
        return PostgresUserStore(database_url)
    return UserStore(sqlite_path)


class LoginLimiter:
    """Per-key failed-login throttling (in-memory; single server process)."""

    def __init__(
        self,
        max_attempts: int = 5,
        window_s: float = 60.0,
        lockout_s: float = 60.0,
    ) -> None:
        self.max_attempts = int(max_attempts)
        self.window_s = float(window_s)
        self.lockout_s = float(lockout_s)
        self._failures: dict[str, list[float]] = {}
        self._locked_until: dict[str, float] = {}
        self._lock = threading.Lock()

    def _prune(self, now: float) -> None:
        """Drop expired entries so the table cannot grow forever."""
        cutoff = now - self.window_s
        for key in [k for k, stamps in self._failures.items() if not stamps or stamps[-1] < cutoff]:
            del self._failures[key]
        for key in [k for k, until in self._locked_until.items() if until < now]:
            del self._locked_until[key]

    def allowed(self, key: str, now: Optional[float] = None) -> bool:
        ts = time.monotonic() if now is None else float(now)
        with self._lock:
            self._prune(ts)
            return ts >= self._locked_until.get(key, float("-inf"))

    def record_failure(self, key: str, now: Optional[float] = None) -> None:
        ts = time.monotonic() if now is None else float(now)
        with self._lock:
            attempts = [
                t for t in self._failures.get(key, []) if ts - t < self.window_s
            ]
            attempts.append(ts)
            self._failures[key] = attempts
            if len(attempts) >= self.max_attempts:
                self._locked_until[key] = ts + self.lockout_s

    def record_success(self, key: str) -> None:
        with self._lock:
            self._failures.pop(key, None)
            self._locked_until.pop(key, None)
