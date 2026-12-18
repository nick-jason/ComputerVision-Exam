"""Tests for offline video analysis (fake pipeline, real cv2 encode/decode).

Run: python -m unittest discover -s tests -v
"""

import sys
import tempfile
import unittest
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.models import PoseDetection  # noqa: E402
from src.pipeline import PipelineResult  # noqa: E402
from src.web.analysis import AnalysisCancelled, analyze_video_file  # noqa: E402

BASE = np.array(
    [
        [150, 90], [140, 85], [160, 85], [130, 90], [170, 90],
        [100, 110], [200, 110], [90, 160], [210, 160],
        [95, 210], [205, 210], [120, 210], [180, 210],
        [125, 260], [175, 260], [130, 310], [170, 310],
    ],
    dtype=np.float64,
)


class ShiftingPipeline:
    """Fake pipeline: the person translates right every processed frame."""

    def process_frame(self, seq, frame, submitted_at=None):
        shift = (int(seq) - 1) * 20.0
        kpts = BASE.copy()
        kpts[:, 0] += shift
        kpts = np.column_stack([kpts, np.full(len(kpts), 0.92)])
        return PipelineResult(
            seq=int(seq),
            submitted_at=float(submitted_at or 0.0),
            finished_at=float(submitted_at or 0.0),
            pose_ms=1.0,
            total_ms=1.0,
            poses=[
                PoseDetection(
                    track_id=1,
                    bbox=np.array(
                        [50 + shift, 50, 250 + shift, 320], dtype=np.float32
                    ),
                    conf=0.9,
                    keypoints=kpts.astype(np.float32),
                )
            ],
            phones=[],
            detector_ran=False,
            detect_ms=0.0,
            faces={},
        )


def write_video(path: Path, frames: int = 30, fps: float = 10.0) -> Path:
    writer = cv2.VideoWriter(
        str(path), cv2.VideoWriter_fourcc(*"mp4v"), fps, (64, 64)
    )
    assert writer.isOpened()
    for _ in range(frames):
        writer.write(np.zeros((64, 64, 3), dtype=np.uint8))
    writer.release()
    return path


class TestAnalyzeVideoFile(unittest.TestCase):
    def test_analyze_collects_events_and_summary(self):
        with tempfile.TemporaryDirectory() as tmp:
            video = write_video(Path(tmp) / "clip.mp4")
            collected = []
            summary, payloads = analyze_video_file(
                video,
                ShiftingPipeline(),
                thresholds={},
                track_cfg={"window_s": 10.0, "stale_s": 2.0},
                events_cfg={"onset_s": {"body_motion": 0.5, "head_motion": 0.5}},
                target_fps=10.0,
                on_event=collected.append,
            )
            self.assertEqual(summary["frames_processed"], 30)
            self.assertGreaterEqual(summary["duration_s"], 2.8)
            self.assertTrue(payloads, "expected at least one finished event")
            self.assertEqual(collected, payloads)
            behaviors = {b for p in payloads for b in p["behavior"].split("+")}
            self.assertTrue(behaviors & {"body_motion", "head_motion"}, behaviors)
            self.assertIn("body_motion", summary["by_behavior"])
            self.assertNotIn("suspicious", payloads[0])  # no scoring config

    def test_overlapping_events_of_one_person_become_one_row(self):
        with tempfile.TemporaryDirectory() as tmp:
            video = write_video(Path(tmp) / "clip.mp4")
            summary, payloads = analyze_video_file(
                video,
                ShiftingPipeline(),
                thresholds={},
                track_cfg={"window_s": 10.0, "stale_s": 2.0},
                events_cfg={"onset_s": {"body_motion": 0.5, "head_motion": 0.5}},
                target_fps=10.0,
            )
            # Rows for the same track never overlap in time.
            rows = sorted(payloads, key=lambda p: p["timestamp"])
            for a, b in zip(rows, rows[1:]):
                self.assertLessEqual(a["ended_at"], b["timestamp"])
            # Counts stay per behavior even when rows are merged.
            if {"body_motion", "head_motion"} <= set(summary["by_behavior"]):
                self.assertEqual(len(payloads), 1)
                self.assertEqual(
                    set(payloads[0]["behavior"].split("+")), set(summary["by_behavior"])
                )

    def test_flags_events_of_people_over_the_threshold(self):
        with tempfile.TemporaryDirectory() as tmp:
            video = write_video(Path(tmp) / "clip.mp4")
            summary, payloads = analyze_video_file(
                video,
                ShiftingPipeline(),
                thresholds={},
                track_cfg={"window_s": 10.0, "stale_s": 2.0},
                events_cfg={"onset_s": {"body_motion": 0.5, "head_motion": 0.5}},
                target_fps=10.0,
                suspicion={
                    "rates": {"body_motion": 10, "head_motion": 10},
                    "threshold": 2.5,
                    "half_life_s": 120,
                },
            )
            self.assertTrue(payloads)
            self.assertTrue(all(p["suspicious"] for p in payloads))
            self.assertEqual(summary["flagged"], len(payloads))

            # A low rate stays below the threshold: rows exist but are not flagged.
            low_summary, low = analyze_video_file(
                video,
                ShiftingPipeline(),
                thresholds={},
                track_cfg={"window_s": 10.0, "stale_s": 2.0},
                events_cfg={"onset_s": {"body_motion": 0.5, "head_motion": 0.5}},
                target_fps=10.0,
                suspicion={
                    "rates": {"body_motion": 0.1, "head_motion": 0.1},
                    "threshold": 2.5,
                    "half_life_s": 120,
                },
            )
            self.assertTrue(low)
            self.assertFalse(any(p["suspicious"] for p in low))
            self.assertEqual(low_summary["flagged"], 0)

    def test_analyze_writes_annotated_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            video = write_video(Path(tmp) / "clip.mp4")
            out = Path(tmp) / "out.mp4"
            summary, _payloads = analyze_video_file(
                video,
                ShiftingPipeline(),
                thresholds={},
                track_cfg={"window_s": 10.0, "stale_s": 2.0},
                target_fps=10.0,
                output_path=out,
            )
            self.assertEqual(summary["frames_processed"], 30)
            self.assertTrue(out.is_file())
            capture = cv2.VideoCapture(str(out))
            try:
                ok, frame = capture.read()
                self.assertTrue(ok)
                self.assertIsNotNone(frame)
                self.assertGreaterEqual(int(capture.get(cv2.CAP_PROP_FRAME_COUNT)), 20)
            finally:
                capture.release()

    def test_should_cancel_stops_analysis(self):
        with tempfile.TemporaryDirectory() as tmp:
            video = write_video(Path(tmp) / "clip.mp4")
            calls = {"n": 0}

            def should_cancel():
                calls["n"] += 1
                return calls["n"] > 3

            with self.assertRaises(AnalysisCancelled):
                analyze_video_file(
                    video,
                    ShiftingPipeline(),
                    thresholds={},
                    track_cfg={"window_s": 10.0, "stale_s": 2.0},
                    should_cancel=should_cancel,
                )

    def test_max_duration_enforced_while_processing(self):
        # Browser WebM often reports no frame count, so the upload-time check
        # is skipped; the limit must still hold during processing.
        with tempfile.TemporaryDirectory() as tmp:
            video = write_video(Path(tmp) / "clip.mp4")  # 3 s at 10 fps
            out = Path(tmp) / "out.mp4"
            with self.assertRaisesRegex(ValueError, "too long"):
                analyze_video_file(
                    video,
                    ShiftingPipeline(),
                    thresholds={},
                    track_cfg={"window_s": 10.0, "stale_s": 2.0},
                    output_path=out,
                    max_duration_s=1.0,
                )
            self.assertFalse(out.exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
