"""API tests for the web server's event-log endpoints (fake service, no
models/GPU/camera). Run: python -m unittest discover -s tests -v
"""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient  # noqa: E402

from server import create_app  # noqa: E402
from src.web.auth import UserStore  # noqa: E402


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


if __name__ == "__main__":
    unittest.main(verbosity=2)
