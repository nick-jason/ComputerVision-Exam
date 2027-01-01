"""Tests for the building/fading suspicious score.

Run: python -m unittest discover -s tests -v
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.behaviors.suspicious import SuspicionScorer  # noqa: E402


def run(scorer, seconds, signals_at, start=0.0, step=0.1, seats=None, track_id=1):
    """Feed ``signals_at(t)`` for ``seconds``; returns (active_map, scores)."""
    out = ({}, {})
    for i in range(int(round(seconds / step))):
        t = start + i * step
        active = {track_id: {name: 0.9 for name in signals_at(t)}}
        out = scorer.step(t, active, {track_id: signals_at(t)}, [track_id], seats)
    return out


class TestSuspicionScorer(unittest.TestCase):
    def test_nothing_and_normal_motion_score_zero(self):
        scorer = SuspicionScorer()
        active, scores = run(scorer, 30, lambda t: {"head_motion": 1.0, "walking": 1.0})
        self.assertEqual((active, scores), ({}, {1: 0}))

    def test_phone_builds_up_to_an_episode_with_reason(self):
        scorer = SuspicionScorer()
        active, _ = run(scorer, 1, lambda t: {"phone_use": 1.0})
        self.assertNotIn("suspicious", active[1])
        self.assertIn("phone_use", active[1])  # strong evidence is its own event
        active, scores = run(scorer, 3, lambda t: {"phone_use": 1.0}, start=1.0)
        self.assertIn("suspicious", active[1])
        self.assertGreaterEqual(scores[1], 50)
        self.assertEqual(scorer.reasons(1), ["phone_use"])

    def test_short_glances_never_flag(self):
        scorer = SuspicionScorer()
        active, scores = run(scorer, 120, lambda t: {"head_turn": 1.0} if t % 5 < 1 else {})
        self.assertNotIn(1, active)
        self.assertLess(scores[1], 50)

    def test_stays_on_until_it_fades_below_off(self):
        scorer = SuspicionScorer()
        run(scorer, 4, lambda t: {"phone_use": 1.0})
        peak = scorer.score(1)
        active, scores = run(scorer, 3, lambda t: {}, start=4.0)
        self.assertIn("suspicious", active[1])  # faded, still above off (30)
        self.assertLess(scores[1], peak)
        active, _ = run(scorer, 18, lambda t: {}, start=7.0)
        self.assertNotIn(1, active)

    def test_fades_while_out_of_view(self):
        scorer = SuspicionScorer()
        run(scorer, 4, lambda t: {"phone_use": 1.0})
        before = scorer.score(1)
        scorer.update(34.0, {1: {}})  # 30 s gap
        self.assertLess(scorer.score(1), 0.2 * before)

    def test_score_follows_the_seat_across_track_ids(self):
        scorer = SuspicionScorer()
        run(scorer, 1, lambda t: {"phone_use": 1.0})
        run(scorer, 2, lambda t: {"phone_use": 1.0}, start=1.0, seats={1: "A"})
        before = scorer.score("A")
        self.assertGreater(before, 60)  # the unseated second was not lost
        _, scores = run(scorer, 0.1, lambda t: {}, start=3.0, seats={9: "A"}, track_id=9)
        self.assertGreater(scores[9], 0.9 * before)


if __name__ == "__main__":
    unittest.main(verbosity=2)
