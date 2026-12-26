"""Tests for earbuds/smartwatch association to ears/wrists.

Run: python -m unittest discover -s tests -v
"""

import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.behaviors.devices import earbuds_near_person, smartwatch_near_person  # noqa: E402
from src.models import DetectionBox  # noqa: E402

# COCO-17 layout used by the posture tests: ears at (130,90)/(170,90),
# wrists at (95,210)/(205,210), shoulders 100 px apart.
KPTS = np.array(
    [
        [150, 90], [140, 85], [160, 85], [130, 90], [170, 90],
        [100, 110], [200, 110], [90, 160], [210, 160],
        [95, 210], [205, 210], [120, 210], [180, 210],
        [125, 260], [175, 260], [130, 310], [170, 310],
    ],
    dtype=np.float64,
)
KPTS = np.column_stack([KPTS, np.full(17, 0.92)]).astype(np.float32)
BBOX = np.array([50, 50, 250, 320], dtype=np.float32)


def box(x1, y1, x2, y2, label="earbuds"):
    return DetectionBox(
        bbox=np.array([x1, y1, x2, y2], dtype=np.float32),
        conf=0.8,
        label=label,
        class_id=1,
    )


class TestEarbudsNearPerson(unittest.TestCase):
    def test_earbud_at_ear_is_near(self):
        near, _ = earbuds_near_person(KPTS, BBOX, [box(122, 82, 138, 98)])
        self.assertTrue(near)

    def test_earbud_far_is_not_near(self):
        near, _ = earbuds_near_person(KPTS, BBOX, [box(10, 10, 26, 26)])
        self.assertFalse(near)

    def test_no_boxes_is_not_near(self):
        near, score = earbuds_near_person(KPTS, BBOX, [])
        self.assertFalse(near)
        self.assertEqual(score, float("inf"))


class TestSmartwatchNearPerson(unittest.TestCase):
    def test_watch_at_wrist_is_near(self):
        near, _ = smartwatch_near_person(
            KPTS, BBOX, [box(88, 203, 104, 219, label="smartwatch")]
        )
        self.assertTrue(near)

    def test_watch_at_torso_is_not_near(self):
        near, _ = smartwatch_near_person(
            KPTS, BBOX, [box(142, 150, 158, 166, label="smartwatch")]
        )
        self.assertFalse(near)


if __name__ == "__main__":
    unittest.main(verbosity=2)
