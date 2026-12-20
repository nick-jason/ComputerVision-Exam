"""Event state machine (M4): turns per-frame behavior flags into events.

Per (track, behavior): an event starts only after the behavior stays active
for its onset duration, ends after it stays inactive for the release
duration (hysteresis), and cannot restart during the cooldown that follows.
All timing uses the caller's perf_counter timestamps (frame capture times),
not wall time, so dropped/async frames do not distort durations.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Dict, Mapping, Optional, Sequence, Tuple

Key = Tuple[int, str]  # (track_id, behavior)


@dataclass(slots=True)
class ActiveEvent:
    behavior: str
    track_id: int
    started_perf: float
    started_wall: datetime
    confidence: float
    bbox: tuple[float, float, float, float]
    snapshot_path: str = ""
    clip_path: str = ""
    suspicious_score: int = 0


@dataclass(slots=True)
class FinishedEvent:
    behavior: str
    track_id: int
    started_wall: datetime
    ended_wall: datetime
    duration_s: float
    confidence: float
    bbox: tuple[float, float, float, float]
    snapshot_path: str = ""
    clip_path: str = ""
    suspicious_score: int = 0


@dataclass(slots=True)
class _Candidate:
    since_perf: float


class EventManager:
    def __init__(
        self,
        onset_s: Optional[Mapping[str, float]] = None,
        default_onset_s: float = 0.5,
        release_s: float = 0.5,
        cooldown_s: float = 4.0,
        suspicious_threshold: int = 0,
        filter_by_score: bool = True,
    ) -> None:
        self.onset_s = {str(k): float(v) for k, v in dict(onset_s or {}).items()}
        self.default_onset_s = float(default_onset_s)
        self.release_s = float(release_s)
        self.cooldown_s = float(cooldown_s)
        self.suspicious_threshold = int(suspicious_threshold)
        self.filter_by_score = bool(filter_by_score)
        self._active: Dict[Key, ActiveEvent] = {}
        self._candidates: Dict[Key, _Candidate] = {}
        self._releasing: Dict[Key, float] = {}
        self._cooldown_until: Dict[Key, float] = {}

    @property
    def active_events(self) -> Dict[Key, ActiveEvent]:
        return dict(self._active)

    def update(
        self,
        active_map: Mapping[int, Mapping[str, float]],
        now_perf: float,
        wall_now: datetime,
        bbox_by_track: Mapping[int, Sequence[float]],
        suspicious_by_track: Optional[Mapping[int, int]] = None,
    ) -> tuple[list[ActiveEvent], list[FinishedEvent]]:
        """Advance all state machines. Returns (started, finished) this tick.

        ``active_map`` maps track_id -> {behavior: confidence}.
        ``suspicious_by_track`` maps track_id -> suspicious score (0-100);
        when filtering is on, behaviors of a track below the threshold
        never become candidates. Started events are live ``ActiveEvent``
        objects: callers may fill in ``snapshot_path`` / ``clip_path``
        before the event finishes.
        """
        started: list[ActiveEvent] = []
        finished: list[FinishedEvent] = []
        now = float(now_perf)

        present: set[Key] = set()
        for track_id, behaviors in active_map.items():
            tid = int(track_id)
            for behavior, confidence in behaviors.items():
                key = (tid, str(behavior))
                score = (
                    int(suspicious_by_track.get(tid, 0))
                    if suspicious_by_track is not None
                    else None
                )
                if (
                    self.filter_by_score
                    and score is not None
                    and score < self.suspicious_threshold
                ):
                    self._candidates.pop(key, None)
                    continue
                present.add(key)
                bbox_tuple = self._bbox_tuple(bbox_by_track.get(tid))

                if key in self._active:
                    self._releasing.pop(key, None)
                    event = self._active[key]
                    event.confidence = float(confidence)
                    if score is not None:
                        event.suspicious_score = score
                    if bbox_tuple is not None:
                        event.bbox = bbox_tuple
                    continue

                if now < self._cooldown_until.get(key, float("-inf")):
                    self._candidates.pop(key, None)
                    continue

                candidate = self._candidates.get(key)
                if candidate is None:
                    self._candidates[key] = _Candidate(since_perf=now)
                    continue

                onset = self.onset_s.get(key[1], self.default_onset_s)
                if now - candidate.since_perf >= onset:
                    event = ActiveEvent(
                        behavior=key[1],
                        track_id=tid,
                        started_perf=candidate.since_perf,
                        started_wall=wall_now,
                        confidence=float(confidence),
                        bbox=bbox_tuple or (0.0, 0.0, 0.0, 0.0),
                        suspicious_score=score or 0,
                    )
                    self._active[key] = event
                    self._candidates.pop(key, None)
                    self._releasing.pop(key, None)
                    started.append(event)

        # Candidates whose behavior vanished reset silently.
        for key in list(self._candidates):
            if key not in present:
                self._candidates.pop(key, None)

        # Active events absent this tick: release after sustained inactivity.
        for key, event in list(self._active.items()):
            if key in present:
                continue
            release_since = self._releasing.get(key)
            if release_since is None:
                self._releasing[key] = now
                continue
            if now - release_since >= self.release_s:
                finished.append(self._finish(key, now, wall_now))

        return started, finished

    def flush_all(
        self, now_perf: float, wall_now: datetime
    ) -> list[FinishedEvent]:
        """Finish every active event now (used at shutdown)."""
        finished: list[FinishedEvent] = []
        for key in list(self._active):
            finished.append(self._finish(key, float(now_perf), wall_now))
        self._candidates.clear()
        self._releasing.clear()
        return finished

    def _finish(self, key: Key, now: float, wall_now: datetime) -> FinishedEvent:
        event = self._active.pop(key)
        self._releasing.pop(key, None)
        self._cooldown_until[key] = now + self.cooldown_s
        return FinishedEvent(
            behavior=event.behavior,
            track_id=event.track_id,
            started_wall=event.started_wall,
            ended_wall=wall_now,
            duration_s=max(0.0, now - event.started_perf),
            confidence=event.confidence,
            bbox=event.bbox,
            snapshot_path=event.snapshot_path,
            clip_path=event.clip_path,
            suspicious_score=event.suspicious_score,
        )

    @staticmethod
    def _bbox_tuple(bbox: Optional[Sequence[float]]) -> Optional[tuple[float, float, float, float]]:
        if bbox is None or len(bbox) < 4:
            return None
        return (float(bbox[0]), float(bbox[1]), float(bbox[2]), float(bbox[3]))
