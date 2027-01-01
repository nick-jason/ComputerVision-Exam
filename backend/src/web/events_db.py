"""Postgres writer for finished event rows (Stage 2 dual-write).

`EventLogger` still writes the local CSV/JSONL files exactly as before; this
writer additionally inserts the same (merged) row into the Supabase
`events` table. Inserts are best-effort: the logger catches failures, so a
database outage never breaks recording -- local files remain the fallback.
"""

from __future__ import annotations

import sys
import threading
from contextlib import closing
from datetime import datetime
from typing import Callable, Optional

from .storage import storage_key_for_local_path

_CREATE_EVENTS = """
CREATE TABLE IF NOT EXISTS events (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    track_id integer NOT NULL,
    behavior text NOT NULL,
    confidence double precision,
    duration_s double precision,
    bbox jsonb,
    started_at timestamptz NOT NULL,
    ended_at timestamptz,
    snapshot_path text NOT NULL DEFAULT '',
    clip_path text NOT NULL DEFAULT '',
    snapshot_storage_path text NOT NULL DEFAULT '',
    clip_storage_path text NOT NULL DEFAULT '',
    suspicious_score integer NOT NULL DEFAULT 0,
    created_at timestamptz NOT NULL DEFAULT now()
)
"""

_CREATE_INDEX = """
CREATE UNIQUE INDEX IF NOT EXISTS events_user_started_track_behavior_idx
ON events (user_id, started_at, track_id, behavior)
"""

_CREATE_USER_INDEX = """
CREATE INDEX IF NOT EXISTS events_user_started_idx
ON events (user_id, started_at DESC)
"""

_CREATE_ANALYSIS_JOBS = """
CREATE TABLE IF NOT EXISTS analysis_jobs (
    id uuid PRIMARY KEY,
    user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    filename text NOT NULL DEFAULT '',
    status text NOT NULL DEFAULT 'queued',
    progress integer NOT NULL DEFAULT 0,
    error text NOT NULL DEFAULT '',
    summary jsonb,
    storage_path text NOT NULL DEFAULT '',
    output_storage_path text NOT NULL DEFAULT '',
    created_at timestamptz NOT NULL DEFAULT now(),
    started_at timestamptz,
    finished_at timestamptz
)
"""

_ALTER_EVENTS_JOB = """
ALTER TABLE events ADD COLUMN IF NOT EXISTS job_id uuid REFERENCES analysis_jobs(id) ON DELETE SET NULL
"""

_ALTER_EVENTS_SOURCE = """
ALTER TABLE events ADD COLUMN IF NOT EXISTS source text NOT NULL DEFAULT 'live'
"""

_ALTER_EVENTS_SUSPICIOUS = """
ALTER TABLE events ADD COLUMN IF NOT EXISTS suspicious_score integer NOT NULL DEFAULT 0
"""

_ALTER_EVENTS_META = """
ALTER TABLE events ADD COLUMN IF NOT EXISTS meta jsonb
"""

_ALTER_JOBS_STORAGE = """
ALTER TABLE analysis_jobs ADD COLUMN IF NOT EXISTS storage_path text NOT NULL DEFAULT ''
"""

_ALTER_JOBS_OUTPUT = """
ALTER TABLE analysis_jobs ADD COLUMN IF NOT EXISTS output_storage_path text NOT NULL DEFAULT ''
"""


def _parse_ts(value, fallback: datetime) -> datetime:
    if isinstance(value, datetime):
        parsed = value
    elif value:
        try:
            parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except ValueError:
            return fallback
    else:
        return fallback
    if parsed.tzinfo is None:
        # Logger timestamps are local wall time without tz suffix.
        parsed = parsed.replace(tzinfo=datetime.now().astimezone().tzinfo)
    return parsed


class PostgresEventWriter:
    """Callable(payload_dict) -> inserts one event row. Thread-safe."""

    def __init__(
        self,
        database_url: str,
        username: str = "owner",
        *,
        connect_factory: Optional[Callable] = None,
        job_id: Optional[str] = None,
        source: str = "live",
        storage_owner: Optional[str] = None,
    ) -> None:
        if not database_url:
            raise ValueError("database_url is required for PostgresEventWriter")
        self._dsn = database_url
        self.username = username
        # Bucket key prefix: must match the uploader's (the output folder name,
        # e.g. "owner"), not the login name, or deletes miss the real objects.
        self.storage_owner = storage_owner or username
        self.job_id = job_id
        self.source = source
        self._connect_factory = connect_factory
        self._lock = threading.Lock()
        self._user_id = None
        self._schema_ready = False

    def _connect(self):
        if self._connect_factory is not None:
            return self._connect_factory(self._dsn)
        import psycopg

        return psycopg.connect(self._dsn)

    @staticmethod
    def _jsonb(value):
        try:
            from psycopg.types.json import Jsonb

            return Jsonb(value)
        except Exception:
            return value

    def insert(self, payload: dict) -> bool:
        """Insert one logger payload. Returns False on duplicate (conflict)."""
        with self._lock:
            conn = self._connect()
            try:
                with closing(conn):
                    with conn:
                        with conn.cursor() as cur:
                            if not self._schema_ready:
                                cur.execute(_CREATE_ANALYSIS_JOBS)
                                cur.execute(_ALTER_JOBS_STORAGE)
                                cur.execute(_ALTER_JOBS_OUTPUT)
                                cur.execute(_CREATE_EVENTS)
                                cur.execute(_ALTER_EVENTS_JOB)
                                cur.execute(_ALTER_EVENTS_SOURCE)
                                cur.execute(_ALTER_EVENTS_SUSPICIOUS)
                                cur.execute(_ALTER_EVENTS_META)
                                cur.execute(_CREATE_INDEX)
                                cur.execute(_CREATE_USER_INDEX)
                                self._schema_ready = True
                            if self._user_id is None:
                                cur.execute(
                                    "SELECT id FROM users WHERE username = %s",
                                    (self.username,),
                                )
                                row = cur.fetchone()
                                if row is None:
                                    raise RuntimeError(
                                        f"events-db user {self.username!r} not found"
                                    )
                                self._user_id = row[0]
                            now = datetime.now()
                            started_at = _parse_ts(payload.get("timestamp"), now)
                            ended_at = _parse_ts(payload.get("ended_at"), started_at)
                            snapshot_path = str(payload.get("snapshot_path", "") or "")
                            clip_path = str(payload.get("clip_path", "") or "")
                            cur.execute(
                                """
                                INSERT INTO events (
                                    user_id, track_id, behavior, confidence, duration_s,
                                    bbox, started_at, ended_at, snapshot_path, clip_path,
                                    snapshot_storage_path, clip_storage_path, job_id, source,
                                    suspicious_score, meta
                                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                                ON CONFLICT (user_id, started_at, track_id, behavior) DO NOTHING
                                RETURNING id
                                """,
                                (
                                    self._user_id,
                                    int(payload.get("track_id", 0) or 0),
                                    str(payload.get("behavior", "")),
                                    float(payload.get("confidence", 0.0) or 0.0),
                                    float(payload.get("duration_s", 0.0) or 0.0),
                                    self._jsonb(list(payload.get("bbox") or [])),
                                    started_at,
                                    ended_at,
                                    snapshot_path,
                                    clip_path,
                                    storage_key_for_local_path(snapshot_path, self.storage_owner)
                                    if snapshot_path
                                    else "",
                                    storage_key_for_local_path(clip_path, self.storage_owner)
                                    if clip_path
                                    else "",
                                    self.job_id,
                                    self.source,
                                    int(payload.get("suspicious_score", 0) or 0),
                                    self._jsonb(dict(payload.get("meta") or {})),
                                ),
                            )
                            return cur.fetchone() is not None
            finally:
                pass
        return False

    def __call__(self, payload: dict) -> bool:
        return self.insert(payload)
