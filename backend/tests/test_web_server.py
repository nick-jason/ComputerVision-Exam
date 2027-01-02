"""API tests for the web server's event-log endpoints (fake service, no
models/GPU/camera). Run: python -m unittest discover -s tests -v
"""

import datetime
import json
import os
import shutil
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
from src.models import DetectionBox, PoseDetection  # noqa: E402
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

    def detect_seats(self, frame):
        return [DetectionBox(np.array([0, 0, 32, 32], dtype=np.float32), 0.9, "person", 0)]


def _jpeg() -> bytes:
    import cv2

    return cv2.imencode(".jpg", np.zeros((64, 64, 3), dtype=np.uint8))[1].tobytes()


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
            service_factory=lambda user: SimpleNamespace(
                record_enabled=False, poll_result=lambda after_seq: None
            ),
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
            if shutil.which("ffmpeg"):  # seeking needs byte ranges
                part = client.get("/api/files/clips/test.mp4?stream=1", headers={"Range": "bytes=0-9"})
                self.assertEqual((part.status_code, len(part.content)), (206, 10))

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

    def test_delete_keeps_media_shared_with_another_event(self):
        jsonl = self.owner_dir / "events.jsonl"
        other = json.loads(jsonl.read_text(encoding="utf-8"))
        other.update(track_id=2, clip_path="")  # same snapshot, no clip
        with jsonl.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(other) + "\n")
        with TestClient(self.app) as client:
            client.post("/api/login", json={"username": "owner", "password": "owner-pass"})
            events = client.get("/api/events").json()["events"]
            first = next(e for e in events if e["track_id"] == 1)
            resp = client.request("DELETE", f"/api/events/{first['id']}")
            self.assertEqual(resp.status_code, 200)
            self.assertTrue((self.owner_dir / "snapshots" / "a.jpg").exists())
            self.assertFalse((self.owner_dir / "clips" / "a.mp4").exists())

    def test_upload_refused_from_headers(self):
        self.app.state.lcv.analysis_max_bytes = 10
        files = {"file": ("clip.mp4", b"0" * 2_000_000, "video/mp4")}
        with TestClient(self.app) as client:
            # Not logged in wins over too large: nothing about the body is read.
            self.assertEqual(client.post("/api/analysis", files=files).status_code, 401)
            client.post("/api/login", json={"username": "owner", "password": "owner-pass"})
            self.assertEqual(client.post("/api/analysis", files=files).status_code, 413)
            big = {"file": ("frame.jpg", b"0" * 4_100_000, "image/jpeg")}
            client.post("/api/logout")
            self.assertEqual(client.post("/api/feedback/live", files=big).status_code, 401)

    def _use_storage(self):
        state = self.app.state.lcv
        state.supabase_url, state.service_role_key = "https://proj.supabase.co", "k"

    def test_delete_keeps_the_record_when_cloud_delete_fails(self):
        self._use_storage()
        refused = mock.patch("server.SupabaseStorageUploader.delete_objects", return_value=False)
        with refused, TestClient(self.app) as client:
            client.post("/api/login", json={"username": "owner", "password": "owner-pass"})
            event_id = client.get("/api/events").json()["events"][0]["id"]
            self.assertEqual(client.request("DELETE", f"/api/events/{event_id}").status_code, 502)
            self.assertEqual(len(client.get("/api/events").json()["events"]), 1)
            self.assertTrue((self.owner_dir / "snapshots" / "a.jpg").exists())

    def test_analysis_delete_keeps_the_job_when_cloud_delete_fails(self):
        self._use_storage()
        state = self.app.state.lcv
        state.jobs["j1"] = {
            "id": "j1", "username": "owner", "status": "done",
            "output_storage_path": "owner/outputs/j1/a-annotated.mp4",
        }
        refused = mock.patch("server.SupabaseStorageUploader.delete_objects", return_value=False)
        with refused, TestClient(self.app) as client:
            client.post("/api/login", json={"username": "owner", "password": "owner-pass"})
            self.assertEqual(client.request("DELETE", "/api/analysis/j1").status_code, 502)
            self.assertIn("j1", state.jobs)

    def test_cross_site_post_refused_with_samesite_none(self):
        with mock.patch.dict(os.environ, {"LCV_COOKIE_SAMESITE": "none"}):
            app = create_app(self.app.state.lcv.config, self.app.state.lcv.auth)
        with TestClient(app, base_url="https://testserver") as client:
            login = {"username": "owner", "password": "owner-pass"}
            evil = client.post("/api/login", json=login, headers={"origin": "https://evil.example"})
            self.assertEqual(evil.status_code, 403)
            own = client.post("/api/login", json=login, headers={"origin": "https://testserver"})
            self.assertEqual(own.status_code, 200)

    def test_video_stays_playable_when_upload_fails(self):
        self._use_storage()
        failed = mock.patch("server.SupabaseStorageUploader.upload_file", return_value=False)
        with failed, TestClient(self.app) as client:
            client.post("/api/login", json={"username": "owner", "password": "owner-pass"})
            job = self._upload_and_wait(client)
            self.assertEqual(job["status"], "done", job.get("error"))
            url = f"/api/analysis/{job['id']}/video"
            self.assertEqual(client.get(url).status_code, 200)
            self.assertEqual(client.request("DELETE", f"/api/analysis/{job['id']}").status_code, 200)
            self.assertFalse((self.owner_dir / "outputs" / f"{job['id']}.mp4").exists())

    def test_detect_seats(self):
        image = {"file": ("frame.jpg", _jpeg(), "image/jpeg")}
        with TestClient(self.app) as client:
            self.assertEqual(client.post("/api/seats/detect", files=image).status_code, 401)
            client.post("/api/login", json={"username": "owner", "password": "owner-pass"})
            resp = client.post("/api/seats/detect", files=image)
            self.assertEqual(resp.status_code, 200, resp.text)
            self.assertEqual(resp.json(), {"rects": [[0.0, 0.0, 0.5, 0.5]]})
            bad = {"file": ("frame.jpg", b"not an image", "image/jpeg")}
            self.assertEqual(client.post("/api/seats/detect", files=bad).status_code, 422)
            big = {"file": ("frame.jpg", b"0" * 3_100_000, "image/jpeg")}
            self.assertEqual(client.post("/api/seats/detect", files=big).status_code, 413)

            def broken(frame):
                raise RuntimeError("the object detector is not loaded")

            self.app.state.lcv.analysis_pipeline.detect_seats = broken
            resp = client.post("/api/seats/detect", files=image)
            self.assertEqual(resp.status_code, 503)
            self.assertIn("by hand", resp.json()["detail"])

    def test_bad_seats_upload_is_refused(self):
        with TestClient(self.app) as client:
            client.post("/api/login", json={"username": "owner", "password": "owner-pass"})
            resp = client.post(
                "/api/analysis",
                files={"file": ("clip.mp4", b"x", "video/mp4")},
                data={"seats": '[{"name": "", "rect": [0, 0, 1, 1]}]'},
            )
            self.assertEqual(resp.status_code, 422)
            self.assertIn("invalid seats", resp.json()["detail"])

    def test_feedback_saves_answer_and_clean_frame(self):
        import cv2
        import numpy as np

        root = self.owner_dir / "feedback"
        (root / "sources").mkdir(parents=True)
        writer = cv2.VideoWriter(
            str(root / "sources" / "j.mp4"), cv2.VideoWriter_fourcc(*"mp4v"), 10.0, (64, 64)
        )
        for _ in range(10):
            writer.write(np.zeros((64, 64, 3), dtype=np.uint8))
        writer.release()
        event = {"behavior": "phone_use", "track_id": 3, "meta": {"video_s": 0.3}}
        self.app.state.lcv.jobs["j"] = {
            "id": "j", "username": "owner", "filename": "a.mp4", "status": "done", "events": [event],
        }
        url = "/api/analysis/j/feedback"
        with TestClient(self.app) as client:
            client.post("/api/login", json={"username": "owner", "password": "owner-pass"})
            resp = client.post(url, json={"verdict": "wrong", "index": 0})
            self.assertEqual(resp.json(), {"frame": True}, resp.text)
            missed = client.post(url, json={"verdict": "missed", "time_s": 0.5, "note": "phone"})
            self.assertEqual(missed.json(), {"frame": True}, missed.text)
            self.assertEqual(client.post(url, json={"verdict": "wrong", "index": 1}).status_code, 422)
            self.assertEqual(client.post(url, json={"verdict": "missed"}).status_code, 422)
            self.assertEqual(client.get("/api/analysis/j").json()["feedback"], {"0": "wrong"})

            self.assertEqual(client.delete("/api/analysis/j").status_code, 200)
            self.assertFalse((root / "sources" / "j.mp4").exists())
            self.assertEqual(len(list((root / "images").glob("*.jpg"))), 2)

            client.post("/api/login", json={"username": "showcase", "password": "showcase-pass"})
            self.assertEqual(client.post(url, json={"verdict": "wrong", "index": 0}).status_code, 403)

    def test_live_feedback_uses_clean_frames(self):
        (self.owner_dir / "clean").mkdir(parents=True)
        (self.owner_dir / "clean" / "a.jpg").write_bytes(_jpeg())
        images = self.owner_dir / "feedback" / "images"
        with TestClient(self.app) as client:
            client.post("/api/login", json={"username": "owner", "password": "owner-pass"})
            event_id = client.get("/api/events").json()["events"][0]["id"]
            url = f"/api/events/{event_id}/feedback"
            resp = client.post(url, json={"verdict": "wrong"})
            self.assertEqual(resp.json(), {"frame": True}, resp.text)
            self.assertEqual(client.get("/api/events").json()["events"][0]["feedback"], "wrong")
            self.assertEqual(client.post(url, json={"verdict": "missed"}).status_code, 422)

            frame = {"file": ("frame.jpg", _jpeg(), "image/jpeg")}
            missed = client.post("/api/feedback/live", files=frame, data={"note": "phone"})
            self.assertEqual(missed.json(), {"frame": True}, missed.text)
            self.assertEqual(len(list(images.glob("live-*.jpg"))), 2)

            self.assertEqual(client.request("DELETE", f"/api/events/{event_id}").status_code, 200)
            self.assertFalse((self.owner_dir / "clean" / "a.jpg").exists())
            self.assertEqual(len(list(images.glob("live-*.jpg"))), 2)

            client.post("/api/login", json={"username": "showcase", "password": "showcase-pass"})
            self.assertEqual(client.post(url, json={"verdict": "wrong"}).status_code, 403)

    def test_showcase_holds_one_analysis_job(self):
        self.app.state.lcv.jobs["x"] = {"username": "showcase", "status": "processing"}
        with TestClient(self.app) as client:
            client.post("/api/login", json={"username": "showcase", "password": "showcase-pass"})
            resp = client.post(
                "/api/analysis", files={"file": ("clip.mp4", b"x", "video/mp4")}
            )
            self.assertEqual(resp.status_code, 429)

    def test_stream_reports_a_dead_pipeline(self):
        service = SimpleNamespace(
            record_enabled=False,
            poll_result=lambda after_seq: None,
            close=lambda: None,
            pipeline=SimpleNamespace(error=RuntimeError("boom")),
        )
        app = create_app(
            {"web": {}, "recording": {"output_dir": str(self.owner_dir.parent)}},
            self.app.state.lcv.auth,
            service_factory=lambda user: service,
        )
        with TestClient(app) as client:
            client.post("/api/login", json={"username": "owner", "password": "owner-pass"})
            with client.websocket_connect("/ws/stream") as ws:
                self.assertEqual(ws.receive_json()["status"], "ready")
                self.assertEqual(ws.receive_json()["error"], "inference_failed")

    def test_default_password_blocks_public_host(self):
        from server import _default_password_account

        auth = self.app.state.lcv.auth
        self.assertEqual(_default_password_account(auth, "0.0.0.0"), "")
        with mock.patch.dict(os.environ, {"LCV_OWNER_USERNAME": "admin"}):
            auth.ensure_user("admin", "owner-dev-password-change-me", "owner")
            self.assertEqual(_default_password_account(auth, "0.0.0.0"), "admin")
            self.assertEqual(_default_password_account(auth, "127.0.0.1"), "")

    def test_stream_rejects_foreign_origin(self):
        from starlette.websockets import WebSocketDisconnect

        with TestClient(self.app) as client:
            with self.assertRaises(WebSocketDisconnect) as foreign:
                with client.websocket_connect(
                    "/ws/stream", headers={"origin": "https://evil.example"}
                ):
                    pass
            self.assertEqual(foreign.exception.code, 4403)
            # Same host passes the origin check and reaches the login check.
            with self.assertRaises(WebSocketDisconnect) as same:
                with client.websocket_connect(
                    "/ws/stream", headers={"origin": "http://testserver"}
                ):
                    pass
            self.assertEqual(same.exception.code, 4401)

    def test_showcase_session_expires(self):
        self.app.state.lcv.showcase_max_s = 0.01
        with TestClient(self.app) as client:
            client.post("/api/login", json={"username": "showcase", "password": "showcase-pass"})
            with client.websocket_connect("/ws/stream") as ws:
                self.assertEqual(ws.receive_json()["status"], "ready")
                time.sleep(0.05)
                ws.send_bytes(b"frame")
                self.assertEqual(ws.receive_json()["error"], "session_expired")

    def test_get_pipeline_revives_dead_worker(self):
        from server import get_pipeline

        state = self.app.state.lcv
        state.pipeline = mock.Mock()
        state.pipeline.start.return_value = state.pipeline
        self.assertIs(get_pipeline(state), state.pipeline)
        state.pipeline.start.assert_called_once()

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
                    0,  # suspicious_score
                    None,  # meta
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


class _RestoreCursor:
    """Fake cursor: returns finished + stale jobs, and upload events."""

    def __init__(self):
        self._sql = ""

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql, params=None):
        self._sql = sql

    def fetchall(self):
        if "analysis_jobs" in self._sql:
            return [
                (
                    "22222222-2222-2222-2222-222222222222",
                    "owner",
                    "clip.mp4",
                    "done",
                    100,
                    "",
                    {
                        "frames_processed": 10,
                        "duration_s": 5.0,
                        "by_behavior": {"phone_use": {"count": 1, "duration_s": 2.0}},
                    },
                    "",
                    "owner/outputs/22222222-2222-2222-2222-222222222222/clip-annotated.mp4",
                    datetime.datetime(2026, 12, 9, 11, 0, 0, tzinfo=datetime.timezone.utc),
                    datetime.datetime(2026, 12, 9, 11, 0, 1, tzinfo=datetime.timezone.utc),
                    datetime.datetime(2026, 12, 9, 11, 0, 5, tzinfo=datetime.timezone.utc),
                ),
                (
                    "33333333-3333-3333-3333-333333333333",
                    "owner",
                    "stale.mp4",
                    "processing",
                    40,
                    "",
                    None,
                    "",
                    "",
                    datetime.datetime(2026, 12, 9, 11, 1, 0, tzinfo=datetime.timezone.utc),
                    None,
                    None,
                ),
            ]
        if "FROM events" in self._sql:
            return [
                (
                    "22222222-2222-2222-2222-222222222222",
                    "phone_use",
                    1,
                    0.9,
                    2.0,
                    [0, 0, 10, 10],
                    datetime.datetime(2026, 12, 9, 11, 0, 0, tzinfo=datetime.timezone.utc),
                    datetime.datetime(2026, 12, 9, 11, 0, 2, tzinfo=datetime.timezone.utc),
                    85,
                    {"seat": "A"},
                )
            ]
        return []


class _RestoreConn:
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def close(self):
        pass

    def cursor(self):
        return _RestoreCursor()


class TestAnalysisRestore(unittest.TestCase):
    """Finished analysis jobs survive a server restart via the database."""

    DONE_ID = "22222222-2222-2222-2222-222222222222"
    STALE_ID = "33333333-3333-3333-3333-333333333333"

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
        fake_psycopg = SimpleNamespace(connect=lambda dsn: _RestoreConn())
        with mock.patch.dict(
            os.environ, {"SUPABASE_DATABASE_URL": "fake-dsn"}
        ), mock.patch.dict(sys.modules, {"psycopg": fake_psycopg}):
            self.app = create_app(
                config,
                auth,
                service_factory=lambda user: SimpleNamespace(record_enabled=False),
                analysis_pipeline=FakeAnalysisPipeline(),
            )

    def tearDown(self):
        self._tmp.cleanup()

    def test_finished_job_restored_with_summary_and_events(self):
        with TestClient(self.app) as client:
            login = client.post(
                "/api/login", json={"username": "owner", "password": "owner-pass"}
            )
            self.assertEqual(login.status_code, 200)

            jobs = client.get("/api/analysis").json()["jobs"]
            self.assertEqual([j["id"] for j in jobs], [self.STALE_ID, self.DONE_ID])

            detail_resp = client.get(f"/api/analysis/{self.DONE_ID}")
            self.assertEqual(detail_resp.status_code, 200, detail_resp.text)
            detail = detail_resp.json()
            self.assertEqual(detail["status"], "done")
            self.assertEqual(detail["filename"], "clip.mp4")
            self.assertEqual(detail["summary"]["frames_processed"], 10)
            self.assertEqual(len(detail["events"]), 1)
            event = detail["events"][0]
            self.assertEqual(event["behavior"], "phone_use")
            self.assertEqual(event["track_id"], 1)
            self.assertTrue(event["timestamp"].startswith("2026-12-09T11:00:00"))

            # A job a crashed run left in progress is listed as failed, not lost.
            stale = client.get(f"/api/analysis/{self.STALE_ID}").json()
            self.assertEqual(stale["status"], "failed")
            self.assertIn("restart", stale["error"])


class TestTranscodeCommand(unittest.TestCase):
    """libopenh264 rejects x264-only flags, so the command must differ."""

    def test_x264_uses_preset_and_crf(self):
        from server import _ffmpeg_transcode_command

        cmd = _ffmpeg_transcode_command("ffmpeg", "in.mp4", "libx264", "out.part")
        self.assertEqual(cmd[cmd.index("-c:v") + 1], "libx264")
        self.assertIn("-preset", cmd)
        self.assertIn("-crf", cmd)
        self.assertEqual(cmd[-1], "out.part")

    def test_openh264_uses_bitrate_not_x264_flags(self):
        from server import _ffmpeg_transcode_command

        cmd = _ffmpeg_transcode_command("ffmpeg", "in.mp4", "libopenh264", "out.part")
        self.assertEqual(cmd[cmd.index("-c:v") + 1], "libopenh264")
        self.assertNotIn("-preset", cmd)
        self.assertNotIn("-crf", cmd)
        self.assertIn("-b:v", cmd)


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
