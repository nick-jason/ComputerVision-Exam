"""Tests for seat zones and the live socket's seat message.

Run: python -m unittest discover -s tests -v
"""

import json
import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.models import DetectionBox  # noqa: E402
from src.seats import SeatMap, parse_seats, seat_rects  # noqa: E402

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

    def test_quad_sets_the_rect_to_its_bounds(self):
        quad = [[0.3, 0.1], [0.9, 0.1], [0.7, 0.8], [0.1, 0.8]]
        seats = parse_seats([{"name": "A", "quad": quad}])
        self.assertEqual(seats, [{"name": "A", "rect": [0.1, 0.1, 0.9, 0.8], "quad": quad}])
        for bad in (quad[:3], "xxxx", [[0.1, 1.5]] * 4, [[float("nan"), 0.1]] + quad[1:], [[0.5, 0.5]] * 4):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                parse_seats([{"name": "A", "quad": bad}])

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


def box(label, x1, y1, x2, y2, conf=0.9):
    return DetectionBox(np.array([x1, y1, x2, y2], dtype=np.float32), conf, label, 0)


class TestSeatRects(unittest.TestCase):
    def test_people_and_empty_chairs_only(self):
        rects = seat_rects(
            [
                box("person", 100, 100, 300, 400),
                box("chair", 120, 250, 280, 450),  # under the person: occupied
                box("chair", 600, 300, 800, 500, conf=0.5),  # empty
            ],
            1000,
            1000,
        )
        self.assertEqual(rects, [[0.1, 0.1, 0.3, 0.4], [0.6, 0.3, 0.8, 0.5]])

    def test_caps_at_max_seats_and_clamps(self):
        many = [box("person", i * 10, -50, i * 10 + 30, 2000, conf=i / 100) for i in range(50)]
        rects = seat_rects(many, 1000, 1000)
        self.assertEqual(len(rects), 40)
        self.assertEqual(rects[0], [0.49, 0.0, 0.52, 1.0])  # most confident first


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

    def test_overlapping_boxes_bind_to_the_closest(self):
        # A front-row box reaching up over the back row's seat.
        self.seats.set_seats(
            [
                {"name": "Front", "rect": [0.0, 0.3, 0.5, 1.0]},
                {"name": "Back", "rect": [0.1, 0.35, 0.4, 0.55]},
            ]
        )
        out = run(self.seats, 2.0, lambda t: {1: person(250, 450)})
        self.assertEqual(out[1], "Back")

    def test_tilted_seat_uses_its_shape_not_its_bounds(self):
        # A diamond: (150, 150) is inside its bounding box but outside the shape.
        quad = [[0.5, 0.0], [1.0, 0.5], [0.5, 1.0], [0.0, 0.5]]
        self.seats.set_seats(parse_seats([{"name": "D", "quad": quad}]))
        self.assertIsNone(run(self.seats, 2.0, lambda t: {1: person(150, 150)})[1])
        self.assertEqual(run(self.seats, 2.0, lambda t: {2: person(500, 500)}, start=10.0)[2], "D")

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
