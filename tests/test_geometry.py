"""Synthetic-keypoint tests for geometry, tracking, and M2 behavior rules.

Run from the project root:
    python -m unittest discover -s tests -v
or:
    python tests/test_geometry.py
"""

import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.behaviors import body_motion, hand_to_body, head_motion  # noqa: E402
from src.geometry import head_yaw_proxy, point, shoulder_width, torso_center  # noqa: E402
from src.models import PoseDetection  # noqa: E402
from src.tracking import TrackManager  # noqa: E402

# Base skeleton: shoulder width = 100 px, torso center = (150, 160).
BASE = np.array(
    [
        [150, 90],   # nose
        [140, 85],   # left eye
        [160, 85],   # right eye
        [130, 90],   # left ear
        [170, 90],   # right ear
        [100, 110],  # left shoulder
        [200, 110],  # right shoulder
        [90, 160],   # left elbow
        [210, 160],  # right elbow
        [95, 210],   # left wrist
        [205, 210],  # right wrist
        [120, 210],  # left hip
        [180, 210],  # right hip
        [125, 260],  # left knee
        [175, 260],  # right knee
        [130, 310],  # left ankle
        [170, 310],  # right ankle
    ],
    dtype=np.float64,
)


def make_detection(overrides=None, shift=(0.0, 0.0), track_id=1, conf=0.92):
    kpts = BASE.copy()
    kpts[:, 0] += shift[0]
    kpts[:, 1] += shift[1]
    for idx, (x, y) in (overrides or {}).items():
        kpts[idx] = [x, y]
    kpts = np.column_stack([kpts, np.full(len(kpts), conf)])
    bbox = np.array([50 + shift[0], 50 + shift[1], 250 + shift[0], 320 + shift[1]], dtype=np.float32)
    return PoseDetection(track_id=track_id, bbox=bbox, conf=0.9, keypoints=kpts.astype(np.float32))


def shifted_head(dx):
    return {i: (BASE[i][0] + dx, BASE[i][1]) for i in (0, 1, 2, 3, 4)}


class TestGeometry(unittest.TestCase):
    def test_shoulder_width_and_torso_center(self):
        det = make_detection()
        self.assertAlmostEqual(shoulder_width(det.keypoints), 100.0)
        center = torso_center(det.keypoints)
        self.assertAlmostEqual(float(center[0]), 150.0)
        self.assertAlmostEqual(float(center[1]), 160.0)

    def test_low_confidence_keypoint_is_missing(self):
        det = make_detection()
        det.keypoints[5, 2] = 0.2  # left shoulder -> hip fallback (width 60)
        self.assertIsNone(point(det.keypoints, 5))
        self.assertAlmostEqual(shoulder_width(det.keypoints), 60.0)

    def test_head_yaw_proxy(self):
        self.assertAlmostEqual(head_yaw_proxy(make_detection().keypoints), 0.0)
        turned = make_detection(overrides={0: (170, 90)})
        self.assertAlmostEqual(head_yaw_proxy(turned.keypoints), 0.5)


class TestMotionRules(unittest.TestCase):
    def _track(self, samples):
        """samples: list of (timestamp, detection)."""
        manager = TrackManager(window_s=3.0, stale_s=2.0)
        for ts, det in samples:
            manager.update([det], now=ts)
        return manager.get(1)

    def test_head_motion_detected(self):
        # Head keeps moving right for 1.5 s (15px per 0.3 s step).
        state = self._track(
            [
                (i * 0.3, make_detection(overrides=shifted_head(i * 15)))
                for i in range(6)
            ]
        )
        result = head_motion(state)
        self.assertTrue(result.active)
        self.assertAlmostEqual(result.score, 0.15, places=2)

    def test_static_person_no_motion(self):
        det = make_detection()
        state = self._track([(0.0, det), (0.3, det), (0.6, det)])
        self.assertFalse(head_motion(state).active)
        self.assertFalse(body_motion(state).active)

    def test_body_motion_detected(self):
        # Whole body keeps shifting right for 1.5 s (10px per 0.3 s step).
        state = self._track(
            [(i * 0.3, make_detection(shift=(i * 10, 0))) for i in range(6)]
        )
        result = body_motion(state)
        self.assertTrue(result.active)

    def test_short_head_movement_excluded(self):
        # A quick head flick at 0.6 s, back by 0.9 s: at the moment right
        # after the flick the current window shows displacement, but the
        # movement was not sustained, so it must not register.
        state = self._track(
            [
                (0.0, make_detection()),
                (0.3, make_detection()),
                (0.6, make_detection(overrides=shifted_head(25))),
                (0.9, make_detection()),
            ]
        )
        self.assertFalse(head_motion(state).active)

    def test_short_body_movement_excluded(self):
        state = self._track(
            [
                (0.0, make_detection()),
                (0.3, make_detection()),
                (0.6, make_detection(shift=(30, 0))),
                (0.9, make_detection()),
            ]
        )
        self.assertFalse(body_motion(state).active)

    def test_hand_to_body_detected_after_hold(self):
        near = {9: (150, 165)}  # left wrist next to torso center (150, 160)
        state = self._track(
            [
                (0.0, make_detection()),
                (0.5, make_detection(overrides=near)),
                (1.0, make_detection(overrides=near)),
                (1.5, make_detection(overrides=near)),
            ]
        )
        result = hand_to_body(state)
        self.assertTrue(result.active)

    def test_hand_detected_with_low_confidence_wrist(self):
        # Wrist partly occluded by the torso/phone: confidence 0.35, below
        # the usual 0.5 body threshold but accepted for wrists in this rule.
        def near_det():
            det = make_detection(overrides={9: (150, 165)})
            det.keypoints[9, 2] = 0.35
            return det

        state = self._track(
            [
                (0.0, make_detection()),
                (0.5, near_det()),
                (1.0, near_det()),
                (1.5, near_det()),
            ]
        )
        self.assertTrue(hand_to_body(state).active)

    def test_hand_far_from_body_inactive(self):
        # Wrists held well away from the torso/shoulders/hips (~0.8x shoulder
        # width from the nearest target). Note the base pose's wrists at
        # (95, 210)/(205, 210) would NOT qualify as "far": they are only
        # 25px (0.25x shoulder width) from the hips, so hand-to-body
        # correctly fires for hands resting at the sides.
        far = {9: (30, 150), 10: (270, 150)}
        det = make_detection(overrides=far)
        state = self._track([(0.0, det), (0.5, det), (1.0, det), (1.5, det)])
        self.assertFalse(hand_to_body(state).active)

    def test_stale_track_pruned(self):
        manager = TrackManager(window_s=3.0, stale_s=2.0)
        manager.update([make_detection()], now=0.0)
        self.assertEqual(len(manager), 1)
        manager.update([], now=5.0)
        self.assertEqual(len(manager), 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
