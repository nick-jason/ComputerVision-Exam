"""Seat zones: name each tracked person after the seat box they sit in.

A seat is ``{"name": str, "rect": [x1, y1, x2, y2]}`` with the rect given as
fractions (0-1) of the frame, so it survives any camera resolution. A person is
bound to a seat once their shoulders stay inside it, and stays bound until
they are away from it for a while, so the name (and their suspicious score)
carries over when the tracker hands out a new ID.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from typing import Any, Mapping, Optional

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
        try:
            x1, y1, x2, y2 = (float(v) for v in item["rect"])
        except (KeyError, TypeError, ValueError):
            raise ValueError(f"Seat {name}: rect needs 4 numbers.") from None
        # NaN fails every comparison, so this rejects it too.
        if not all(0.0 <= v <= 1.0 for v in (x1, y1, x2, y2)):
            raise ValueError(f"Seat {name}: rect values must be between 0 and 1.")
        x1, x2 = sorted((x1, x2))
        y1, y2 = sorted((y1, y2))
        if x2 - x1 < 0.01 or y2 - y1 < 0.01:
            raise ValueError(f"Seat {name}: the box is too small.")
        seats.append({"name": name, "rect": [round(v, 4) for v in (x1, y1, x2, y2)]})
    return seats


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

                here = next(
                    (
                        s["name"]
                        for s in self.seats
                        if s["name"] not in taken and self._inside(s["name"], x, y, 0.0)
                    ),
                    None,
                )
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
                dx, dy = (x2 - x1) * margin, (y2 - y1) * margin
                return x1 - dx <= x <= x2 + dx and y1 - dy <= y <= y2 + dy
        return False
