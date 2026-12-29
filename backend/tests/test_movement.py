"""Synthetic tests for movement rules: head turn, lean, hands hidden,
stand up, hand raise.

Run: python -m unittest discover -s tests -v
"""

import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.behaviors import hand_raise, hands_hidden, head_turn, lean, stand_up  # noqa: E402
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

TURNED_OVERRIDES = {0: (172, 90)}  # nose pushed toward/past the right ear
SMALL_TURN_OVERRIDES = {0: (158, 90)}  # slight turn, below threshold


def make_detection(shift=(0.0, 0.0), overrides=None, low_conf=()):
    kpts = BASE.copy()
    kpts[:, 0] += shift[0]
    kpts[:, 1] += shift[1]
    for idx, (x, y) in (overrides or {}).items():
        kpts[idx] = [x, y]
    confs = np.full(len(kpts), 0.92)
    for idx in low_conf:
        confs[idx] = 0.1
    kpts = np.column_stack([kpts, confs])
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


def held(det, seconds=1.5, step=0.25):
    n = int(round(seconds / step)) + 1
    return [(i * step, det) for i in range(n)]


class TestHeadTurn(unittest.TestCase):
    def test_held_turn_detected(self):
        state = build_state(held(make_detection(overrides=TURNED_OVERRIDES), 1.25))
        result = head_turn(state)
        self.assertTrue(result.active, result.detail)

    def test_small_turn_ignored(self):
        state = build_state(held(make_detection(overrides=SMALL_TURN_OVERRIDES), 1.25))
        self.assertFalse(head_turn(state).active)

    def test_front_facing_ignored(self):
        state = build_state(held(make_detection(), 1.25))
        self.assertFalse(head_turn(state).active)


class TestLean(unittest.TestCase):
    def test_lean_detected(self):
        # Shoulders shifted 50 px right of hips (shoulder width 100).
        overrides = {5: (150, 110), 6: (250, 110)}
        state = build_state(held(make_detection(overrides=overrides), 2.0))
        self.assertTrue(lean(state).active)

    def test_upright_not_leaning(self):
        state = build_state(held(make_detection(), 2.0))
        self.assertFalse(lean(state).active)


class TestHandsHidden(unittest.TestCase):
    def test_both_wrists_hidden_detected(self):
        state = build_state(held(make_detection(low_conf=(9, 10)), 3.25))
        self.assertTrue(hands_hidden(state).active)

    def test_visible_hands_not_hidden(self):
        state = build_state(held(make_detection(), 3.25))
        self.assertFalse(hands_hidden(state).active)

    def test_one_visible_hand_not_hidden(self):
        state = build_state(held(make_detection(low_conf=(9,)), 3.25))
        self.assertFalse(hands_hidden(state).active)


class TestHandRaise(unittest.TestCase):
    def test_raised_hand_detected(self):
        overrides = {9: (95, 60)}  # left wrist above the nose (y=90)
        state = build_state(held(make_detection(overrides=overrides), 1.25))
        self.assertTrue(hand_raise(state).active)

    def test_hands_down_not_raised(self):
        state = build_state(held(make_detection(), 1.25))
        self.assertFalse(hand_raise(state).active)


class TestStandUp(unittest.TestCase):
    def _samples(self, seated_s=2.5, rise_px=80.0):
        samples = []
        t = 0.0
        while t <= seated_s:
            samples.append((t, make_detection()))
            t += 0.25
        overrides = {5: (100, 110 - rise_px), 6: (200, 110 - rise_px)}
        while t <= 5.0:
            samples.append((t, make_detection(overrides=overrides)))
            t += 0.25
        return samples

    def test_stand_up_detected(self):
        result = stand_up(build_state(self._samples()))
        self.assertTrue(result.active, result.detail)

    def test_staying_seated_not_standing(self):
        samples = [(i * 0.25, make_detection()) for i in range(21)]
        self.assertFalse(stand_up(build_state(samples)).active)

    def test_seated_turning_not_standing(self):
        # Low in the frame, only the shoulder width changes (turned, then facing).
        turned = make_detection((0, 390), overrides={5: (110, 500), 6: (190, 500)})
        facing = make_detection((0, 390))
        samples = [(i * 0.25, turned if i < 11 else facing) for i in range(21)]
        result = stand_up(build_state(samples))
        self.assertFalse(result.active, result.detail)

    def test_small_rise_ignored(self):
        result = stand_up(build_state(self._samples(rise_px=30.0)))
        self.assertFalse(result.active, result.detail)


if __name__ == "__main__":
    unittest.main(verbosity=2)
