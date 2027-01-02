"""Tests for the web frame service (fake pipeline; no models/GPU needed).

Run: python -m unittest discover -s tests -v
"""

import sys
import unittest
from pathlib import Path
from unittest import mock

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

    def test_payload_carries_live_suspicious_scores(self):
        service = FrameService(
            FakePipeline(),
            thresholds={"suspicious_threshold": 70},
            record_enabled=False,
        )
        payload = service.process(self.frame, seq=1, now_perf=100.0)
        # One tracked person, no suspicious signal yet in this frame.
        self.assertEqual(payload["suspicious_scores"], {"7": 0})
        self.assertEqual(payload["suspicious_threshold"], 70)
        # The same score and a readable activity sit on the person for the box label.
        self.assertEqual(payload["people"][0]["score"], 0)
        self.assertEqual(payload["people"][0]["activity"], "")

    def test_overlay_label_helpers(self):
        from src.overlay import describe_tags, score_level

        self.assertEqual(describe_tags("PHONE TALK"), "Phone use, Talking")
        self.assertEqual(describe_tags("NEW"), "NEW")
        self.assertEqual(
            [score_level(s) for s in (24, 25, 49, 50)], ["low", "mid", "mid", "high"]
        )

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

    def test_records_the_analyzed_frame_not_the_newest(self):
        analyzed = np.full_like(self.frame, 7)
        service = FrameService(FakeAsyncPipeline(), thresholds={}, record_enabled=False)
        service.record_enabled = True
        recorded = []
        service._record = lambda detections, frame, *rest: recorded.append(frame)
        service.submit(analyzed, now_perf=100.0)
        result = service.poll_result(-1)
        result.frame = analyzed
        service.submit(self.frame, now_perf=100.1)  # a newer frame arrives meanwhile
        service.apply_result(result)
        self.assertIs(recorded[0], analyzed)

    def test_faint_phone_box_does_not_count_as_use(self):
        from app import _apply_pipeline_result
        from src.models import DetectionBox
        from src.tracking import TrackManager

        result = FakePipeline().process_frame(1, self.frame, submitted_at=1.0)
        result.detector_ran = True
        box = np.array([140, 80, 160, 100], dtype=np.float32)
        # Any box that gets through counts as near: only the confidence filter decides.
        near = mock.patch("app.phone_near_person", lambda kp, bbox, boxes, **kw: (bool(boxes), 0.0))
        with near:
            for conf, expected in ((0.2, False), (0.5, True)):
                tracks = TrackManager()
                result.phones = [DetectionBox(bbox=box, conf=conf, label="cell phone", class_id=67)]
                _apply_pipeline_result(tracks, result, {"phone_use_conf": 0.35}, 0.5)
                self.assertEqual(tracks.get(7).phone_samples[-1].near, expected)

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
