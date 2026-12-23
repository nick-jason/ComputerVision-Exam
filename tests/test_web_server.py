"""API tests for the web server's event-log endpoints (fake service, no
models/GPU/camera). Run: python -m unittest discover -s tests -v
"""

import datetime
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient  # noqa: E402

from server import create_app  # noqa: E402
from src.models import PoseDetection  # noqa: E402
from src.pipeline import PipelineResult  # noqa: E402
from src.web.auth import UserStore  # noqa: E402


class FakeAnalysisPipeline:
    """Static pose per frame (no behavior events, just plumbing)."""

    def process_frame(self, seq, frame, submitted_at=None):
        kpts = np.zeros((17, 3), dtype=np.float32)
        kpts[:, 2] = 0.9
        kpts[:, 0] = np.linspace(40, 56, 17)
        kpts[:, 1] = np.linspace(30, 46, 17)
        return PipelineResult(
            seq=int(seq),
            submitted_at=float(submitted_at or 0.0),
            finished_at=float(submitted_at or 0.0),
            pose_ms=1.0,
            total_ms=1.0,
            poses=[
                PoseDetection(
                    track_id=1,
                    bbox=np.array([10, 10, 60, 60], dtype=np.float32),
                    conf=0.9,
                    keypoints=kpts,
                )
            ],
            phones=[],
            detector_ran=False,
            detect_ms=0.0,
            faces={},
        )


class TestEventsApi(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        root = Path(self._tmp.name)
        self.owner_dir = root / "events" / "owner"
        self.owner_dir.mkdir(parents=True)
        row = {
            "timestamp": "2026-12-09T10:00:00",
            "track_id": 1,
            "behavior": "phone_use",
            "confidence": 0.9,
            "duration_s": 2.0,
            "bbox": [0, 0, 10, 10],
            "snapshot_path": "events/owner/snapshots/a.jpg",
            "clip_path": "events/owner/clips/a.mp4",
        }
        (self.owner_dir / "snapshots").mkdir(parents=True, exist_ok=True)
        (self.owner_dir / "clips").mkdir(parents=True, exist_ok=True)
        (self.owner_dir / "snapshots" / "a.jpg").write_bytes(b"fake-jpeg")
        (self.owner_dir / "clips" / "a.mp4").write_bytes(b"fake-mp4")
        (self.owner_dir / "events.jsonl").write_text(json.dumps(row) + "\n", encoding="utf-8")
        (self.owner_dir / "events.csv").write_text("timestamp,track_id\nx,1\n", encoding="utf-8")

        auth = UserStore(root / "auth.db")
        auth.ensure_user("owner", "owner-pass", "owner")
        auth.ensure_user("showcase", "showcase-pass", "showcase")
        config = {
            "web": {},
            "inference": {},
            "thresholds": {},
            "tracking": {},
            "events": {},
            "alerts": {},
            "recording": {"output_dir": str(root / "events")},
        }
        self.app = create_app(
            config,
            auth,
            service_factory=lambda user: SimpleNamespace(record_enabled=False),
            analysis_pipeline=FakeAnalysisPipeline(),
        )

    def tearDown(self):
        self._tmp.cleanup()

    def test_owner_can_clear_log(self):
        with TestClient(self.app) as client:
            login = client.post("/api/login", json={"username": "owner", "password": "owner-pass"})
            self.assertEqual(login.status_code, 200)

            before = client.get("/api/events")
            self.assertEqual(before.status_code, 200)
            self.assertEqual(len(before.json()["events"]), 1)

            cleared = client.request("DELETE", "/api/events")
            self.assertEqual(cleared.status_code, 200)

            after = client.get("/api/events")
            self.assertEqual(after.json()["events"], [])
            self.assertEqual(
                (self.owner_dir / "events.jsonl").read_text(encoding="utf-8"), ""
            )
            csv_text = (self.owner_dir / "events.csv").read_text(encoding="utf-8")
            self.assertTrue(csv_text.startswith("timestamp,"))  # header rewritten
            self.assertNotIn("phone_use", csv_text)
            # Referenced media files are permanently deleted too.
            self.assertFalse((self.owner_dir / "snapshots" / "a.jpg").exists())
            self.assertFalse((self.owner_dir / "clips" / "a.mp4").exists())

    def test_clip_stream_endpoint_serves_file(self):
        import cv2
        import numpy as np

        clips_dir = self.owner_dir / "clips"
        clips_dir.mkdir(parents=True, exist_ok=True)
        clip_path = clips_dir / "test.mp4"
        writer = cv2.VideoWriter(
            str(clip_path), cv2.VideoWriter_fourcc(*"mp4v"), 10.0, (64, 64)
        )
        self.assertTrue(writer.isOpened())
        for _ in range(3):
            writer.write(np.zeros((64, 64, 3), dtype=np.uint8))
        writer.release()

        with TestClient(self.app) as client:
            login = client.post("/api/login", json={"username": "owner", "password": "owner-pass"})
            self.assertEqual(login.status_code, 200)
            resp = client.get("/api/files/clips/test.mp4?stream=1")
            self.assertEqual(resp.status_code, 200)
            self.assertTrue(resp.headers["content-type"].startswith("video/mp4"))
            self.assertGreater(len(resp.content), 0)
            # Seekable: the browser can fetch just a byte range.
            ranged = client.get(
                "/api/files/clips/test.mp4?stream=1", headers={"Range": "bytes=0-99"}
            )
            self.assertEqual(ranged.status_code, 206)
            self.assertEqual(len(ranged.content), 100)

    def test_owner_can_delete_single_event(self):
        with TestClient(self.app) as client:
            login = client.post("/api/login", json={"username": "owner", "password": "owner-pass"})
            self.assertEqual(login.status_code, 200)

            events = client.get("/api/events").json()["events"]
            self.assertEqual(len(events), 1)
            event_id = events[0]["id"]
            self.assertTrue(event_id)

            self.assertEqual(
                client.request("DELETE", "/api/events/does-not-exist").status_code, 404
            )
            resp = client.request("DELETE", f"/api/events/{event_id}")
            self.assertEqual(resp.status_code, 200)

            self.assertEqual(client.get("/api/events").json()["events"], [])
            self.assertEqual(
                (self.owner_dir / "events.jsonl").read_text(encoding="utf-8"), ""
            )
            self.assertFalse((self.owner_dir / "snapshots" / "a.jpg").exists())
            self.assertFalse((self.owner_dir / "clips" / "a.mp4").exists())

    def _video_bytes(self) -> bytes:
        import cv2

        path = Path(self._tmp.name) / "upload.mp4"
        writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 10.0, (64, 64))
        self.assertTrue(writer.isOpened())
        for _ in range(10):
            writer.write(np.zeros((64, 64, 3), dtype=np.uint8))
        writer.release()
        return path.read_bytes()

    def _upload_and_wait(self, client) -> dict:
        resp = client.post(
            "/api/analysis",
            files={"file": ("clip.mp4", self._video_bytes(), "video/mp4")},
        )
        self.assertEqual(resp.status_code, 202, resp.text)
        job = resp.json()
        deadline = time.time() + 10.0
        while time.time() < deadline:
            detail = client.get(f"/api/analysis/{job['id']}")
            self.assertEqual(detail.status_code, 200)
            job = detail.json()
            if job["status"] in ("done", "failed"):
                break
            time.sleep(0.05)
        return job

    def test_owner_can_upload_and_analyze_video(self):
        with TestClient(self.app) as client:
            login = client.post("/api/login", json={"username": "owner", "password": "owner-pass"})
            self.assertEqual(login.status_code, 200)
            job = self._upload_and_wait(client)
            self.assertEqual(job["status"], "done", job.get("error"))
            self.assertEqual(job["summary"]["frames_processed"], 10)
            self.assertEqual(job["username"], "owner")
            # Process-and-discard: temporary upload and annotated output
            # staging are gone afterwards (no Storage configured here).
            time.sleep(0.3)
            staged = Path(tempfile.gettempdir()) / "lcv-analysis" / f"{job['id']}.mp4"
            self.assertFalse(staged.exists())
            staged_out = Path(tempfile.gettempdir()) / "lcv-analysis" / f"{job['id']}-out.mp4"
            self.assertFalse(staged_out.exists())
            self.assertEqual(client.get(f"/api/analysis/{job['id']}/video").status_code, 404)

    def test_showcase_can_upload_but_jobs_are_isolated(self):
        with TestClient(self.app) as client:
            login = client.post(
                "/api/login", json={"username": "showcase", "password": "showcase-pass"}
            )
            self.assertEqual(login.status_code, 200)
            job = self._upload_and_wait(client)
            self.assertEqual(job["status"], "done", job.get("error"))

            # Owner cannot see showcase's job detail.
            client.post("/api/logout")
            login = client.post("/api/login", json={"username": "owner", "password": "owner-pass"})
            self.assertEqual(login.status_code, 200)
            self.assertEqual(client.get(f"/api/analysis/{job['id']}").status_code, 404)

    def test_analysis_requires_login(self):
        with TestClient(self.app) as client:
            resp = client.post(
                "/api/analysis",
                files={"file": ("clip.mp4", self._video_bytes(), "video/mp4")},
            )
            self.assertEqual(resp.status_code, 401)

    def test_clear_requires_owner(self):
        with TestClient(self.app) as client:
            self.assertEqual(client.request("DELETE", "/api/events").status_code, 401)

        showcase_client = TestClient(self.app)
        login = showcase_client.post(
            "/api/login", json={"username": "showcase", "password": "showcase-pass"}
        )
        self.assertEqual(login.status_code, 200)
        self.assertEqual(showcase_client.request("DELETE", "/api/events").status_code, 403)
        # Log untouched by the forbidden attempt.
        self.assertIn(
            "phone_use",
            (self.owner_dir / "events.jsonl").read_text(encoding="utf-8"),
        )


class _FakeCursor:
    def __init__(self, recorded):
        self._recorded = recorded
        self._sql = ""

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql, params=None):
        self._sql = sql
        self._recorded.append(sql)

    def fetchall(self):
        if "ORDER BY" in self._sql:
            return [
                (
                    "11111111-1111-1111-1111-111111111111",
                    "phone_use",
                    1,
                    0.9,
                    2.0,
                    [0, 0, 10, 10],
                    datetime.datetime(2026, 12, 9, 10, 0, 0),
                    datetime.datetime(2026, 12, 9, 10, 0, 2),
                    "",
                    "",
                    "",
                    "",
                )
            ]
        return []

    def fetchone(self):
        return (1, "phone_use", "", "", "", "")


class _FakeConn:
    def __init__(self, recorded):
        self._recorded = recorded

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def close(self):
        pass

    def cursor(self):
        return _FakeCursor(self._recorded)


class TestEventLogExcludesUploads(unittest.TestCase):
    """The live Event Log (list / delete one / clear all) must only ever
    touch source='live' rows; analysis uploads belong to Results."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        root = Path(self._tmp.name)
        (root / "events" / "owner").mkdir(parents=True)
        auth = UserStore(root / "auth.db")
        auth.ensure_user("owner", "owner-pass", "owner")
        config = {
            "web": {},
            "inference": {},
            "thresholds": {},
            "tracking": {},
            "events": {},
            "alerts": {},
            "recording": {"output_dir": str(root / "events")},
        }
        with mock.patch.dict(os.environ, {"SUPABASE_DATABASE_URL": "fake-dsn"}):
            self.app = create_app(
                config,
                auth,
                service_factory=lambda user: SimpleNamespace(record_enabled=False),
                analysis_pipeline=FakeAnalysisPipeline(),
            )
        self.sql = []
        self._fake_psycopg = SimpleNamespace(connect=lambda dsn: _FakeConn(self.sql))

    def tearDown(self):
        self._tmp.cleanup()

    def test_event_log_queries_exclude_upload_rows(self):
        with mock.patch.dict(sys.modules, {"psycopg": self._fake_psycopg}):
            with TestClient(self.app) as client:
                login = client.post(
                    "/api/login", json={"username": "owner", "password": "owner-pass"}
                )
                self.assertEqual(login.status_code, 200)
                self.assertEqual(client.get("/api/events").status_code, 200)
                event_id = "11111111-1111-1111-1111-111111111111"
                self.assertEqual(
                    client.request("DELETE", f"/api/events/{event_id}").status_code, 200
                )
                self.assertEqual(client.request("DELETE", "/api/events").status_code, 200)

        event_sql = [
            s for s in self.sql if "FROM events" in s or "DELETE FROM events" in s
        ]
        self.assertTrue(event_sql)
        for sql in event_sql:
            self.assertIn("<> 'upload'", sql)


class BlockingPipeline(FakeAnalysisPipeline):
    """Blocks inside the first frame until the test releases it."""

    def __init__(self):
        self.entered = threading.Event()
        self.release = threading.Event()

    def process_frame(self, seq, frame, submitted_at=None):
        self.entered.set()
        self.release.wait(timeout=10.0)
        return super().process_frame(seq, frame, submitted_at=submitted_at)


class TestAnalysisCancel(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        root = Path(self._tmp.name)
        auth = UserStore(root / "auth.db")
        auth.ensure_user("owner", "owner-pass", "owner")
        config = {
            "web": {},
            "inference": {},
            "thresholds": {},
            "tracking": {},
            "events": {},
            "alerts": {},
            "recording": {"output_dir": str(root / "events")},
        }
        self.pipeline = BlockingPipeline()
        self.app = create_app(
            config,
            auth,
            service_factory=lambda user: SimpleNamespace(record_enabled=False),
            analysis_pipeline=self.pipeline,
        )

    def tearDown(self):
        self.pipeline.release.set()
        self._tmp.cleanup()

    def _video_bytes(self) -> bytes:
        import cv2

        path = Path(self._tmp.name) / "upload.mp4"
        writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 10.0, (64, 64))
        self.assertTrue(writer.isOpened())
        for _ in range(10):
            writer.write(np.zeros((64, 64, 3), dtype=np.uint8))
        writer.release()
        return path.read_bytes()

    def test_cancel_processing_job(self):
        with TestClient(self.app) as client:
            login = client.post(
                "/api/login", json={"username": "owner", "password": "owner-pass"}
            )
            self.assertEqual(login.status_code, 200)
            resp = client.post(
                "/api/analysis",
                files={"file": ("clip.mp4", self._video_bytes(), "video/mp4")},
            )
            self.assertEqual(resp.status_code, 202, resp.text)
            job_id = resp.json()["id"]

            # Wait until the worker is inside the (blocked) pipeline.
            deadline = time.time() + 10.0
            while not self.pipeline.entered.is_set() and time.time() < deadline:
                time.sleep(0.02)
            self.assertTrue(self.pipeline.entered.is_set())

            cancel = client.post(f"/api/analysis/{job_id}/cancel")
            self.assertEqual(cancel.status_code, 200, cancel.text)

            self.pipeline.release.set()
            deadline = time.time() + 10.0
            detail = {}
            while time.time() < deadline:
                detail = client.get(f"/api/analysis/{job_id}").json()
                if detail.get("status") in ("cancelled", "failed", "done"):
                    break
                time.sleep(0.05)
            self.assertEqual(detail.get("status"), "cancelled")
            self.assertEqual(detail.get("events"), [])
            self.assertIsNone(detail.get("summary"))

            # Cancelling again is a conflict; temp staging is gone.
            self.assertEqual(client.post(f"/api/analysis/{job_id}/cancel").status_code, 409)
            staged = Path(tempfile.gettempdir()) / "lcv-analysis" / f"{job_id}.mp4"
            self.assertFalse(staged.exists())

    def test_analysis_waits_for_live_session(self):
        with TestClient(self.app) as client:
            login = client.post(
                "/api/login", json={"username": "owner", "password": "owner-pass"}
            )
            self.assertEqual(login.status_code, 200)
            lock = self.app.state.lcv.session_lock
            self.assertTrue(lock.acquire(blocking=False))
            try:
                resp = client.post(
                    "/api/analysis",
                    files={"file": ("clip.mp4", self._video_bytes(), "video/mp4")},
                )
                self.assertEqual(resp.status_code, 202, resp.text)
                job_id = resp.json()["id"]
                # While the live slot is taken, the job must not reach the
                # shared pipeline (same YOLO tracker as the camera stream).
                self.assertFalse(self.pipeline.entered.wait(timeout=1.0))
            finally:
                lock.release()
            self.assertTrue(self.pipeline.entered.wait(timeout=10.0))
            self.pipeline.release.set()
            # Generous: the first annotated encode in a fresh process spends
            # several seconds probing codecs.
            deadline = time.time() + 30.0
            detail = {}
            while time.time() < deadline:
                detail = client.get(f"/api/analysis/{job_id}").json()
                if detail.get("status") in ("done", "failed"):
                    break
                time.sleep(0.05)
            self.assertEqual(detail.get("status"), "done")


if __name__ == "__main__":
    unittest.main(verbosity=2)
