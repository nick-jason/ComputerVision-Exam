"""Tests for the O2 pipeline engine (synchronous stages + worker thread).

Uses fake engines so no models/GPU are needed.
Run: python -m unittest discover -s tests -v
"""

import sys
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.models import DetectionBox, PoseDetection  # noqa: E402
from src.pipeline import PipelineEngine  # noqa: E402


class FakePose:
    def infer(self, frame):
        kpts = np.zeros((17, 3), dtype=np.float32)
        kpts[:, 2] = 0.9
        kpts[:, 0] = np.linspace(40, 56, 17)
        kpts[:, 1] = np.linspace(30, 46, 17)
        return [
            PoseDetection(
                track_id=1,
                bbox=np.array([10, 10, 60, 60], dtype=np.float32),
                conf=0.9,
                keypoints=kpts,
            )
        ]


class FakeDetector:
    calls = 0

    def infer(self, frame):
        FakeDetector.calls += 1
        return [
            DetectionBox(
                bbox=np.array([20, 20, 30, 40], dtype=np.float32),
                conf=0.5,
                label="cell phone",
                class_id=67,
            )
        ]


class FakeFace:
    calls = 0

    def detect_crop(self, crop):
        FakeFace.calls += 1
        return SimpleNamespace(mar=0.3)


class TestPipeline(unittest.TestCase):
    def setUp(self):
        FakeDetector.calls = 0
        FakeFace.calls = 0
        self.frame = np.zeros((64, 64, 3), dtype=np.uint8)

    def test_process_frame_cadence(self):
        pipe = PipelineEngine(
            FakePose(), FakeDetector(), FakeFace(),
            detect_every_n=2, face_hz=15.0, max_face_tracks=1,
        )
        r1 = pipe.process_frame(1, self.frame, submitted_at=100.0)
        self.assertFalse(r1.detector_ran)  # processed #1 of every-2 cadence
        self.assertEqual(r1.faces, {1: 0.3})  # first frame: face attempted
        self.assertEqual(len(r1.poses), 1)

        r2 = pipe.process_frame(2, self.frame, submitted_at=100.01)
        self.assertTrue(r2.detector_ran)  # processed #2
        self.assertEqual(len(r2.phones), 1)
        self.assertEqual(r2.faces, {})  # face cadence not yet due

    def test_worker_latest_wins_and_stops(self):
        pipe = PipelineEngine(FakePose(), FakeDetector(), FakeFace()).start()
        try:
            for seq in range(5):
                pipe.submit(seq, self.frame, submitted_at=float(seq))
            deadline = time.perf_counter() + 3.0
            latest = None
            while time.perf_counter() < deadline:
                latest = pipe.latest()
                if latest is not None and latest.seq >= 4:
                    break
                time.sleep(0.01)
            self.assertIsNotNone(latest)
            self.assertGreaterEqual(latest.seq, 4)
            self.assertIsNone(pipe.error)
        finally:
            self.assertTrue(pipe.stop(timeout=3.0))


class TestEnginePath(unittest.TestCase):
    def test_matches_imgsz_and_cuda_only(self):
        import tempfile

        from src.models import engine_path

        with tempfile.TemporaryDirectory() as tmp:
            pt = Path(tmp) / "yolo26n-pose.pt"
            (Path(tmp) / "yolo26n-pose-640.engine").touch()
            self.assertEqual(engine_path(str(pt), 640, "cuda:0"), str(Path(tmp) / "yolo26n-pose-640.engine"))
            self.assertIsNone(engine_path(str(pt), 480, "cuda:0"))  # size mismatch -> .pt
            self.assertIsNone(engine_path(str(pt), 640, "cpu"))
            self.assertIsNone(engine_path(str(Path(tmp) / "x.onnx"), 640, "cuda:0"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
