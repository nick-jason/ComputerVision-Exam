"""Snapshot + clip recorder (M4).

Frames are kept in a timestamped ring buffer covering the pre-roll window.
On an event start the app calls ``start_clip`` (which snapshots the ring as
the clip's first frames) and then keeps feeding ``add_frame`` until the
post-roll elapses; the clip is then encoded by a background writer thread so
the display loop never blocks on video I/O.

Ownership note: ``add_frame`` stores the array **without copying**. Callers
must not mutate a frame after handing it over (in ``app.py`` frames are
added only after all drawing for that frame is done).
"""

from __future__ import annotations

import queue
import sys
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Optional

import numpy as np


@dataclass(slots=True)
class _PendingClip:
    path: Path
    behavior: str
    track_id: int
    start_perf: float
    end_perf: float
    limit_perf: float  # hard end: first frame + max_clip_s
    frames: list = field(default_factory=list)


class Recorder:
    def __init__(
        self,
        output_dir: str = "events",
        pre_roll_s: float = 5.0,
        post_roll_s: float = 3.0,
        fps_hint: float = 30.0,
        enabled: bool = True,
        max_clip_s: float = 30.0,
        snapshot_coalesce_s: float = 2.0,
        on_clip_written=None,
    ) -> None:
        self.enabled = bool(enabled)
        # Optional callable(path_str) after a clip file is fully written
        # (web Stage 3 Storage uploads). Desktop behaviour unchanged.
        self._on_clip_written = on_clip_written
        self.output_dir = Path(output_dir)
        self.snapshots_dir = self.output_dir / "snapshots"
        self.clips_dir = self.output_dir / "clips"
        self.pre_roll_s = float(pre_roll_s)
        self.post_roll_s = float(post_roll_s)
        self.fps_hint = float(fps_hint)
        self.max_clip_s = float(max_clip_s)
        self.snapshot_coalesce_s = float(snapshot_coalesce_s)
        self._last_snapshot_path = ""
        self._last_snapshot_perf = float("-inf")
        self._ring: deque = deque()
        self._pending: list[_PendingClip] = []
        self._last_clip: Optional[_PendingClip] = None
        self._lock = threading.Lock()
        self._write_queue: "queue.Queue[object]" = queue.Queue()
        self._writer: Optional[threading.Thread] = None
        self._writer_lock = threading.Lock()
        if self.enabled:
            self.snapshots_dir.mkdir(parents=True, exist_ok=True)
            self.clips_dir.mkdir(parents=True, exist_ok=True)

    @property
    def is_recording(self) -> bool:
        with self._lock:
            return bool(self._pending)

    # ------------------------------------------------------------------ frames

    def add_frame(self, frame: np.ndarray, timestamp: float) -> None:
        if not self.enabled or frame is None:
            return
        ts = float(timestamp)
        completed: list[_PendingClip] = []
        with self._lock:
            self._ring.append((ts, frame))
            cutoff = ts - self.pre_roll_s
            while self._ring and self._ring[0][0] < cutoff:
                self._ring.popleft()

            for clip in self._pending:
                clip.frames.append((ts, frame))
            still_pending: list[_PendingClip] = []
            for clip in self._pending:
                if ts >= clip.end_perf:
                    completed.append(clip)
                else:
                    still_pending.append(clip)
            self._pending = still_pending

        for clip in completed:
            self._enqueue_write(clip)

    # ------------------------------------------------------------------ outputs

    def save_snapshot(
        self,
        frame: np.ndarray,
        behavior: str,
        track_id: int,
        started_wall: datetime,
        start_perf: Optional[float] = None,
    ) -> str:
        """Save a snapshot, coalescing bursts: if a snapshot for this track
        was taken within ``snapshot_coalesce_s``, reuse its path instead of
        writing a near-duplicate file for a simultaneous alert."""
        if not self.enabled or frame is None:
            return ""
        if start_perf is not None and self._last_snapshot_path:
            age = float(start_perf) - self._last_snapshot_perf
            if 0.0 <= age <= self.snapshot_coalesce_s and Path(self._last_snapshot_path).exists():
                return self._last_snapshot_path
        import cv2

        path = self._unique_path(self.snapshots_dir, self._stem(behavior, track_id, started_wall), ".jpg")
        try:
            if cv2.imwrite(str(path), frame):
                self._last_snapshot_path = str(path)
                if start_perf is not None:
                    self._last_snapshot_perf = float(start_perf)
                return str(path)
            print(f"[recorder] snapshot write failed: {path}", file=sys.stderr, flush=True)
        except Exception as exc:
            print(f"[recorder] snapshot failed: {exc}", file=sys.stderr, flush=True)
        return ""

    def start_clip(
        self, behavior: str, track_id: int, start_perf: float, started_wall: datetime
    ) -> str:
        """Begin (or join) a clip at ``start_perf``; returns the .mp4 path.

        Coalescing: a clip shows the whole frame, so one clip serves every
        behavior and person at that moment. An alert joins the clip that is
        recording (extending its post-roll), or reuses the last one if that
        footage already covers the event's start.
        A clip is never longer than ``max_clip_s``, pre-roll included.
        """
        if not self.enabled:
            return ""
        now = float(start_perf)
        with self._lock:
            last = self._last_clip
            if last is not None and now <= last.end_perf:
                if last in self._pending:
                    last.end_perf = min(
                        last.limit_perf, max(last.end_perf, now + self.post_roll_s)
                    )
                return str(last.path)

            path = self._unique_path(self.clips_dir, self._stem(behavior, track_id, started_wall), ".mp4")
            limit = (self._ring[0][0] if self._ring else now) + self.max_clip_s
            clip = _PendingClip(
                path=path,
                behavior=str(behavior),
                track_id=int(track_id),
                start_perf=now,
                end_perf=min(limit, now + self.post_roll_s),
                limit_perf=limit,
                frames=list(self._ring),
            )
            self._pending.append(clip)
            self._last_clip = clip
        return str(path)

    def stop(self, timeout: float | None = None) -> bool:
        """Finalize pending clips and stop the writer. True if fully stopped.

        By default this waits as long as the queued clips need to encode --
        a fixed short cap silently abandoned clips at session end."""
        with self._lock:
            pending = list(self._pending)
            self._pending = []
        for clip in pending:
            self._enqueue_write(clip)
        self._enqueue_write(None)
        with self._writer_lock:
            writer = self._writer
        if writer is not None:
            writer.join(timeout=timeout)
            return not writer.is_alive()
        return True

    # ------------------------------------------------------------------- internals

    @staticmethod
    def _stem(behavior: str, track_id: int, when: datetime) -> str:
        stamp = when.strftime("%Y%m%d_%H%M%S") + f"_{when.microsecond // 1000:03d}"
        return f"{stamp}_{behavior}_{int(track_id)}"

    @staticmethod
    def _unique_path(directory: Path, stem: str, suffix: str) -> Path:
        candidate = directory / f"{stem}{suffix}"
        counter = 1
        while candidate.exists():
            candidate = directory / f"{stem}_{counter}{suffix}"
            counter += 1
        return candidate

    def _enqueue_write(self, clip: Optional[_PendingClip]) -> None:
        with self._writer_lock:
            if self._writer is None or not self._writer.is_alive():
                self._writer = threading.Thread(
                    target=self._writer_loop, name="clip-writer", daemon=True
                )
                self._writer.start()
        if clip is None:
            self._write_queue.put(None)
        else:
            self._write_queue.put((clip.path, list(clip.frames)))
            clip.frames = []  # the writer has its copy; _last_clip must not hold them

    def _writer_loop(self) -> None:
        while True:
            job = self._write_queue.get()
            if job is None:
                break
            path, frames = job  # type: ignore[misc]
            self._write_clip(path, frames)
            if self._on_clip_written is not None and Path(path).exists():
                try:
                    self._on_clip_written(str(path))
                except Exception as exc:
                    print(f"[recorder] clip-written callback failed: {exc}", file=sys.stderr, flush=True)

    # suffix -> codec that last produced a validated clip (avoids retrying a
    # broken encoder for every clip; some OpenCV builds report a writer as
    # "opened" for avc1 yet produce no file when frames are written).
    _working_codecs: dict[str, str] = {}

    def _write_clip(self, path: Path, frames: list) -> None:
        if not frames:
            return
        import cv2

        fps = self._estimate_fps(frames)
        height, width = frames[0][1].shape[:2]
        size = (int(width), int(height))
        suffix = path.suffix.lower()
        codec_order = ["avc1", "H264", "mp4v"] if suffix == ".mp4" else ["VP80", "mp4v"]
        cached = self._working_codecs.get(suffix)
        if cached in codec_order:
            codec_order.remove(cached)
            codec_order.insert(0, cached)
        for code in codec_order:
            try:
                writer = cv2.VideoWriter(
                    str(path), cv2.VideoWriter_fourcc(*code), fps, size
                )
                if not writer.isOpened():
                    writer.release()
                    continue
                try:
                    for _ts, frame in frames:
                        writer.write(frame)
                finally:
                    writer.release()
            except Exception as exc:
                print(f"[recorder] clip codec {code} failed ({path}): {exc}", file=sys.stderr, flush=True)
            if self._clip_is_valid(path):
                self._working_codecs[suffix] = code
                return
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass
        print(f"[recorder] could not write clip with any codec: {path}", file=sys.stderr, flush=True)

    @staticmethod
    def _clip_is_valid(path: Path) -> bool:
        """A written clip only counts if it exists and its first frame reads back."""
        try:
            import cv2

            if not path.is_file() or path.stat().st_size == 0:
                return False
            capture = cv2.VideoCapture(str(path))
            try:
                ok, _frame = capture.read()
                return bool(ok)
            finally:
                capture.release()
        except Exception:
            return False

    def _estimate_fps(self, frames: list) -> float:
        timestamps = [float(ts) for ts, _ in frames[1:]]
        diffs = [b - a for a, b in zip([float(t) for t, _ in frames[:-1]], timestamps)]
        diffs = [d for d in diffs if d > 1e-6]
        if not diffs:
            return max(1.0, min(60.0, self.fps_hint))
        median_dt = float(np.median(diffs))
        if median_dt <= 0:
            return max(1.0, min(60.0, self.fps_hint))
        return float(max(1.0, min(60.0, 1.0 / median_dt)))
