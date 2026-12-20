"""Tests for the suspicious-score function (0-100).

Run: python -m unittest discover -s tests -v
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.behaviors.suspicious import suspicious_score  # noqa: E402


class TestSuspiciousScore(unittest.TestCase):
    def test_no_signals_is_zero(self):
        self.assertEqual(suspicious_score({}), 0)

    def test_phone_alone(self):
        self.assertEqual(suspicious_score({"phone_use": 1.0}), 50)

    def test_sleeping_alone_reaches_the_threshold(self):
        self.assertEqual(suspicious_score({"sleeping": 1.0}), 50)

    def test_interaction_alone(self):
        self.assertEqual(suspicious_score({"interaction": 1.0}), 30)

    def test_lean_scales_with_share(self):
        self.assertEqual(suspicious_score({"lean": 0.8}), 24)

    def test_lean_and_head_turn_share_one_bucket(self):
        # lean/head_turn together still cap at the 30-point bucket.
        self.assertEqual(suspicious_score({"lean": 1.0, "head_turn": 1.0}), 30)
        self.assertEqual(suspicious_score({"lean": 0.5, "head_turn": 1.0}), 30)

    def test_combination_clamps_at_100(self):
        signals = {"phone_use": 1.0, "interaction": 1.0, "lean": 1.0}
        self.assertEqual(suspicious_score(signals), 100)

    def test_normal_motion_adds_nothing(self):
        signals = {"head_motion": 1.0, "body_motion": 1.0, "walking": 1.0}
        self.assertEqual(suspicious_score(signals), 0)

    def test_devices_add_points(self):
        self.assertEqual(suspicious_score({"earbuds": 1.0}), 15)
        self.assertEqual(suspicious_score({"smartwatch": 1.0}), 15)

    def test_weights_override(self):
        weights = {"phone_use": 10}
        self.assertEqual(suspicious_score({"phone_use": 1.0}, weights), 10)


if __name__ == "__main__":
    unittest.main(verbosity=2)
