"""Tests for the Postgres events writer with a fake connection (no database).

Run: python -m unittest discover -s tests -v
"""

import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.events import FinishedEvent  # noqa: E402
from src.logger import EventLogger  # noqa: E402
from src.web.events_db import PostgresEventWriter  # noqa: E402


class FakeCursor:
    def __init__(self, conn):
        self.conn = conn

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql, params=None):
        self.conn.queries.append((sql, params))
        self._last_sql = sql

    def fetchone(self):
        if "SELECT id FROM users" in self._last_sql:
            return ("user-uuid-1",)
        return ("event-uuid-1",)


class FakeConn:
    def __init__(self):
        self.queries = []
        self.closed = False

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def cursor(self):
        return FakeCursor(self)

    def close(self):
        self.closed = True


def make_payload():
    return {
        "timestamp": "2026-12-09T10:00:00",
        "ended_at": "2026-12-09T10:00:03",
        "track_id": 3,
        "behavior": "phone_use",
        "confidence": 0.91,
        "duration_s": 3.0,
        "bbox": [1, 2, 3, 4],
        "snapshot_path": "events/owner/snapshots/a.jpg",
        "clip_path": "events/owner/clips/a.mp4",
    }


class TestPostgresEventWriter(unittest.TestCase):
    def test_insert_maps_storage_paths_and_caches_user(self):
        conn = FakeConn()
        writer = PostgresEventWriter(
            "postgresql://fake", username="owner", connect_factory=lambda dsn: conn
        )
        self.assertTrue(writer(make_payload()))
        self.assertTrue(writer(make_payload()))  # second insert reuses cached user id

        user_lookups = [q for q in conn.queries if "SELECT id FROM users" in q[0]]
        self.assertEqual(len(user_lookups), 1)

        inserts = [q for q in conn.queries if "INSERT INTO events" in q[0]]
        self.assertEqual(len(inserts), 2)
        params = inserts[0][1]
        # user_id, track_id, behavior, conf, duration, bbox, started, ended,
        # snapshot_path, clip_path, snapshot_storage, clip_storage
        self.assertEqual(params[0], "user-uuid-1")
        self.assertEqual(params[2], "phone_use")
        bbox_value = getattr(params[5], "obj", params[5])
        self.assertEqual(list(bbox_value), [1, 2, 3, 4])
        self.assertEqual(params[10], "owner/snapshots/a.jpg")
        self.assertEqual(params[11], "owner/clips/a.mp4")

    def test_storage_keys_use_upload_prefix_not_username(self):
        # Uploads go under the output folder name ("owner"); a renamed owner
        # account must not make the DB point at keys that do not exist.
        conn = FakeConn()
        writer = PostgresEventWriter(
            "postgresql://fake",
            username="nick",
            storage_owner="owner",
            connect_factory=lambda dsn: conn,
        )
        writer(make_payload())
        params = [q for q in conn.queries if "INSERT INTO events" in q[0]][0][1]
        self.assertEqual(params[10], "owner/snapshots/a.jpg")
        self.assertEqual(params[11], "owner/clips/a.mp4")

    def test_schema_created_once(self):
        conn = FakeConn()
        writer = PostgresEventWriter(
            "postgresql://fake", connect_factory=lambda dsn: conn
        )
        writer(make_payload())
        writer(make_payload())
        creates = [q for q in conn.queries if "CREATE TABLE IF NOT EXISTS events" in q[0]]
        self.assertEqual(len(creates), 1)


def _finished_event() -> FinishedEvent:
    start = datetime(2026, 12, 9, 10, 0, 0)
    return FinishedEvent(
        behavior="phone_use",
        track_id=1,
        started_wall=start,
        ended_wall=start + timedelta(seconds=3),
        duration_s=3.0,
        confidence=0.91,
        bbox=(0.0, 0.0, 10.0, 10.0),
    )


class TestDbOnlyLogger(unittest.TestCase):
    def test_db_only_success_writes_no_local_files(self):
        written = []
        with tempfile.TemporaryDirectory() as tmp:
            logger = EventLogger(
                output_dir=tmp,
                enabled=True,
                db_writer=lambda payload: written.append(payload),
                db_only=True,
            )
            logger.log(_finished_event())
            self.assertEqual(len(written), 1)
            self.assertEqual(written[0]["behavior"], "phone_use")
            self.assertFalse((Path(tmp) / "events.jsonl").exists())
            self.assertFalse((Path(tmp) / "events.csv").exists())

    def test_suspicious_flag_reaches_the_db_payload(self):
        written = []
        with tempfile.TemporaryDirectory() as tmp:
            logger = EventLogger(
                output_dir=tmp,
                enabled=True,
                db_writer=lambda payload: written.append(payload),
                db_only=True,
            )
            logger.log(_finished_event())
            flagged = _finished_event()
            flagged.suspicious = True
            logger.log(flagged)
            self.assertEqual(written[0]["suspicious"], False)
            self.assertEqual(written[1]["suspicious"], True)

    def test_db_failure_keeps_local_row_in_db_only_mode(self):
        attempts = []

        def failing_writer(payload):
            attempts.append(payload)
            raise RuntimeError("db down")

        with tempfile.TemporaryDirectory() as tmp:
            logger = EventLogger(
                output_dir=tmp, enabled=True, db_writer=failing_writer, db_only=True
            )
            logger.log(_finished_event())
            self.assertEqual(len(attempts), 1)  # DB was attempted...
            self.assertTrue((Path(tmp) / "events.jsonl").exists())  # ...and kept locally
            self.assertTrue((Path(tmp) / "events.csv").exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
