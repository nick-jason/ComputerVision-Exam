"""Per-person suspicion points, counted live, and what gets recorded because of them.

Every behavior is logged; points only decide which events get a snapshot/clip.
"""

from __future__ import annotations

from typing import Callable, Iterable, Optional

from .events import ActiveEvent, FinishedEvent, Key


class SuspicionScorer:
    def __init__(self, rates: dict, threshold: float = 3.0, half_life_s: float = 60.0) -> None:
        self.rates = {str(k): float(v) for k, v in rates.items()}  # points per second
        self.threshold = float(threshold)
        self.half_life_s = max(float(half_life_s), 1e-9)
        self.points: dict[int, float] = {}
        self._last: Optional[float] = None

    def update(self, active: Iterable[Key], now: float) -> dict[int, float]:
        """Fade everyone's points, then add each active behavior's rate x time."""
        dt = 0.0 if self._last is None else max(0.0, now - self._last)
        self._last = now
        fade = 0.5 ** (dt / self.half_life_s)
        points = {track: value * fade for track, value in self.points.items()}
        gain_s = min(dt, 1.0)  # a stalled camera must not count as minutes of behavior
        for track, behavior in active:
            points[track] = points.get(track, 0.0) + self.rates.get(behavior, 0.0) * gain_s
        # People who left fade out, so the table does not grow forever.
        self.points = {track: value for track, value in points.items() if value > 0.05}
        return self.points


class SuspicionGate:
    """Records events of people over the threshold.

    A finished event without media is held for ``hold_s`` (what a clip's
    pre-roll still shows): if its person crosses the threshold meanwhile, it
    gets that clip."""

    def __init__(self, scorer: SuspicionScorer, hold_s: float = 5.0) -> None:
        self.scorer = scorer
        self.hold_s = float(hold_s)
        self._held: list[tuple[float, FinishedEvent]] = []

    def step(
        self,
        active: dict[Key, ActiveEvent],
        finished: list[FinishedEvent],
        now: float,
        capture: Optional[Callable[[ActiveEvent], None]] = None,
    ) -> list[FinishedEvent]:
        """Advance one frame; returns the finished events ready to be logged.

        ``capture`` fills in an event's ``snapshot_path`` / ``clip_path``."""
        points = self.scorer.update(active, now)
        captured: dict[int, ActiveEvent] = {}  # track -> event recorded just now
        for (track, _behavior), event in active.items():
            if event.suspicious or points.get(track, 0.0) < self.scorer.threshold:
                continue
            event.suspicious = True
            if capture is not None:
                capture(event)
            captured[track] = event

        self._held.extend((now, record) for record in finished)
        ready: list[FinishedEvent] = []
        held: list[tuple[float, FinishedEvent]] = []
        for since, record in self._held:
            source = captured.get(record.track_id)
            expired = now - since > self.hold_s
            if source is not None and not expired and not record.suspicious:
                record.suspicious = True
                record.snapshot_path = source.snapshot_path
                record.clip_path = source.clip_path
            if expired or record.clip_path or record.snapshot_path:
                ready.append(record)
            else:
                held.append((since, record))
        self._held = held
        return ready

    def flush(self) -> list[FinishedEvent]:
        """Everything still held (session end)."""
        held, self._held = self._held, []
        return [record for _since, record in held]
