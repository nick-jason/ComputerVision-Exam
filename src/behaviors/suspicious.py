"""Suspicious score (0-100) per person that builds up and fades.

Each active signal adds ``rate`` points per second and the total decays with
time constant ``tau_s``, so a signal held alone tops out at ``rate x tau_s``.
Ordinary movement (head/body motion, walking) has no rate and adds nothing.
A ``suspicious`` episode starts at ``on_score`` and ends at ``off_score``.
People are keyed by seat name when seated (so the score survives a tracker ID
switch), else by track ID.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Mapping, Optional

# Points per second while a signal is active. lean and head_turn share one
# bucket: the larger share of the two counts.
DEFAULT_RATES = {
    "phone_use": 30.0,
    "earbuds": 30.0,
    "interaction": 10.0,
    "sleeping": 10.0,
    "lean": 8.0,
    "head_turn": 8.0,
    "smartwatch": 4.0,
}

# Behaviors that are events of their own; the rest only feed the score.
DEFAULT_RECORD = ("phone_use", "earbuds", "sleeping")

_FULL_WEIGHT = ("phone_use", "earbuds", "interaction", "sleeping", "smartwatch")


@dataclass
class _Person:
    last: float
    score: float = 0.0
    parts: dict = field(default_factory=dict)  # signal -> its share of the score
    flagged: bool = False


class SuspicionScorer:
    def __init__(self, thresholds: Optional[Mapping] = None) -> None:
        cfg = dict(thresholds or {})
        self.rates = {**DEFAULT_RATES, **dict(cfg.get("suspicious_weights") or {})}
        self.tau_s = float(cfg.get("suspicious_tau_s", 15.0))
        self.on_score = float(cfg.get("suspicious_threshold", 50))
        self.off_score = float(cfg.get("suspicious_off", 30))
        self.record = set(cfg.get("suspicious_record", DEFAULT_RECORD))
        self._people: dict = {}  # key -> _Person
        self._keys: dict[int, object] = {}  # track_id -> key, from the last step()
        self._seats: dict[int, str] = {}

    def score(self, key) -> int:
        person = self._people.get(key)
        return int(round(person.score)) if person else 0

    def reasons(self, key, top: int = 3) -> list[str]:
        person = self._people.get(key)
        if person is None:
            return []
        ranked = sorted(((v, k) for k, v in person.parts.items() if v >= 1.0), reverse=True)
        return [name for _v, name in ranked[:top]]

    def update(self, now: float, signals_by_key: Mapping) -> None:
        """Advance everyone in ``signals_by_key`` (key -> {signal: 0-1}) to ``now``."""
        for key, signals in signals_by_key.items():
            person = self._people.setdefault(key, _Person(last=now))
            elapsed = max(0.0, now - person.last)
            person.last = now
            decay = math.exp(-elapsed / self.tau_s) if self.tau_s > 0 else 0.0
            person.score *= decay
            person.parts = {k: v * decay for k, v in person.parts.items()}
            dt = min(elapsed, 1.0)  # a gap in the frames is not evidence

            gains = {
                name: self.rates.get(name, 0.0) * dt
                for name in _FULL_WEIGHT
                if signals.get(name)
            }
            shares = {n: min(max(float(signals.get(n) or 0.0), 0.0), 1.0) for n in ("lean", "head_turn")}
            side = max(shares, key=shares.get)
            if shares[side] > 0:
                gains[side] = self.rates.get(side, 0.0) * shares[side] * dt
            for name, points in gains.items():
                person.score += points
                person.parts[name] = person.parts.get(name, 0.0) + points
            person.score = min(100.0, person.score)

            if person.flagged:
                person.flagged = person.score > self.off_score
            else:
                person.flagged = person.score >= self.on_score
        # Forget people not seen for a long time.
        for key in [k for k, p in self._people.items() if now - p.last > 4 * self.tau_s]:
            del self._people[key]

    def step(
        self,
        now: float,
        active_map: Mapping[int, Mapping[str, float]],
        signals_by_track: Mapping[int, Mapping[str, float]],
        track_ids,
        seats: Optional[Mapping[int, Optional[str]]] = None,
    ) -> tuple[dict, dict[int, int]]:
        """Score everyone and reduce ``active_map`` to what gets logged.

        Returns (active map of recorded behaviors plus ``suspicious``,
        track_id -> score)."""
        track_ids = [int(t) for t in track_ids]
        self._seats = {t: s for t in track_ids if (s := (seats or {}).get(t))}
        keys = {t: self._seats.get(t, t) for t in track_ids}
        for track_id, key in keys.items():
            # Someone who just sat down keeps the score they had before.
            old = self._keys.get(track_id)
            if old == track_id and key != old and key not in self._people and old in self._people:
                self._people[key] = self._people.pop(old)
        self._keys = keys
        self.update(now, {keys[t]: signals_by_track.get(t, {}) for t in track_ids})

        out: dict[int, dict[str, float]] = {}
        scores: dict[int, int] = {}
        for track_id in track_ids:
            key = keys[track_id]
            kept = {b: c for b, c in active_map.get(track_id, {}).items() if b in self.record}
            scores[track_id] = self.score(key)
            if self._people[key].flagged:
                kept["suspicious"] = scores[track_id] / 100.0
            if kept:
                out[track_id] = kept
        return out, scores

    def annotate(self, active_events) -> None:
        """Write the seat name and the reasons into active events' meta."""
        for event in active_events:
            track_id = int(event.track_id)
            if track_id in self._seats:  # keeps the seat if they step out later
                event.meta["seat"] = self._seats[track_id]
            if event.behavior == "suspicious":
                reasons = self.reasons(self._keys.get(track_id, track_id))
                if reasons:
                    event.meta["reason"] = ", ".join(reasons)
