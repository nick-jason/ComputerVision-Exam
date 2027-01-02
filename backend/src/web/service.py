"""Per-session frame service for the hosted web version.

Wraps the existing single-worker pipeline + tracking + behaviors + events
(the exact code paths the desktop app uses) behind a simple
``frame in -> JSON-serializable dict out`` interface.

One service instance exists per live WebSocket session: tracking history and
event state are fresh per session. Recording/logging is only enabled for the
owner account; the showcase account is live-only (no frames persisted).
"""

from __future__ import annotations

import itertools
import sys
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

import cv2
import numpy as np

# Reuse the desktop app's behavior evaluation so web/desktop thresholds and
# tags cannot drift apart. (app.py has no import-time side effects.)
from app import _apply_pipeline_result, evaluate_behaviors

from ..alerts import Alerter
from ..behaviors.suspicious import SuspicionScorer
from ..events import EventManager, share_snapshot
from ..logger import EventLogger
from ..overlay import describe_tags, draw_phone_boxes, draw_pose
from ..recorder import Recorder
from ..seats import SeatMap, parse_seats
from ..tracking import TrackManager
from .storage import StorageUploadQueue, storage_key_for_local_path

# Globally monotonic submit sequence across sessions: the shared pipeline
# worker's latest() may still hold the previous session's last result, and
# poll_result() must be able to tell this session's results apart from it.
_SUBMIT_SEQ = itertools.count(1)
_SUBMIT_SEQ_LOCK = threading.Lock()


def decode_jpeg(data: bytes) -> Optional[np.ndarray]:
    """Decode one JPEG frame from the browser; None when undecodable."""
    if not data:
        return None
    frame = cv2.imdecode(np.frombuffer(data, dtype=np.uint8), cv2.IMREAD_COLOR)
    return frame


def _serialize_person(
    det, tags: str, seat: Optional[str] = None, score: int = 0
) -> dict[str, Any]:
    return {
        "track_id": int(det.track_id) if det.track_id is not None else None,
        "seat": seat,
        "score": int(score),
        "activity": describe_tags(tags),
        "bbox": [round(float(v)) for v in det.bbox[:4]],
        "conf": round(float(det.conf), 4),
        "tags": tags,
        "keypoints": [
            [round(float(kp[0]), 1), round(float(kp[1]), 1), round(float(kp[2]), 3)]
            for kp in det.keypoints
        ],
    }


class FrameService:
    """Stateful per-session processing: pipeline -> tracks -> behaviors -> events."""

    def __init__(
        self,
        pipeline,
        *,
        thresholds: Optional[dict] = None,
        kpt_conf: float = 0.5,
        beh_kpt_conf: Optional[float] = None,
        record_enabled: bool = False,
        output_dir: str = "events/owner",
        events_cfg: Optional[dict] = None,
        recording_cfg: Optional[dict] = None,
        alerts_cfg: Optional[dict] = None,
        track_cfg: Optional[dict] = None,
        save_snapshots: bool = True,
        save_clips: bool = True,
        event_db_writer=None,
        storage_queue: Optional[StorageUploadQueue] = None,
        on_finished_event=None,
    ) -> None:
        self.pipeline = pipeline
        # Optional callable(FinishedEvent) for every finished event, even in
        # live-only mode (used by offline video analysis to record results).
        self._on_finished_event = on_finished_event
        self.thresholds = dict(thresholds or {})
        self.kpt_conf = float(kpt_conf)
        self.beh_kpt_conf = float(
            self.thresholds.get("kpt_conf", kpt_conf)
            if beh_kpt_conf is None
            else beh_kpt_conf
        )
        self.record_enabled = bool(record_enabled)
        self.output_dir = str(output_dir)
        self._storage_owner = Path(output_dir).name or "owner"

        track_cfg = track_cfg or {}
        self.tracks = TrackManager(
            window_s=float(track_cfg.get("window_s", 10.0)),
            stale_s=float(track_cfg.get("stale_s", 2.0)),
        )

        events_cfg = events_cfg or {}
        self.event_manager = EventManager(
            onset_s=events_cfg.get("onset_s", {}),
            release_s=float(events_cfg.get("release_s", 0.5)),
            cooldown_s=float(events_cfg.get("cooldown_s", 4.0)),
        )
        self.scorer = SuspicionScorer(self.thresholds)
        self.seat_map = SeatMap()  # empty until the browser sends seats

        recording_cfg = recording_cfg or {}
        self.save_snapshots = bool(save_snapshots)
        self.save_clips = bool(save_clips)
        # Disabled recorder/logger are inert no-ops (no dirs/files created),
        # which is exactly what the live-only showcase account needs.
        self.recorder = Recorder(
            output_dir=self.output_dir,
            pre_roll_s=float(recording_cfg.get("pre_roll_s", 5.0)),
            post_roll_s=float(recording_cfg.get("post_roll_s", 3.0)),
            enabled=self.record_enabled and (self.save_snapshots or self.save_clips),
            max_clip_s=float(recording_cfg.get("max_clip_s", 30.0)),
            snapshot_coalesce_s=float(recording_cfg.get("snapshot_coalesce_s", 2.0)),
            on_clip_written=self._enqueue_clip_upload
            if storage_queue is not None
            else None,
        )
        self._storage_queue = storage_queue
        self.event_logger = EventLogger(
            output_dir=self.output_dir,
            enabled=self.record_enabled,
            db_writer=event_db_writer if self.record_enabled else None,
            # Database-primary logging when Supabase is configured; local
            # files only as a fallback if an insert fails.
            db_only=event_db_writer is not None,
        )
        alerts_cfg = alerts_cfg or {}
        # No local beep on the server: the browser beeps on ALERT payloads.
        # Webhooks go to the owner, so a live-only (showcase) session, whose
        # visitors are not the owner's class, never triggers them.
        self.alerter = Alerter(
            beep_enabled=False,
            telegram_enabled=self.record_enabled and bool(alerts_cfg.get("telegram", False)),
            discord_enabled=self.record_enabled and bool(alerts_cfg.get("discord", False)),
        )
        self._phone_boxes: list = []
        self._latest_frame: Optional[np.ndarray] = None
        self._latest_shape: tuple[int, int] = (640, 480)
        self._seq_counter = itertools.count(1)
        self._first_submitted_seq = -1
        self._last_submitted_seq = -1
        self._closed = False

    def set_seats(self, raw) -> None:
        """Replace the seat zones (browser JSON). Raises ValueError when bad."""
        self.seat_map.set_seats(parse_seats(raw))

    # -------------------------------------------------------------- process

    def process(
        self,
        frame: np.ndarray,
        seq: Optional[int] = None,
        now_perf: Optional[float] = None,
        wall_now: Optional[datetime] = None,
    ) -> dict[str, Any]:
        """Run one frame through the pipeline and return the wire payload."""
        frame_time = time.perf_counter() if now_perf is None else float(now_perf)
        wall = datetime.now() if wall_now is None else wall_now
        frame_seq = next(self._seq_counter) if seq is None else int(seq)

        result = self.pipeline.process_frame(frame_seq, frame, submitted_at=frame_time)
        self._last_submitted_seq = frame_seq
        self._latest_frame = frame
        self._latest_shape = (int(frame.shape[1]), int(frame.shape[0]))
        return self.apply_result(result, wall_now=wall)

    # ------------------------------------------------- async (latest-wins)
    #
    # The web server submits every received frame to the shared pipeline
    # worker (queue=1: a still-queued frame is overwritten by the next one)
    # and polls for completed results. Under load this *drops* stale frames
    # instead of processing an ever-growing backlog in arrival order --
    # the same policy the desktop app uses.

    def submit(
        self,
        frame: np.ndarray,
        now_perf: Optional[float] = None,
    ) -> int:
        """Queue one frame on the pipeline worker; returns its sequence no.

        Sequence numbers are allocated from a process-global counter so
        results from a previous session sharing this worker can never be
        mistaken for this session's.
        """
        frame_time = time.perf_counter() if now_perf is None else float(now_perf)
        submitter = getattr(self.pipeline, "submit", None)
        if submitter is None:
            raise RuntimeError("pipeline does not support async submit()")
        with _SUBMIT_SEQ_LOCK:
            frame_seq = next(_SUBMIT_SEQ)
        if self._first_submitted_seq < 0:
            self._first_submitted_seq = frame_seq
        self._last_submitted_seq = frame_seq
        self._latest_frame = frame
        self._latest_shape = (int(frame.shape[1]), int(frame.shape[0]))
        submitter(frame_seq, frame, submitted_at=frame_time)
        return frame_seq

    def poll_result(self, after_seq: int = -1):
        """Latest completed result *from this session* with seq > after_seq."""
        if self._first_submitted_seq < 0:
            return None
        latest = getattr(self.pipeline, "latest", None)
        if latest is None:
            return None
        result = latest()
        if result is None:
            return None
        seq = int(result.seq)
        if seq < self._first_submitted_seq or seq > self._last_submitted_seq:
            return None
        if seq <= int(after_seq):
            return None
        return result

    def apply_result(self, result, wall_now: Optional[datetime] = None) -> dict[str, Any]:
        """Apply one completed pipeline result (tracks/behaviors/events)."""
        wall = datetime.now() if wall_now is None else wall_now
        frame_seq = int(result.seq)
        frame = self._latest_frame
        self.tracks.update(
            result.poses, now=result.submitted_at, kpt_conf=self.beh_kpt_conf
        )
        updated_boxes = _apply_pipeline_result(
            self.tracks, result, self.thresholds, self.beh_kpt_conf
        )
        if updated_boxes is not None:
            self._phone_boxes = updated_boxes

        annotations, counts, active_map, signals_by_track = evaluate_behaviors(
            self.tracks, self.thresholds, self.beh_kpt_conf
        )
        seats = self.seat_map.assign(
            result.submitted_at,
            {
                int(det.track_id): (det.bbox, det.keypoints)
                for det in result.poses
                if det.track_id is not None
            },
            self._latest_shape,
        )
        active_map, suspicious_by_track = self.scorer.step(
            result.submitted_at,
            active_map,
            signals_by_track,
            self.tracks.tracks.keys(),
            seats={t: self.seat_map.seat_of(t) for t in self.tracks.tracks},
        )
        bbox_by_track = {
            tid: state.latest.bbox
            for tid, state in self.tracks.tracks.items()
            if state.latest is not None
        }
        started, finished = self.event_manager.update(
            active_map,
            now_perf=result.submitted_at,
            wall_now=wall,
            bbox_by_track=bbox_by_track,
            suspicious_by_track=suspicious_by_track,
        )
        self.scorer.annotate(self.event_manager.active_events.values())
        if self._on_finished_event is not None:
            for record in finished:
                try:
                    self._on_finished_event(record)
                except Exception as exc:
                    print(f"[web] finished-event callback failed: {exc}", file=sys.stderr, flush=True)

        if self.record_enabled and frame is not None:
            self._record(
                result.poses, frame, result.submitted_at, started, finished, annotations
            )
        # After _record so the webhook can attach the snapshot. The browser
        # beep rides the "alerts" payload below.
        for event in started:
            self.alerter.notify(event)

        people = [
            _serialize_person(
                det,
                annotations.get(int(det.track_id), "") if det.track_id is not None else "",
                seats.get(int(det.track_id)) if det.track_id is not None else None,
                suspicious_by_track.get(int(det.track_id), 0) if det.track_id is not None else 0,
            )
            for det in result.poses
        ]
        phones = [
            {
                "bbox": [round(float(v)) for v in box.bbox[:4]],
                "conf": round(float(box.conf), 4),
                "label": box.label,
            }
            for box in self._phone_boxes
        ]
        return {
            "type": "result",
            "seq": frame_seq,
            "width": int(self._latest_shape[0]),
            "height": int(self._latest_shape[1]),
            "infer_ms": round(float(result.pose_ms), 1),
            "total_ms": round(float(result.total_ms), 1),
            "dropped": int(getattr(self.pipeline, "dropped", 0) or 0),
            "people": people,
            "seats": self.seat_map.seats,
            "phones": phones,
            "counts": counts,
            "suspicious_scores": {
                str(int(tid)): int(score) for tid, score in suspicious_by_track.items()
            },
            "suspicious_threshold": int(self.thresholds.get("suspicious_threshold", 50)),
            "alerts": [
                {
                    "behavior": e.behavior,
                    "track_id": int(e.track_id),
                    "suspicious_score": int(e.suspicious_score),
                }
                for e in started
            ],
            "active_events": [
                {"track_id": int(tid), "behavior": behavior}
                for (tid, behavior) in self.event_manager.active_events
            ],
            "recording": bool(self.record_enabled and self.recorder.is_recording),
            "record_enabled": self.record_enabled,
        }

    def _enqueue_clip_upload(self, clip_path: str) -> None:
        if self._storage_queue is None:
            return
        self._storage_queue.enqueue(
            clip_path, storage_key_for_local_path(clip_path, self._storage_owner)
        )

    def _record(self, detections, frame, frame_time, started, finished, annotations) -> None:
        """Desktop-parity recording: overlay is drawn on a copy, then the
        recorder ring/snapshots/clips and logger run exactly as in app.py."""
        record_frame = frame.copy()
        draw_pose(
            record_frame,
            detections,
            kpt_conf=self.kpt_conf,
            annotations=annotations,
        )
        draw_phone_boxes(record_frame, self._phone_boxes)
        self.recorder.add_frame(record_frame, frame_time)
        for event in started:
            if self.save_clips:
                event.clip_path = self.recorder.start_clip(
                    event.behavior,
                    event.track_id,
                    event.started_perf,
                    event.started_wall,
                )
            if self.save_snapshots and not share_snapshot(event, self.event_manager.active_events.values()):
                event.snapshot_path = self.recorder.save_snapshot(
                    record_frame,
                    event.behavior,
                    event.track_id,
                    event.started_wall,
                    start_perf=event.started_perf,
                )
                if event.snapshot_path:
                    # The same moment without overlay, for feedback to train on.
                    clean = Path(self.output_dir) / "clean" / Path(event.snapshot_path).name
                    if not clean.exists():
                        clean.parent.mkdir(parents=True, exist_ok=True)
                        cv2.imwrite(str(clean), frame)
                        # Where the person is in this exact picture, as 0-1 fractions.
                        # event.bbox keeps moving, and a reused picture is from another moment.
                        h, w = frame.shape[:2]
                        x1, y1, x2, y2 = np.clip(np.array(event.bbox) / (w, h, w, h), 0.0, 1.0).tolist()
                        if x2 > x1 and y2 > y1:
                            event.meta["person_box"] = [round(v, 4) for v in (x1, y1, x2, y2)]
                if event.snapshot_path and self._storage_queue is not None:
                    self._storage_queue.enqueue(
                        event.snapshot_path,
                        storage_key_for_local_path(
                            event.snapshot_path, self._storage_owner
                        ),
                    )
        for record in finished:
            self.event_logger.log(record)
        if not self.recorder.is_recording:
            self.event_logger.flush_pending_groups(self.event_manager.open_clips())

    # ---------------------------------------------------------------- misc

    def close(self) -> None:
        """Flush active events and stop the clip writer (session end)."""
        if self._closed:
            return
        self._closed = True
        try:
            flushed = self.event_manager.flush_all(time.perf_counter(), datetime.now())
            if self._on_finished_event is not None:
                for record in flushed:
                    try:
                        self._on_finished_event(record)
                    except Exception as exc:
                        print(f"[web] finished-event callback failed: {exc}", file=sys.stderr, flush=True)
            if self.record_enabled:
                for record in flushed:
                    self.event_logger.log(record)
        except Exception:
            pass
        try:
            self.recorder.stop()
        except Exception:
            pass
        if self._storage_queue is not None:
            try:
                self._storage_queue.stop(timeout=10.0)
            except Exception:
                pass
        if self.record_enabled:
            try:
                self.event_logger.flush_pending_groups()
            except Exception:
                pass

    @property
    def output_path(self) -> Path:
        return Path(self.output_dir)
