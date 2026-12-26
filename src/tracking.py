"""Per-track temporal history for pose detections.

ByteTrack (inside Ultralytics) assigns the IDs; this module keeps a rolling
window of timestamped keypoint samples per ID so behavior rules can measure
displacement over real time rather than frame counts.
"""

from __future__ import annotations

import time
from collections import deque
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional

import numpy as np

from .models import PoseDetection


@dataclass(slots=True)
class TrackSample:
    timestamp: float
    keypoints: np.ndarray
    bbox: np.ndarray
    conf: float


@dataclass(slots=True)
class FaceSample:
    """One face-landmark attempt: MAR/EAR values, or None when no face found."""

    timestamp: float
    mar: Optional[float]
    ear: Optional[float] = None


@dataclass(slots=True)
class DeviceSample:
    """Whether earbuds/smartwatch were near this person at an instant."""

    timestamp: float
    earbuds: bool
    smartwatch: bool


@dataclass(slots=True)
class PhoneSample:
    """Whether a detected phone was near this person at an instant.

    ``score`` is the best normalized phone-to-person distance from
    ``phone_near_person`` (inf when no phone was detected)."""

    timestamp: float
    near: bool
    score: float = float("inf")


@dataclass(slots=True)
class TrackState:
    track_id: int
    samples: deque = field(default_factory=deque)
    face_samples: deque = field(default_factory=deque)
    phone_samples: deque = field(default_factory=deque)
    device_samples: deque = field(default_factory=deque)
    first_seen: float = 0.0
    last_seen: float = 0.0

    @property
    def latest(self) -> Optional[TrackSample]:
        return self.samples[-1] if self.samples else None

    def add(self, sample: TrackSample, window_s: float) -> None:
        if not self.samples:
            self.first_seen = sample.timestamp
        self.samples.append(sample)
        self.last_seen = sample.timestamp
        cutoff = sample.timestamp - float(window_s)
        while len(self.samples) > 1 and self.samples[0].timestamp < cutoff:
            self.samples.popleft()
        while self.face_samples and self.face_samples[0].timestamp < cutoff:
            self.face_samples.popleft()
        while self.phone_samples and self.phone_samples[0].timestamp < cutoff:
            self.phone_samples.popleft()
        while self.device_samples and self.device_samples[0].timestamp < cutoff:
            self.device_samples.popleft()

    def add_face(
        self, timestamp: float, mar: Optional[float], window_s: float, ear: Optional[float] = None
    ) -> None:
        self.face_samples.append(FaceSample(float(timestamp), mar, ear))
        self._prune_aux(self.face_samples, float(timestamp) - float(window_s))

    def add_device(self, timestamp: float, earbuds: bool, smartwatch: bool, window_s: float) -> None:
        self.device_samples.append(
            DeviceSample(float(timestamp), bool(earbuds), bool(smartwatch))
        )
        self._prune_aux(self.device_samples, float(timestamp) - float(window_s))

    def add_phone(
        self, timestamp: float, near: bool, window_s: float, score: float = float("inf")
    ) -> None:
        self.phone_samples.append(
            PhoneSample(float(timestamp), bool(near), float(score))
        )
        self._prune_aux(self.phone_samples, float(timestamp) - float(window_s))

    @staticmethod
    def _prune_aux(samples: deque, cutoff: float) -> None:
        while len(samples) > 1 and samples[0].timestamp < cutoff:
            samples.popleft()

    def face_window(self, seconds: float) -> List[FaceSample]:
        if not self.face_samples:
            return []
        end = self.face_samples[-1].timestamp
        start = end - float(seconds)
        return [s for s in self.face_samples if s.timestamp >= start]

    def phone_window(self, seconds: float) -> List[PhoneSample]:
        if not self.phone_samples:
            return []
        end = self.phone_samples[-1].timestamp
        start = end - float(seconds)
        return [s for s in self.phone_samples if s.timestamp >= start]

    def device_window(self, seconds: float) -> List[DeviceSample]:
        if not self.device_samples:
            return []
        end = self.device_samples[-1].timestamp
        start = end - float(seconds)
        return [s for s in self.device_samples if s.timestamp >= start]

    def window(self, seconds: float, now: Optional[float] = None) -> List[TrackSample]:
        """Samples from the last ``seconds`` up to the latest sample."""
        if not self.samples:
            return []
        end = self.samples[-1].timestamp if now is None else float(now)
        start = end - float(seconds)
        return [s for s in self.samples if s.timestamp >= start]

    def pair_within(self, seconds: float) -> Optional[tuple[TrackSample, TrackSample]]:
        """(oldest, latest) samples spanning roughly ``seconds`` of history.

        Returns None when the track is too new (span < 60% of the window) so
        rules do not fire on a single flicker right after a person appears.
        """
        if len(self.samples) < 2:
            return None
        latest = self.samples[-1]
        target = latest.timestamp - float(seconds)
        oldest = self.samples[0]
        for sample in self.samples:
            if sample.timestamp >= target:
                oldest = sample
                break
        span = latest.timestamp - oldest.timestamp
        if span < 0.6 * float(seconds) or span <= 0:
            return None
        return oldest, latest


class TrackManager:
    """Rolling per-ID sample history with stale-track pruning."""

    def __init__(
        self,
        window_s: float = 3.0,
        max_samples: int = 180,
        stale_s: float = 2.0,
    ) -> None:
        self.window_s = float(window_s)
        self.max_samples = int(max_samples)
        self.stale_s = float(stale_s)
        self._tracks: Dict[int, TrackState] = {}

    @property
    def tracks(self) -> Dict[int, TrackState]:
        return dict(self._tracks)

    def __len__(self) -> int:
        return len(self._tracks)

    def get(self, track_id: int) -> Optional[TrackState]:
        return self._tracks.get(int(track_id))

    def update(
        self,
        detections: Iterable[PoseDetection],
        now: Optional[float] = None,
        kpt_conf: float = 0.5,
    ) -> None:
        """Append one sample per tracked detection. ``now`` should be the
        frame's capture/submission time (perf_counter clock), not wall time —
        pass the same clock you use for async result timestamps."""
        timestamp = time.perf_counter() if now is None else float(now)

        for det in detections:
            if det.track_id is None:
                # Without an ID samples cannot be associated over time.
                continue
            track_id = int(det.track_id)
            state = self._tracks.get(track_id)
            if state is None:
                state = TrackState(track_id=track_id)
                self._tracks[track_id] = state
            state.add(
                TrackSample(
                    timestamp=timestamp,
                    keypoints=np.asarray(det.keypoints, dtype=np.float32).copy(),
                    bbox=np.asarray(det.bbox, dtype=np.float32).copy(),
                    conf=float(det.conf),
                ),
                window_s=self.window_s,
            )
            while len(state.samples) > self.max_samples:
                state.samples.popleft()

        self._prune(timestamp)

    def add_face(
        self, track_id: int, timestamp: float, mar: Optional[float], ear: Optional[float] = None
    ) -> None:
        state = self._state_for(track_id, timestamp)
        if state is not None:
            state.add_face(float(timestamp), mar, self.window_s, ear=ear)

    def add_device(
        self, track_id: int, timestamp: float, earbuds: bool, smartwatch: bool
    ) -> None:
        state = self._state_for(track_id, timestamp)
        if state is not None:
            state.add_device(float(timestamp), bool(earbuds), bool(smartwatch), self.window_s)

    def add_phone(
        self, track_id: int, timestamp: float, near: bool, score: float = float("inf")
    ) -> None:
        state = self._state_for(track_id, timestamp)
        if state is not None:
            state.add_phone(float(timestamp), bool(near), self.window_s, float(score))

    def _state_for(self, track_id: int, timestamp: float) -> Optional[TrackState]:
        track_id = int(track_id)
        state = self._tracks.get(track_id)
        if state is None:
            state = TrackState(track_id=track_id, first_seen=float(timestamp), last_seen=float(timestamp))
            self._tracks[track_id] = state
        return state

    def _prune(self, now: float) -> None:
        stale = [
            track_id
            for track_id, state in self._tracks.items()
            if now - state.last_seen > self.stale_s
        ]
        for track_id in stale:
            del self._tracks[track_id]
