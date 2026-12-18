import sys
import unittest
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import DEFAULTS  # noqa: E402
from src.events import ActiveEvent, FinishedEvent  # noqa: E402
from src.suspicion import SuspicionGate, SuspicionScorer  # noqa: E402


def scorer() -> SuspicionScorer:
    return SuspicionScorer(**DEFAULTS["suspicion"])


def run(s: SuspicionScorer, keys, start: float, seconds: float) -> None:
    for i in range(int(seconds * 10) + 1):
        s.update(keys, start + i / 10)


def active(*keys) -> dict:
    return {
        (track, behavior): ActiveEvent(behavior, track, 0.0, datetime.now(), 1.0, (0, 0, 1, 1))
        for track, behavior in keys
    }


def finished(track: int, behavior: str) -> FinishedEvent:
    wall = datetime.now()
    return FinishedEvent(behavior, track, wall, wall, 1.0, 1.0, (0, 0, 1, 1))


class TestSuspicionScorer(unittest.TestCase):
    def test_points_grow_with_time(self):
        s = scorer()
        run(s, [(1, "phone_use")], 0.0, 2.0)
        self.assertLess(s.points[1], s.threshold)
        run(s, [(1, "phone_use")], 2.0, 2.0)
        self.assertGreaterEqual(s.points[1], s.threshold)

    def test_points_fade_and_people_are_dropped(self):
        s = scorer()
        run(s, [(1, "phone_use")], 0.0, 4.0)
        before = s.points[1]
        s.update([], 64.0)
        self.assertAlmostEqual(s.points[1], before / 2, places=1)
        s.update([], 2000.0)
        self.assertEqual(s.points, {})

    def test_unrated_behavior_adds_nothing(self):
        s = scorer()
        run(s, [(1, "body_motion")], 0.0, 30.0)
        self.assertEqual(s.points, {})

    def test_stalled_frames_do_not_pile_up_points(self):
        s = scorer()
        s.update([(1, "phone_use")], 0.0)
        s.update([(1, "phone_use")], 600.0)
        self.assertLessEqual(s.points[1], 1.0)

    def test_zero_half_life_does_not_crash(self):
        s = SuspicionScorer({"phone_use": 3}, half_life_s=0)
        run(s, [(1, "phone_use")], 0.0, 1.0)
        self.assertGreater(s.points[1], 0.0)


class TestSuspicionGate(unittest.TestCase):
    def setUp(self):
        self.gate = SuspicionGate(SuspicionScorer({"phone_use": 1.0}), hold_s=5.0)
        self.captured = []

    def capture(self, event):
        self.captured.append(event.behavior)
        event.clip_path = "clip.mp4"

    def run_gate(self, events: dict, start: float, seconds: float) -> list:
        ready = []
        for i in range(int(seconds * 10) + 1):
            ready += self.gate.step(events, [], start + i / 10, self.capture)
        return ready

    def test_crossing_records_once(self):
        self.run_gate(active((1, "phone_use")), 0.0, 8.0)
        self.assertEqual(self.captured, ["phone_use"])

    def test_recent_event_gets_the_same_clip(self):
        record = finished(1, "head_turn")
        other = finished(2, "head_turn")
        self.assertEqual(self.gate.step({}, [record, other], 0.0, self.capture), [])
        ready = self.run_gate(active((1, "phone_use")), 0.1, 4.0)
        self.assertEqual(ready, [record])
        self.assertEqual((record.clip_path, record.suspicious), ("clip.mp4", True))
        self.assertEqual((other.clip_path, other.suspicious), ("", False))

    def test_old_event_is_logged_without_media(self):
        record = finished(1, "head_turn")
        self.gate.step({}, [record], 0.0, self.capture)
        self.assertEqual(self.gate.step({}, [], 6.0, self.capture), [record])
        self.run_gate(active((1, "phone_use")), 6.1, 4.0)
        self.assertEqual(record.clip_path, "")

    def test_new_event_of_suspicious_person_records_at_once(self):
        events = active((1, "phone_use"))
        self.run_gate(events, 0.0, 4.0)
        events.update(active((1, "body_motion")))
        self.gate.step(events, [], 4.2, self.capture)
        self.assertEqual(self.captured, ["phone_use", "body_motion"])

    def test_flush_returns_held_events(self):
        record = finished(1, "head_turn")
        self.gate.step({}, [record], 0.0)
        self.assertEqual(self.gate.flush(), [record])
        self.assertEqual(self.gate.flush(), [])


if __name__ == "__main__":
    unittest.main()
