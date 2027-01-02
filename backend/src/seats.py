"""Seat zones: name each tracked person after the seat box they sit in.

A seat is ``{"name": str, "rect": [x1, y1, x2, y2]}`` with the rect given as
fractions (0-1) of the frame, so it survives any camera resolution. A seat whose
corners were dragged also has ``"quad": [[x, y] * 4]``; its rect is then the
quad's bounding box. A person is
bound to a seat once their shoulders stay inside it, and stays bound until
they are away from it for a while, so the name (and their suspicious score)
carries over when the tracker hands out a new ID.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from typing import Any, Mapping, Optional

import cv2
import numpy as np

from .geometry import LEFT_SHOULDER, RIGHT_SHOULDER, point

MAX_SEATS = 40
MAX_NAME_LEN = 40


def parse_seats(raw: Any) -> list[dict]:
    """Validate untrusted seat definitions (browser JSON). Raises ValueError."""
    if not isinstance(raw, list) or len(raw) > MAX_SEATS:
        raise ValueError(f"Seats must be a list of at most {MAX_SEATS} entries.")
    seats: list[dict] = []
    names: set[str] = set()
    for item in raw:
        if not isinstance(item, Mapping):
            raise ValueError("Each seat must be an object with a name and a rect.")
        name = str(item.get("name", "")).strip()
        if not name or len(name) > MAX_NAME_LEN or name in names:
            raise ValueError(f"Seat names must be unique and 1-{MAX_NAME_LEN} characters.")
        names.add(name)
        quad = None
        try:
            if item.get("quad") is not None:
                quad = [(float(x), float(y)) for x, y in item["quad"]]
                if len(quad) != 4:
                    raise ValueError
                xs, ys = zip(*quad)
                x1, y1, x2, y2 = min(xs), min(ys), max(xs), max(ys)
                values = xs + ys
            else:
                x1, y1, x2, y2 = values = tuple(float(v) for v in item["rect"])
        except (KeyError, TypeError, ValueError, OverflowError):  # float(10**400) overflows
            raise ValueError(f"Seat {name}: needs a rect of 4 numbers or a quad of 4 points.") from None
        # NaN fails every comparison, so this rejects it too.
        if not all(0.0 <= v <= 1.0 for v in values):
            raise ValueError(f"Seat {name}: values must be between 0 and 1.")
        x1, x2 = sorted((x1, x2))
        y1, y2 = sorted((y1, y2))
        if x2 - x1 < 0.01 or y2 - y1 < 0.01:
            raise ValueError(f"Seat {name}: the box is too small.")
        seat = {"name": name, "rect": [round(v, 4) for v in (x1, y1, x2, y2)]}
        if quad:
            seat["quad"] = [[round(x, 4), round(y, 4)] for x, y in quad]
        seats.append(seat)
    return seats


def _offset(rect, x: float, y: float) -> float:
    """Distance from a box centre, in box sizes (so big and small boxes compare fairly)."""
    x1, y1, x2, y2 = rect
    return max(abs(x - (x1 + x2) / 2) / (x2 - x1), abs(y - (y1 + y2) / 2) / (y2 - y1))


def seat_rects(detections, width: int, height: int) -> list[list[float]]:
    """Seat boxes (fractions 0-1) from people and chairs found in one frame.

    Every person is a seat; a chair is a seat only when people cover less
    than 30% of it (an empty seat). At most MAX_SEATS, most confident first."""
    if width <= 0 or height <= 0:
        return []
    people = [d for d in detections if d.label == "person"]
    chairs = [d for d in detections if d.label == "chair"]

    def covered(chair) -> float:
        cx1, cy1, cx2, cy2 = (float(v) for v in chair.bbox[:4])
        area = max((cx2 - cx1) * (cy2 - cy1), 1e-6)
        best = 0.0
        for p in people:
            px1, py1, px2, py2 = (float(v) for v in p.bbox[:4])
            w = min(cx2, px2) - max(cx1, px1)
            h = min(cy2, py2) - max(cy1, py1)
            if w > 0 and h > 0:
                best = max(best, w * h / area)
        return best

    picked = people + [c for c in chairs if covered(c) < 0.3]
    picked.sort(key=lambda d: -float(d.conf))
    rects: list[list[float]] = []
    for d in picked:
        x1, y1, x2, y2 = (float(v) for v in d.bbox[:4])
        rect = [
            round(min(max(v / size, 0.0), 1.0), 4)
            for v, size in ((x1, width), (y1, height), (x2, width), (y2, height))
        ]
        if rect[2] - rect[0] >= 0.01 and rect[3] - rect[1] >= 0.01:  # parse_seats minimum
            rects.append(rect)
    return rects[:MAX_SEATS]


def anchor(bbox: np.ndarray, keypoints: np.ndarray, kpt_conf: float = 0.3) -> np.ndarray:
    """Where a person "is": shoulder midpoint, else the bbox centre."""
    left = point(keypoints, LEFT_SHOULDER, kpt_conf)
    right = point(keypoints, RIGHT_SHOULDER, kpt_conf)
    if left is not None and right is not None:
        return (left + right) / 2.0
    return np.asarray([(bbox[0] + bbox[2]) / 2.0, (bbox[1] + bbox[3]) / 2.0])


@dataclass
class _Binding:
    seat: Optional[str] = None
    candidate: Optional[str] = None
    candidate_since: float = 0.0
    outside_since: Optional[float] = None
    last_seen: float = 0.0


@dataclass
class SeatMap:
    """Binds track IDs to seats over time. Safe to reconfigure from any thread."""

    bind_s: float = 1.5  # inside a seat this long before taking its name
    release_s: float = 3.0  # outside this long before losing it
    margin: float = 0.15  # the box is this much bigger (per side) once bound
    stale_s: float = 5.0  # forget a track unseen this long
    hold_absent_s: float = 1.0  # a missed detection this short keeps the seat
    seats: list[dict] = field(default_factory=list)

    def __post_init__(self) -> None:
        self._bindings: dict[int, _Binding] = {}
        self._lock = threading.Lock()

    def set_seats(self, seats: list[dict]) -> None:
        with self._lock:
            self.seats = list(seats)
            names = {s["name"] for s in self.seats}
            for binding in self._bindings.values():
                if binding.seat not in names:
                    binding.seat = None
                    binding.outside_since = None
                if binding.candidate not in names:
                    binding.candidate = None

    def seat_of(self, track_id: int) -> Optional[str]:
        with self._lock:
            binding = self._bindings.get(int(track_id))
            return binding.seat if binding else None

    def assign(
        self,
        now: float,
        people: Mapping[int, tuple[np.ndarray, np.ndarray]],
        frame_size: tuple[int, int],
    ) -> dict[int, Optional[str]]:
        """``{track_id: (bbox, keypoints)}`` in pixels -> ``{track_id: seat or None}``."""
        width, height = frame_size
        with self._lock:
            if not self.seats or width <= 0 or height <= 0:
                self._bindings.clear()
                return {int(tid): None for tid in people}
            present = {int(tid) for tid in people}
            taken = {
                b.seat
                for tid, b in self._bindings.items()
                if b.seat and (tid in present or now - b.last_seen <= self.hold_absent_s)
            }
            out: dict[int, Optional[str]] = {}
            for tid, (bbox, keypoints) in people.items():
                tid = int(tid)
                b = self._bindings.setdefault(tid, _Binding())
                b.last_seen = now
                px, py = anchor(bbox, keypoints)
                x, y = float(px) / width, float(py) / height

                if b.seat:
                    if self._inside(b.seat, x, y, self.margin):
                        b.outside_since = None
                    else:
                        if b.outside_since is None:
                            b.outside_since = now
                        if now - b.outside_since >= self.release_s:
                            taken.discard(b.seat)
                            b.seat = None
                            b.outside_since = None
                    if b.seat:
                        out[tid] = b.seat
                        continue

                # Detected boxes overlap between rows: take the closest centre.
                free = [
                    s for s in self.seats
                    if s["name"] not in taken and self._inside(s["name"], x, y, 0.0)
                ]
                here = min(free, key=lambda s: _offset(s["rect"], x, y))["name"] if free else None
                if here != b.candidate:
                    b.candidate, b.candidate_since = here, now
                elif here and now - b.candidate_since >= self.bind_s:
                    # The previous owner is gone long enough to lose the seat.
                    for other in self._bindings.values():
                        if other.seat == here:
                            other.seat = None
                    b.seat, b.candidate = here, None
                    taken.add(here)
                out[tid] = b.seat

            for tid in [t for t, b in self._bindings.items() if now - b.last_seen > self.stale_s]:
                del self._bindings[tid]
            return out

    def _inside(self, name: str, x: float, y: float, margin: float) -> bool:
        for seat in self.seats:
            if seat["name"] == name:
                x1, y1, x2, y2 = seat["rect"]
                corners = seat.get("quad") or [[x1, y1], [x2, y1], [x2, y2], [x1, y2]]
                shape = np.asarray(corners, dtype=np.float32)
                # Growing the shape by the margin = pulling the point toward its centre.
                centre = shape.mean(axis=0)
                px, py = centre + (np.array([x, y]) - centre) / (1 + 2 * margin)
                return cv2.pointPolygonTest(shape, (float(px), float(py)), False) >= 0
        return False
