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


class TestOnnxPath(unittest.TestCase):
    def test_matches_imgsz_and_prefers_fp16(self):
        import tempfile

        from src.models import onnx_path

        with tempfile.TemporaryDirectory() as tmp:
            pt = Path(tmp) / "yolo26n-pose.pt"
            fp16 = Path(tmp) / "yolo26n-pose-640-fp16.onnx"
            fp16.touch()
            (Path(tmp) / "yolo26n-pose-640-fp32.onnx").touch()
            self.assertEqual(onnx_path(str(pt), 640), str(fp16))
            self.assertIsNone(onnx_path(str(pt), 480))  # size mismatch -> .pt
            self.assertIsNone(onnx_path(str(fp16), 640))  # already explicit .onnx

    def test_fp32_used_when_no_fp16(self):
        import tempfile

        from src.models import onnx_path

        with tempfile.TemporaryDirectory() as tmp:
            pt = Path(tmp) / "yolo26n.pt"
            fp32 = Path(tmp) / "yolo26n-960-fp32.onnx"
            fp32.touch()
            self.assertEqual(onnx_path(str(pt), 960), str(fp32))

    def test_target_names_include_precision(self):
        from src.models import onnx_target

        self.assertEqual(
            onnx_target("models/yolo26n-pose.pt", 640, half=True),
            Path("models/yolo26n-pose-640-fp16.onnx"),
        )
        self.assertEqual(
            onnx_target("models/yolo26n.pt", 960, half=False),
            Path("models/yolo26n-960-fp32.onnx"),
        )


def _fake_model_class(fail_suffixes=()):
    class FakeModel:
        def __init__(self, weights=None, device=None, imgsz=None, **kwargs):
            self.weights = str(weights)
            if fail_suffixes and self.weights.endswith(fail_suffixes):
                raise RuntimeError("broken artifact")

        def warmup(self):
            pass

    return FakeModel


class TestLoadModelOptimization(unittest.TestCase):
    def _setup_files(self, tmp, *names):
        for name in names:
            (Path(tmp) / name).touch()
        return str(Path(tmp) / "yolo26n-pose.pt")

    def test_prefers_onnx_over_pt(self):
        import tempfile

        from app import _load_model

        with tempfile.TemporaryDirectory() as tmp:
            pt = self._setup_files(tmp, "yolo26n-pose-640-fp16.onnx")
            model = _load_model(_fake_model_class(), pt, device="cpu", imgsz=640)
            self.assertTrue(model.weights.endswith("-640-fp16.onnx"), model.weights)

    def test_falls_back_to_pt_when_onnx_broken(self):
        import tempfile

        from app import _load_model

        with tempfile.TemporaryDirectory() as tmp:
            pt = self._setup_files(tmp, "yolo26n-pose-640-fp16.onnx")
            model = _load_model(
                _fake_model_class(fail_suffixes=(".onnx",)), pt, device="cpu", imgsz=640
            )
            self.assertTrue(model.weights.endswith(".pt"), model.weights)

    def test_prefers_engine_over_onnx_on_cuda(self):
        import tempfile

        from app import _load_model

        with tempfile.TemporaryDirectory() as tmp:
            pt = self._setup_files(
                tmp, "yolo26n-pose-640.engine", "yolo26n-pose-640-fp16.onnx"
            )
            model = _load_model(
                _fake_model_class(), pt, device="cuda:0", imgsz=640
            )
            self.assertTrue(model.weights.endswith(".engine"), model.weights)


if __name__ == "__main__":
    unittest.main(verbosity=2)
