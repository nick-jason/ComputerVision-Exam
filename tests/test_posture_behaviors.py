"""Synthetic tests for sleeping and walking posture/behavior rules.

Run: python -m unittest discover -s tests -v
"""

import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.behaviors import sleeping, walking  # noqa: E402
from src.models import PoseDetection  # noqa: E402
from src.tracking import TrackManager  # noqa: E402

BASE = np.array(
    [
        [150, 90], [140, 85], [160, 85], [130, 90], [170, 90],
        [100, 110], [200, 110], [90, 160], [210, 160],
        [95, 210], [205, 210], [120, 210], [180, 210],
        [125, 260], [175, 260], [130, 310], [170, 310],
    ],
    dtype=np.float64,
)

LYING_OVERRIDES = {5: (100, 150), 6: (200, 150), 11: (260, 160), 12: (360, 160)}
HEAD_DOWN_OVERRIDES = {
    0: (150, 140), 1: (140, 132), 2: (160, 132), 3: (130, 138), 4: (170, 138),
}


def make_detection(shift=(0.0, 0.0), overrides=None):
    kpts = BASE.copy()
    kpts[:, 0] += shift[0]
    kpts[:, 1] += shift[1]
    for idx, (x, y) in (overrides or {}).items():
        kpts[idx] = [x, y]
    kpts = np.column_stack([kpts, np.full(len(kpts), 0.92)])
    bbox = np.array(
        [50 + shift[0], 50 + shift[1], 250 + shift[0], 320 + shift[1]], dtype=np.float32
    )
    return PoseDetection(
        track_id=1, bbox=bbox, conf=0.9, keypoints=kpts.astype(np.float32)
    )


def build_state(samples):
    manager = TrackManager(window_s=10.0, stale_s=10.0)
    for t, det in samples:
        manager.update([det], now=t)
    return manager.get(1)


def ankle_overrides(shift_x, phase):
    """Alternating stride: feet swap front/back order each step."""
    if phase == 0:
        left = (165 + shift_x, 285)
        right = (135 + shift_x, 310)
    else:
        left = (95 + shift_x, 310)
        right = (205 + shift_x, 285)
    return {15: left, 16: right}


class TestSleeping(unittest.TestCase):
    def test_lying_still_detected(self):
        samples = [(i * 0.5, make_detection(overrides=LYING_OVERRIDES)) for i in range(13)]
        result = sleeping(build_state(samples))
        self.assertTrue(result.active, result.detail)
        self.assertIn("lying", result.detail)

    def test_head_down_still_detected(self):
        samples = [(i * 0.5, make_detection(overrides=HEAD_DOWN_OVERRIDES)) for i in range(13)]
        result = sleeping(build_state(samples))
        self.assertTrue(result.active, result.detail)
        self.assertIn("head_down", result.detail)

    def test_upright_still_is_not_sleeping(self):
        samples = [(i * 0.5, make_detection()) for i in range(13)]
        self.assertFalse(sleeping(build_state(samples)).active)

    def test_moving_head_down_is_not_sleeping(self):
        samples = [
            (i * 0.5, make_detection(shift=(i * 15.0, 0.0), overrides=HEAD_DOWN_OVERRIDES))
            for i in range(13)
        ]
        self.assertFalse(sleeping(build_state(samples)).active)

    def test_posture_must_be_sustained(self):
        samples = []
        for i in range(13):
            overrides = HEAD_DOWN_OVERRIDES if i >= 7 else None
            samples.append((i * 0.5, make_detection(overrides=overrides)))
        self.assertFalse(sleeping(build_state(samples)).active)


def face_hidden(det):
    """Head on folded arms: no face keypoints, elbows at shoulder level."""
    det.keypoints[0:5, 2] = 0.0
    det.keypoints[7][:2] = det.keypoints[5][:2] + (-30, 5)
    det.keypoints[8][:2] = det.keypoints[6][:2] + (30, 5)
    return det


class TestHeadOnDesk(unittest.TestCase):
    def test_still_with_hidden_face_is_sleeping(self):
        samples = [(i * 0.5, face_hidden(make_detection())) for i in range(13)]
        result = sleeping(build_state(samples))
        self.assertTrue(result.active, result.detail)
        self.assertIn("head_on_desk", result.detail)

    def test_moving_with_hidden_face_is_not_sleeping(self):
        samples = [
            (i * 0.5, face_hidden(make_detection(shift=(i * 15.0, 0.0)))) for i in range(13)
        ]
        self.assertFalse(sleeping(build_state(samples)).active)

    def test_back_to_camera_with_arms_down_is_not_sleeping(self):
        samples = []
        for i in range(13):
            det = make_detection()
            det.keypoints[0:5, 2] = 0.0
            det.keypoints[7][1] = det.keypoints[8][1] = 190
            samples.append((i * 0.5, det))
        self.assertFalse(sleeping(build_state(samples)).active)


class TestWalking(unittest.TestCase):
    def test_walking_across_detected(self):
        samples = []
        for i in range(13):  # t = 0 .. 3.6 step 0.3
            t = i * 0.3
            shift_x = t * 84.0
            samples.append((t, make_detection(shift=(shift_x, 0.0), overrides=ankle_overrides(shift_x, i % 2))))
        result = walking(build_state(samples))
        self.assertTrue(result.active, result.detail)

    def test_walking_in_place_detected(self):
        samples = []
        for i in range(13):
            t = i * 0.3
            samples.append((t, make_detection(overrides=ankle_overrides(0.0, i % 2))))
        result = walking(build_state(samples))
        self.assertTrue(result.active, result.detail)

    def test_standing_still_is_not_walking(self):
        samples = [(i * 0.3, make_detection()) for i in range(13)]
        self.assertFalse(walking(build_state(samples)).active)

    def test_brief_step_then_stop_is_not_walking(self):
        samples = []
        for i in range(13):
            t = i * 0.3
            moving_t = min(t, 0.9)
            shift_x = moving_t * 84.0
            phase = (i % 2) if t <= 0.9 else 1
            samples.append((t, make_detection(shift=(shift_x, 0.0), overrides=ankle_overrides(shift_x, phase))))
        self.assertFalse(walking(build_state(samples)).active)


if __name__ == "__main__":
    unittest.main(verbosity=2)
