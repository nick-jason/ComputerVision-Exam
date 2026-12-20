"""Tests for seat zones and the live socket's seat message.

Run: python -m unittest discover -s tests -v
"""

import json
import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.seats import SeatMap, parse_seats  # noqa: E402

FRAME = (1000, 1000)
SEATS = [
    {"name": "Kursi 1", "rect": [0.0, 0.0, 0.5, 1.0]},
    {"name": "Kursi 2", "rect": [0.5, 0.0, 1.0, 1.0]},
]


def person(x, y=500):
    keypoints = np.zeros((17, 3), dtype=float)
    keypoints[5] = (x - 20, y, 0.9)
    keypoints[6] = (x + 20, y, 0.9)
    return np.array([x - 50, y - 50, x + 50, y + 150], dtype=float), keypoints


def run(seat_map, seconds, people_at, start=0.0, step=0.1):
    out = {}
    for i in range(int(round(seconds / step)) + 1):
        t = start + i * step
        out = seat_map.assign(t, people_at(t), FRAME)
    return out


class TestParseSeats(unittest.TestCase):
    def test_normalizes(self):
        seats = parse_seats([{"name": " A ", "rect": [0.5, 0.6, 0.1, 0.2]}])
        self.assertEqual(seats, [{"name": "A", "rect": [0.1, 0.2, 0.5, 0.6]}])

    def test_rejects_bad_input(self):
        box = [0.1, 0.1, 0.5, 0.5]
        for bad in (
            "nope",
            [{"name": "", "rect": box}],
            [{"name": "A", "rect": [0.1, 0.1, 1.5, 0.5]}],
            [{"name": "A", "rect": [0.1, 0.1, 0.5]}],
            [{"name": "A", "rect": "x"}],
            [{"name": "A", "rect": box}, {"name": "A", "rect": box}],
            [{"name": "x" * 41, "rect": box}],
            [{"name": str(i), "rect": box} for i in range(41)],
        ):
            with self.subTest(bad=str(bad)[:40]), self.assertRaises(ValueError):
                parse_seats(bad)


class TestSeatMap(unittest.TestCase):
    def setUp(self):
        self.seats = SeatMap()
        self.seats.set_seats(SEATS)

    def test_binds_after_staying(self):
        self.assertIsNone(run(self.seats, 1.0, lambda t: {1: person(250)})[1])
        out = run(self.seats, 1.0, lambda t: {1: person(250)}, start=1.1)
        self.assertEqual(out[1], "Kursi 1")

    def test_passing_through_does_not_bind(self):
        out = run(self.seats, 2.0, lambda t: {1: person(250 if t < 1 else 750)})
        self.assertIsNone(out[1])

    def test_short_step_out_keeps_the_seat(self):
        run(self.seats, 2.0, lambda t: {1: person(250)})
        out = run(self.seats, 2.0, lambda t: {1: person(250, 1400)}, start=2.1)
        self.assertEqual(out[1], "Kursi 1")
        out = run(self.seats, 2.0, lambda t: {1: person(250, 1400)}, start=4.2)
        self.assertIsNone(out[1])

    def test_first_person_keeps_the_seat(self):
        run(self.seats, 2.0, lambda t: {1: person(250)})
        out = run(self.seats, 3.0, lambda t: {1: person(250), 2: person(300)}, start=2.1)
        self.assertEqual(out, {1: "Kursi 1", 2: None})

    def test_new_track_id_takes_over_the_seat(self):
        run(self.seats, 2.0, lambda t: {1: person(250)})
        out = run(self.seats, 3.0, lambda t: {7: person(250)}, start=3.1)
        self.assertEqual(out[7], "Kursi 1")

    def test_removing_a_seat_unbinds(self):
        run(self.seats, 2.0, lambda t: {1: person(250)})
        self.seats.set_seats(SEATS[1:])
        self.assertIsNone(self.seats.seat_of(1))

    def test_no_seats(self):
        self.seats.set_seats([])
        self.assertEqual(run(self.seats, 2.0, lambda t: {1: person(250)}), {1: None})


class TestControlMessage(unittest.TestCase):
    def test_only_valid_seat_messages_apply(self):
        from server import _apply_control_message
        from src.web.service import FrameService

        service = FrameService.__new__(FrameService)  # no models needed
        service.seat_map = SeatMap()
        good = json.dumps({"type": "seats", "seats": SEATS})
        self.assertTrue(_apply_control_message(service, good))
        for bad in (
            "not json",
            '{"type": "seats", "seats": 5}',
            '{"type": "other"}',
            "[1]",
            "x" * 20000,
        ):
            with self.subTest(bad=bad[:30]):
                self.assertFalse(_apply_control_message(service, bad))
        self.assertEqual(len(service.seat_map.seats), 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
