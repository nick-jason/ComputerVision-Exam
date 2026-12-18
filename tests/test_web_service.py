"""Tests for the web frame service (fake pipeline; no models/GPU needed).

Run: python -m unittest discover -s tests -v
"""

import sys
import unittest
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.models import PoseDetection  # noqa: E402
from src.pipeline import PipelineResult  # noqa: E402
from src.web.service import FrameService, decode_jpeg  # noqa: E402


class FakePipeline:
    """Minimal stand-in with the PipelineEngine.process_frame contract."""

    def process_frame(self, seq, frame, submitted_at=None):
        kpts = np.zeros((17, 3), dtype=np.float32)
        kpts[:, 2] = 0.9
        # Shoulders/hips spread so geometry helpers have a scale reference.
        kpts[5] = (100, 110, 0.9)
        kpts[6] = (200, 110, 0.9)
        kpts[11] = (115, 200, 0.9)
        kpts[12] = (185, 200, 0.9)
        kpts[0] = (150, 90, 0.9)
        return PipelineResult(
            seq=int(seq),
            submitted_at=float(submitted_at or 0.0),
            finished_at=float(submitted_at or 0.0),
            pose_ms=12.5,
            total_ms=15.0,
            poses=[
                PoseDetection(
                    track_id=7,
                    bbox=np.array([80, 40, 220, 260], dtype=np.float32),
                    conf=0.91,
                    keypoints=kpts,
                )
            ],
            phones=[],
            detector_ran=False,
            detect_ms=0.0,
            faces={7: 0.05},
        )


class FakeAsyncPipeline:
    """submit() computes immediately and keeps only the latest result."""

    def __init__(self):
        self._sync = FakePipeline()
        self._latest = None
        self.dropped = 0

    def submit(self, seq, frame, submitted_at=None):
        self._latest = self._sync.process_frame(seq, frame, submitted_at=submitted_at)

    def latest(self):
        return self._latest


class TestFrameService(unittest.TestCase):
    def setUp(self):
        self.frame = np.zeros((480, 640, 3), dtype=np.uint8)

    def test_process_returns_wire_payload(self):
        service = FrameService(FakePipeline(), thresholds={}, record_enabled=False)
        payload = service.process(self.frame, seq=3, now_perf=100.0)
        self.assertEqual(payload["type"], "result")
        self.assertEqual(payload["seq"], 3)
        self.assertEqual(payload["width"], 640)
        self.assertEqual(payload["height"], 480)
        self.assertEqual(payload["infer_ms"], 12.5)
        self.assertEqual(len(payload["people"]), 1)
        person = payload["people"][0]
        self.assertEqual(person["track_id"], 7)
        self.assertEqual(person["bbox"], [80, 40, 220, 260])
        self.assertEqual(len(person["keypoints"]), 17)
        self.assertFalse(payload["record_enabled"])
        self.assertFalse(payload["recording"])
        self.assertEqual(payload["phones"], [])

    def test_async_submit_poll_apply_latest_wins(self):
        service = FrameService(FakeAsyncPipeline(), thresholds={}, record_enabled=False)
        service.submit(self.frame, now_perf=100.0)
        first = service.poll_result(-1)
        self.assertIsNotNone(first)

        service.submit(self.frame, now_perf=100.1)
        second = service.poll_result(first.seq)
        self.assertIsNotNone(second)
        self.assertGreater(second.seq, first.seq)
        self.assertIsNone(service.poll_result(second.seq))

        payload = service.apply_result(second)
        self.assertEqual(payload["seq"], second.seq)
        self.assertEqual(len(payload["people"]), 1)
        self.assertEqual(payload["dropped"], 0)

    def test_every_submitted_frame_reaches_the_clip_buffer(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            service = FrameService(
                FakeAsyncPipeline(), thresholds={}, record_enabled=True, output_dir=tmp
            )
            for i in range(5):
                service.submit(self.frame, now_perf=100.0 + i * 0.1)
            # Only one result was ever applied, yet all five frames are buffered.
            service.apply_result(service.poll_result(-1))
            self.assertEqual(len(service.recorder._ring), 5)
            service.close()

    def test_showcase_mode_persists_nothing(self):
        # record_enabled=False (showcase): recorder/logger stay inert and
        # no output directory is created by processing a frame.
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "showcase"
            service = FrameService(
                FakePipeline(), thresholds={}, record_enabled=False, output_dir=str(out_dir)
            )
            service.process(self.frame, seq=1, now_perf=100.0)
            self.assertFalse(service.recorder.enabled)
            self.assertFalse(service.event_logger.enabled)
            self.assertFalse(out_dir.exists())
            service.close()

    def test_payload_reports_suspicion_points(self):
        service = FrameService(FakePipeline(), thresholds={}, suspicion={"rates": {}})
        payload = service.process(self.frame, seq=1, now_perf=100.0)
        self.assertEqual(payload["suspicion_threshold"], 3.0)
        self.assertTrue(payload["people"])
        self.assertEqual([p["suspicion"] for p in payload["people"]], [0.0] * len(payload["people"]))

    def test_decode_jpeg_roundtrip_and_garbage(self):
        ok, encoded = cv2.imencode(".jpg", self.frame)
        self.assertTrue(ok)
        decoded = decode_jpeg(encoded.tobytes())
        self.assertIsNotNone(decoded)
        self.assertEqual(decoded.shape, self.frame.shape)
        self.assertIsNone(decode_jpeg(b"not a jpeg"))
        self.assertIsNone(decode_jpeg(b""))


if __name__ == "__main__":
    unittest.main(verbosity=2)
