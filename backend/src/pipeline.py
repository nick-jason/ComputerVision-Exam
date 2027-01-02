"""Single-worker inference pipeline (O2): pose + phone detector + face.

One worker thread owns all three models, so CUDA calls are serialized on a
single thread instead of competing between the display thread and the pose
worker. Per processed frame it runs pose tracking, then (cadenced) phone
detection and face landmarks on that same frame — so all associations use
one consistent timestamp. The display loop only reads the latest completed
result (latest-wins queue).

``process_frame`` is also the synchronous path used when async is disabled.
"""

from __future__ import annotations

import queue
import sys
import threading
import time
from dataclasses import dataclass, field
from typing import Dict, List, Optional

import numpy as np

from .geometry import head_crop_bounds
from .models import DetectionBox, FaceEngine, ObjectEngine, PoseDetection, PoseEngine


@dataclass(slots=True)
class PipelineResult:
    seq: int
    submitted_at: float
    finished_at: float
    pose_ms: float
    total_ms: float
    poses: List[PoseDetection]
    phones: List[DetectionBox]
    detector_ran: bool
    detect_ms: float
    faces: Dict[int, Optional[float]]  # track_id -> MAR (None = no face found)
    ears: Dict[int, Optional[float]] = field(default_factory=dict)  # track_id -> EAR
    frame: Optional[np.ndarray] = None  # the analyzed frame; newer ones may have arrived since


class PipelineEngine:
    def __init__(
        self,
        pose_engine: PoseEngine,
        object_engine: Optional[ObjectEngine] = None,
        face_engine: Optional[FaceEngine] = None,
        detect_every_n: int = 2,
        face_hz: float = 15.0,
        max_face_tracks: int = 2,
        queue_size: int = 1,
        kpt_conf: float = 0.5,
    ) -> None:
        self.pose_engine = pose_engine
        self.object_engine = object_engine
        self.face_engine = face_engine
        self.detect_every_n = max(1, int(detect_every_n))
        self.face_hz = float(face_hz)
        self.max_face_tracks = max(1, int(max_face_tracks))
        self.kpt_conf = float(kpt_conf)

        self._queue: "queue.Queue[object]" = queue.Queue(maxsize=max(1, int(queue_size)))
        self._lock = threading.Lock()
        # Serializes process_frame across the async worker and direct
        # callers (offline video analysis) so models/cadence state are
        # never exercised concurrently.
        self._process_lock = threading.Lock()
        self._latest: Optional[PipelineResult] = None
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._dropped = 0
        self.error: Optional[BaseException] = None

        self._processed = 0
        self._next_face_at = 0.0

    # ------------------------------------------------------------- synchronous

    def process_frame(
        self, seq: int, frame: np.ndarray, submitted_at: Optional[float] = None
    ) -> PipelineResult:
        with self._process_lock:
            return self._process_frame_impl(seq, frame, submitted_at=submitted_at)

    def _process_frame_impl(
        self, seq: int, frame: np.ndarray, submitted_at: Optional[float] = None
    ) -> PipelineResult:
        started = time.perf_counter()
        submitted = started if submitted_at is None else float(submitted_at)

        pose_started = time.perf_counter()
        poses = self.pose_engine.infer(frame)
        pose_ms = (time.perf_counter() - pose_started) * 1000.0

        self._processed += 1
        phones: List[DetectionBox] = []
        detector_ran = False
        detect_ms = 0.0
        if self.object_engine is not None and self._processed % self.detect_every_n == 0:
            detector_ran = True
            detect_started = time.perf_counter()
            try:
                phones = self.object_engine.infer(frame)
            except Exception as exc:
                print(f"[pipeline] phone detector failed, disabling: {exc}", file=sys.stderr, flush=True)
                self.object_engine = None
                phones = []
            detect_ms = (time.perf_counter() - detect_started) * 1000.0

        faces: Dict[int, Optional[float]] = {}
        ears: Dict[int, Optional[float]] = {}
        if (
            self.face_engine is not None
            and poses
            and self.face_hz > 0
            and started >= self._next_face_at
        ):
            self._next_face_at = started + 1.0 / self.face_hz
            for det in poses[: self.max_face_tracks]:
                if det.track_id is None:
                    continue
                mar: Optional[float] = None
                bounds = head_crop_bounds(
                    det.keypoints,
                    frame.shape,
                    kpt_conf=self.kpt_conf,
                    fallback_bbox=det.bbox,
                )
                if bounds is not None:
                    bx1, by1, bx2, by2 = bounds
                    try:
                        face = self.face_engine.detect_crop(frame[by1:by2, bx1:bx2])
                    except Exception as exc:
                        print(f"[pipeline] face landmarks failed, disabling: {exc}", file=sys.stderr, flush=True)
                        self.face_engine = None
                        break
                    if face is not None:
                        mar = face.mar
                        ears[int(det.track_id)] = getattr(face, "ear", None)
                faces[int(det.track_id)] = mar

        finished = time.perf_counter()
        return PipelineResult(
            seq=int(seq),
            submitted_at=submitted,
            finished_at=finished,
            pose_ms=float(pose_ms),
            total_ms=float((finished - started) * 1000.0),
            poses=poses,
            phones=phones,
            detector_ran=detector_ran,
            detect_ms=float(detect_ms),
            faces=faces,
            ears=ears,
            frame=frame,
        )

    def detect_seats(self, frame: np.ndarray) -> List[DetectionBox]:
        """People and chairs in one still frame, for automatic seat boxes.

        Uses the object detector (larger input than pose, no tracker state).
        Raises RuntimeError when there is no detector that knows ``person``."""
        with self._process_lock:
            engine = self.object_engine
            if engine is None:
                raise RuntimeError("the object detector is not loaded")
            classes = engine.class_ids("person", "chair")
            if not engine.class_ids("person"):
                raise RuntimeError("the object detector model has no 'person' class")
            return engine.infer(frame, classes=classes, conf=0.25)

    # ------------------------------------------------------------------- worker

    @property
    def dropped(self) -> int:
        return self._dropped

    @property
    def is_alive(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> "PipelineEngine":
        if self._thread is None or not self._thread.is_alive():
            self._stop.clear()
            self.error = None
            self._thread = threading.Thread(target=self._run, name="inference-pipeline", daemon=True)
            self._thread.start()
        return self

    def submit(self, seq: int, frame: np.ndarray, submitted_at: Optional[float] = None) -> None:
        item = (int(seq), frame, time.perf_counter() if submitted_at is None else float(submitted_at))
        try:
            self._queue.put_nowait(item)
        except queue.Full:
            try:
                self._queue.get_nowait()
                self._dropped += 1
            except queue.Empty:
                pass
            try:
                self._queue.put_nowait(item)
            except queue.Full:
                self._dropped += 1

    def latest(self) -> Optional[PipelineResult]:
        with self._lock:
            return self._latest

    def stop(self, timeout: float = 5.0) -> bool:
        self._stop.set()
        self._wake()
        if self._thread is not None:
            self._thread.join(timeout=timeout)
        return not self.is_alive

    def _wake(self) -> None:
        try:
            self._queue.put_nowait(None)
        except queue.Full:
            try:
                self._queue.get_nowait()
            except queue.Empty:
                pass
            try:
                self._queue.put_nowait(None)
            except queue.Full:
                pass

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                item = self._queue.get(timeout=0.5)
            except queue.Empty:
                continue
            if item is None:
                break
            seq, frame, submitted_at = item  # type: ignore[misc]
            try:
                result = self.process_frame(seq, frame, submitted_at)
            except BaseException as exc:
                with self._lock:
                    self.error = exc
                print(f"[pipeline] inference failed: {exc}", file=sys.stderr, flush=True)
                break
            with self._lock:
                self._latest = result
