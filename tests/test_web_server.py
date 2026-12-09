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
            "snapshot_path": "",
            "clip_path": "",
        }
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
