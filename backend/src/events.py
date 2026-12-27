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
    meta: dict = field(default_factory=dict)  # seat name, suspicious reason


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
    meta: dict = field(default_factory=dict)


def share_recording(event: ActiveEvent, active, max_age_s: float) -> bool:
    """Give a new event the snapshot and clip of the same person's other active event.

    One person doing two things at once (phone use, then a suspicious episode a
    few seconds later) is one moment: it gets one snapshot, one clip and, in the
    log, one row. Only events started within ``max_age_s`` share, so a clip
    whose time has long passed is not reused. Returns True when shared."""
    for other in active:
        if other is event or other.track_id != event.track_id:
            continue
        if not (other.clip_path or other.snapshot_path):
            continue
        if event.started_perf - other.started_perf > max_age_s:
            continue
        event.snapshot_path, event.clip_path = other.snapshot_path, other.clip_path
        return True
    return False


def merge_events(group: list[FinishedEvent]) -> FinishedEvent:
    """One record for events of one person that belong together: behaviors
    joined with ``+``, earliest start to latest end, highest score."""
    if len(group) == 1:
        return group[0]
    started = min(r.started_wall for r in group)
    ended = max(r.ended_wall for r in group)
    longest = max(group, key=lambda r: r.duration_s)
    return FinishedEvent(
        behavior="+".join(sorted({b for r in group for b in r.behavior.split("+")})),
        track_id=int(group[0].track_id),
        started_wall=started,
        ended_wall=ended,
        duration_s=(ended - started).total_seconds(),
        confidence=max(float(r.confidence) for r in group),
        bbox=longest.bbox,
        snapshot_path=next((r.snapshot_path for r in group if r.snapshot_path), ""),
        clip_path=group[0].clip_path,
        suspicious_score=max(int(r.suspicious_score) for r in group),
        # "durations" keeps every event's own length, so the row shows each one.
        meta={
            **{k: v for r in group for k, v in r.meta.items()},
            "durations": {b: d for r in group for b, d in r.meta.get("durations", {}).items()},
        },
    )


def merge_overlapping(records: list[FinishedEvent]) -> list[FinishedEvent]:
    """Merge each person's events that overlap in time (for offline video analysis,
    which has no clips to group by)."""
    runs: list[list[FinishedEvent]] = []
    last_run: dict[int, list[FinishedEvent]] = {}
    for record in sorted(records, key=lambda r: r.started_wall):
        run = last_run.get(int(record.track_id))
        if run is not None and record.started_wall <= max(r.ended_wall for r in run):
            run.append(record)
        else:
            run = [record]
            runs.append(run)
            last_run[int(record.track_id)] = run
    return [merge_events(run) for run in runs]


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
    ) -> None:
        self.onset_s = {str(k): float(v) for k, v in dict(onset_s or {}).items()}
        self.default_onset_s = float(default_onset_s)
        self.release_s = float(release_s)
        self.cooldown_s = float(cooldown_s)
        self._active: Dict[Key, ActiveEvent] = {}
        self._candidates: Dict[Key, _Candidate] = {}
        self._releasing: Dict[Key, float] = {}
        self._cooldown_until: Dict[Key, float] = {}

    @property
    def active_events(self) -> Dict[Key, ActiveEvent]:
        return dict(self._active)

    def open_clips(self) -> set[str]:
        """Clip paths still used by an active event (their log row is not complete yet)."""
        return {e.clip_path for e in self._active.values() if e.clip_path}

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
        each event keeps the highest it saw. Started events are live ``ActiveEvent``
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
                present.add(key)
                bbox_tuple = self._bbox_tuple(bbox_by_track.get(tid))

                if key in self._active:
                    self._releasing.pop(key, None)
                    event = self._active[key]
                    event.confidence = float(confidence)
                    if score is not None:
                        event.suspicious_score = max(event.suspicious_score, score)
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
        duration_s = max(0.0, now - event.started_perf)
        event.meta["durations"] = {event.behavior: round(duration_s, 1)}
        return FinishedEvent(
            behavior=event.behavior,
            track_id=event.track_id,
            started_wall=event.started_wall,
            ended_wall=wall_now,
            duration_s=duration_s,
            confidence=event.confidence,
            bbox=event.bbox,
            snapshot_path=event.snapshot_path,
            clip_path=event.clip_path,
            suspicious_score=event.suspicious_score,
            meta=event.meta,
        )

    @staticmethod
    def _bbox_tuple(bbox: Optional[Sequence[float]]) -> Optional[tuple[float, float, float, float]]:
        if bbox is None or len(bbox) < 4:
            return None
        return (float(bbox[0]), float(bbox[1]), float(bbox[2]), float(bbox[3]))
