"""Synthetic tests for M3 behaviors: phone use, talking, interaction.

Run from the project root:
    python -m unittest discover -s tests -v
"""

import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.behaviors import interaction_pairs, phone_near_person, phone_use, talking  # noqa: E402
from src.geometry import head_size, mouth_aspect_ratio  # noqa: E402
from src.models import DetectionBox, PoseDetection  # noqa: E402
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


def make_detection(track_id=1, shift=(0.0, 0.0), mirror_shoulders=False, overrides=None):
    kpts = BASE.copy()
    kpts[:, 0] += shift[0]
    kpts[:, 1] += shift[1]
    if mirror_shoulders:
        # Right shoulder now appears on the left: shoulder vector points -x.
        kpts[5][0], kpts[6][0] = BASE[6][0] + shift[0], BASE[5][0] + shift[0]
    for idx, (x, y) in (overrides or {}).items():
        kpts[idx] = [x, y]
    kpts = np.column_stack([kpts, np.full(len(kpts), 0.92)])
    bbox = np.array(
        [50 + shift[0], 50 + shift[1], 250 + shift[0], 320 + shift[1]], dtype=np.float32
    )
    return PoseDetection(
        track_id=track_id, bbox=bbox, conf=0.9, keypoints=kpts.astype(np.float32)
    )


def phone_box(cx, cy):
    return DetectionBox(
        bbox=np.array([cx - 15, cy - 15, cx + 15, cy + 15], dtype=np.float32),
        conf=0.8,
        label="cell phone",
        class_id=67,
    )


class TestPhoneGeometry(unittest.TestCase):
    def test_head_size_is_ear_width(self):
        self.assertAlmostEqual(head_size(make_detection().keypoints), 40.0)

    def test_phone_near_wrist(self):
        det = make_detection()
        near, score = phone_near_person(det.keypoints, det.bbox, [phone_box(110, 205)])
        self.assertTrue(near)
        self.assertLess(score, 0.6)

    def test_phone_near_head(self):
        det = make_detection()
        near, _ = phone_near_person(det.keypoints, det.bbox, [phone_box(155, 100)])
        self.assertTrue(near)

    def test_phone_inside_bbox_but_far_from_head_and_hands(self):
        det = make_detection()
        # Bottom corner of the person bbox: far from head, torso, wrists, elbows.
        near, score = phone_near_person(det.keypoints, det.bbox, [phone_box(230, 290)])
        self.assertFalse(near)
        self.assertGreater(score, 0.6)

    def test_phone_at_chest_is_near(self):
        # Natural looking-down pose: phone in front of the chest, wrists
        # partly occluded behind it. Torso-center target makes this near.
        det = make_detection()
        near, score = phone_near_person(det.keypoints, det.bbox, [phone_box(150, 180)])
        self.assertTrue(near)
        self.assertLess(score, 0.6)

    def test_sustained_phone_use(self):
        manager = TrackManager(window_s=3.0)
        manager.update([make_detection()], now=0.0)
        for ts in (0.0, 0.5, 1.0, 1.5, 2.0):
            manager.add_phone(1, ts, True)
        result = phone_use(manager.get(1), hold_s=1.5)
        self.assertTrue(result.active)

    def test_phone_use_tolerates_detector_flicker(self):
        manager = TrackManager(window_s=3.0)
        manager.update([make_detection()], now=0.0)
        for ts, near in [(0.0, True), (0.3, False), (0.6, True), (0.9, False), (1.2, True)]:
            manager.add_phone(1, ts, near)
        # Only 3 of 5 samples near (60%), but latest is near and count >= 3.
        self.assertTrue(phone_use(manager.get(1), hold_s=1.5).active)

    def test_phone_use_grace_after_last_near(self):
        manager = TrackManager(window_s=3.0)
        manager.update([make_detection()], now=0.0)
        for ts, near in [(0.0, True), (0.3, True), (0.6, True), (0.9, False)]:
            manager.add_phone(1, ts, near)
        # Latest sample is a miss, but a near sample is only 0.3 s old.
        self.assertTrue(phone_use(manager.get(1), hold_s=1.5).active)

    def test_wrist_inside_phone_box_is_near(self):
        # Holding the phone: wrist touches the box edge/inside, while the
        # box center is ~1 head-size from the wrist. Point-to-box distance
        # is 0, so this must count as near.
        det = make_detection()
        big_phone = DetectionBox(
            bbox=np.array([90, 180, 180, 230], dtype=np.float32),
            conf=0.8,
            label="cell phone",
            class_id=67,
        )
        near, score = phone_near_person(det.keypoints, det.bbox, [big_phone])
        self.assertTrue(near)
        self.assertAlmostEqual(score, 0.0)


class TestTalking(unittest.TestCase):
    def test_mar_from_synthetic_landmarks(self):
        landmarks = np.zeros((478, 2))
        landmarks[13] = [50, 40]
        landmarks[14] = [50, 60]   # vertical distance 20
        landmarks[61] = [10, 50]
        landmarks[291] = [110, 50]  # horizontal distance 100
        self.assertAlmostEqual(mouth_aspect_ratio(landmarks), 0.2)

    def test_talking_cycles_detected(self):
        manager = TrackManager(window_s=5.0)
        manager.update([make_detection()], now=0.0)
        values = [0.10, 0.50, 0.12, 0.48, 0.09, 0.52, 0.11, 0.49, 0.10]
        for i, mar in enumerate(values):
            manager.add_face(1, i * 0.3, mar)
        self.assertTrue(talking(manager.get(1)).active)

    def test_talking_with_high_baseline_mar(self):
        # Resting MAR ~0.20, speech peaks ~0.42: dips never go below a fixed
        # 0.17 band, but the adaptive band (own percentiles) must still count
        # the open/close cycles.
        manager = TrackManager(window_s=5.0)
        manager.update([make_detection()], now=0.0)
        values = [0.20, 0.42, 0.22, 0.40, 0.19, 0.44, 0.21, 0.41, 0.20]
        for i, mar in enumerate(values):
            manager.add_face(1, i * 0.3, mar)
        self.assertTrue(talking(manager.get(1)).active)

    def test_talking_with_brief_closures(self):
        # Mouth mostly open, with single-sample closures between syllables.
        # The median filter erases those dips; raw-series cycles must count.
        manager = TrackManager(window_s=5.0)
        manager.update([make_detection()], now=0.0)
        values = [0.35, 0.35, 0.08, 0.35, 0.35, 0.08, 0.35, 0.35, 0.08, 0.35]
        for i, mar in enumerate(values):
            manager.add_face(1, i * 0.25, mar)
        self.assertTrue(talking(manager.get(1)).active)

    def test_static_mouth_inactive(self):
        manager = TrackManager(window_s=5.0)
        manager.update([make_detection()], now=0.0)
        for i in range(8):
            manager.add_face(1, i * 0.3, 0.20)
        self.assertFalse(talking(manager.get(1)).active)

    def test_closed_mouth_jitter_inactive(self):
        # Closed-mouth landmark jitter: MAR wobbles around 0.10-0.15 and
        # crosses its own mean constantly (old logic fired on this), but it
        # never makes a real open excursion, so it must stay inactive.
        manager = TrackManager(window_s=5.0)
        manager.update([make_detection()], now=0.0)
        values = [0.10, 0.14, 0.11, 0.15, 0.10, 0.13, 0.12, 0.15, 0.11, 0.14, 0.10, 0.13]
        for i, mar in enumerate(values):
            manager.add_face(1, i * 0.25, mar)
        self.assertFalse(talking(manager.get(1)).active)


class TestInteraction(unittest.TestCase):
    def _manager_with_pair(self, shift_b, mirror):
        manager = TrackManager(window_s=3.0)
        for ts in (0.0, 0.5, 1.0, 1.5):
            manager.update(
                [
                    make_detection(track_id=1),
                    make_detection(track_id=2, shift=shift_b, mirror_shoulders=mirror),
                ],
                now=ts,
            )
        return manager

    def test_facing_pair_close_is_interaction(self):
        manager = self._manager_with_pair((260, 0), mirror=True)
        results = interaction_pairs(manager.tracks)
        self.assertEqual(len(results), 1)
        self.assertTrue(results[0].result.active)

    def test_profile_pair_detected_by_nose_direction(self):
        # Shoulders point the same way (dot = +1), but noses point at each
        # other: left person's nose right of torso, right person's nose left.
        manager = TrackManager(window_s=3.0)
        for ts in (0.0, 0.5, 1.0, 1.5):
            manager.update(
                [
                    make_detection(track_id=1, overrides={0: (180, 90)}),
                    make_detection(track_id=2, shift=(260, 0), overrides={0: (380, 90)}),
                ],
                now=ts,
            )
        results = interaction_pairs(manager.tracks)
        self.assertTrue(results[0].result.active)

    def test_same_direction_pair_is_not_interaction(self):
        manager = self._manager_with_pair((260, 0), mirror=False)
        results = interaction_pairs(manager.tracks)
        self.assertFalse(results[0].result.active)

    def test_far_pair_is_not_interaction(self):
        manager = self._manager_with_pair((600, 0), mirror=True)
        results = interaction_pairs(manager.tracks)
        self.assertFalse(results[0].result.active)


if __name__ == "__main__":
    unittest.main(verbosity=2)
