"""Ultralytics YOLO wrappers.

M1 only needs pose estimation. Later milestones add ObjectEngine (phone
detection, M3) and FaceEngine (MediaPipe landmarks, M3) to this module.
"""

from __future__ import annotations

import queue
import shutil
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional

import numpy as np

from .geometry import mouth_aspect_ratio

# COCO-17 keypoint order produced by yolo26n-pose.
KEYPOINT_NAMES = (
    "nose",
    "left_eye",
    "right_eye",
    "left_ear",
    "right_ear",
    "left_shoulder",
    "right_shoulder",
    "left_elbow",
    "right_elbow",
    "left_wrist",
    "right_wrist",
    "left_hip",
    "right_hip",
    "left_knee",
    "right_knee",
    "left_ankle",
    "right_ankle",
)

# Pairs of keypoint indices drawn as bones.
SKELETON_EDGES = (
    (5, 7), (7, 9), (6, 8), (8, 10),        # arms
    (5, 6),                                  # shoulders
    (5, 11), (6, 12), (11, 12),              # torso
    (11, 13), (13, 15), (12, 14), (14, 16),  # legs
    (0, 1), (0, 2), (1, 3), (2, 4),          # head
    (0, 5), (0, 6),                          # neck
)


@dataclass(slots=True)
class PoseDetection:
    """One tracked person: box in pixels plus 17 (x, y, confidence) keypoints."""

    track_id: Optional[int]
    bbox: np.ndarray
    conf: float
    keypoints: np.ndarray


@dataclass(slots=True)
class LatestPoseResult:
    """Most recently completed async pose inference."""

    seq: int
    detections: List[PoseDetection]
    infer_ms: float
    submitted_at: float
    finished_at: float


@dataclass(slots=True)
class DetectionBox:
    """One generic object detection (used for the COCO `cell phone` class)."""

    bbox: np.ndarray
    conf: float
    label: str
    class_id: int


@dataclass(slots=True)
class FaceDetection:
    """Face landmarks for one crop, in crop pixel coordinates."""

    mar: float
    landmarks: np.ndarray
    confidence: Optional[float] = None


def _resolve_quantize(quantize, half: bool, device: str):
    """Normalize legacy `half` + current `quantize` args to one value.

    Returns 16/"fp16" only on CUDA, otherwise None (FP32/default)."""
    is_cuda = str(device).startswith("cuda")
    if quantize is not None:
        result = quantize
    elif half:
        result = 16 if is_cuda else None
    else:
        result = None
    if result in (16, "fp16") and not is_cuda:
        result = None
    return result


def ensure_weights(path: str) -> str:
    """Return a local checkpoint path, downloading from Ultralytics if missing."""
    target = Path(path)
    if target.exists():
        return str(target)

    target.parent.mkdir(parents=True, exist_ok=True)
    # Ultralytics downloads known asset names into the working directory, so we
    # fetch by filename and then move the file into models/.
    from ultralytics import YOLO

    YOLO(target.name)
    downloaded = Path(target.name)
    if downloaded.exists() and downloaded.resolve() != target.resolve():
        shutil.move(str(downloaded), str(target))

    if not target.exists():
        raise FileNotFoundError(f"Could not obtain weights: {path}")
    return str(target)


def engine_path(weights: str, imgsz: int, device: str) -> Optional[str]:
    """Prebuilt TensorRT engine for these .pt weights at this imgsz, if present.

    Engines have a fixed input size, so tools/export_engines.py names them
    ``<stem>-<imgsz>.engine``; a different --imgsz simply falls back to .pt."""
    path = Path(weights)
    if not str(device).startswith("cuda") or path.suffix.lower() != ".pt":
        return None
    engine = path.with_name(f"{path.stem}-{int(imgsz)}.engine")
    return str(engine) if engine.exists() else None


class PoseEngine:
    """YOLO26n-pose with built-in tracking (ByteTrack by default)."""

    def __init__(
        self,
        weights: str = "yolo26n-pose.pt",
        device: str = "cpu",
        imgsz: int = 640,
        conf: float = 0.25,
        iou: float = 0.7,
        tracker: str = "bytetrack.yaml",
        kpt_conf: float = 0.5,
        verbose: bool = False,
        half: bool = False,
        quantize: int | str | None = None,
    ) -> None:
        from ultralytics import YOLO

        self.weights = ensure_weights(weights)
        self.model = YOLO(self.weights)
        self.device = device
        self.imgsz = int(imgsz)
        self.conf = float(conf)
        self.iou = float(iou)
        self.tracker = tracker
        self.kpt_conf = float(kpt_conf)
        self.verbose = verbose
        # FP16 only helps (and is only supported here) on CUDA; stay FP32 on CPU.
        # `half` is kept as a legacy alias; Ultralytics now uses `quantize`
        # (16 = FP16, 32 = FP32, None = default) and warns if `half` is passed.
        self.quantize = _resolve_quantize(quantize, half, device)
        # Exported artifacts (ONNX/TensorRT) carry their precision baked in;
        # passing quantize to their predictors is meaningless/warned against.
        if Path(weights).suffix.lower() in (".onnx", ".engine", ".trt"):
            self.quantize = None
        self.half = self.quantize in (16, "fp16")

    def warmup(self) -> None:
        """Blank inferences so CUDA kernels/allocations are ready.

        Warms both ``predict`` and the ``track`` path (tracker init +
        autotune for the tracking predictor), so the first real frame
        does not stall for a minute inside the async worker.
        """
        blank = np.zeros((480, 640, 3), dtype=np.uint8)
        self.model.predict(
            blank,
            imgsz=self.imgsz,
            device=self.device,
            quantize=self.quantize,
            verbose=False,
        )
        try:
            self.infer(blank)
        except Exception as exc:
            print(f"[pose] track warmup failed (continuing): {exc}", file=sys.stderr, flush=True)

    def infer(self, frame: np.ndarray) -> List[PoseDetection]:
        results = self.model.track(
            source=frame,
            persist=True,
            tracker=self.tracker,
            classes=[0],  # pose model only knows 'person'
            conf=self.conf,
            iou=self.iou,
            imgsz=self.imgsz,
            device=self.device,
            quantize=self.quantize,
            verbose=self.verbose,
        )
        return _parse_pose(results)


class AsyncPoseEngine:
    """Run a PoseEngine on a worker thread; the caller never blocks on inference.

    Latest-wins policy: at most ``queue_size`` frames wait pending, and a new
    submission drops the oldest pending frame instead of queueing stale work.
    The caller owns each submitted frame array — pass a copy if the original
    will be drawn on or reused. Detections are returned in the pixel
    coordinates of the frame they were inferred from (same capture resolution
    in this app, so they can be drawn directly on newer frames).
    """

    def __init__(self, engine: PoseEngine, queue_size: int = 1) -> None:
        self.engine = engine
        self._queue: "queue.Queue[object]" = queue.Queue(maxsize=max(1, int(queue_size)))
        self._lock = threading.Lock()
        self._latest: Optional[LatestPoseResult] = None
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._dropped = 0
        self.error: Optional[BaseException] = None

    @property
    def dropped(self) -> int:
        """Frames discarded because a newer frame replaced them while busy."""
        return self._dropped

    @property
    def is_alive(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> "AsyncPoseEngine":
        if self._thread is None or not self._thread.is_alive():
            self._stop.clear()
            self._thread = threading.Thread(
                target=self._run, name="pose-inference", daemon=True
            )
            self._thread.start()
        return self

    def submit(
        self, seq: int, frame: np.ndarray, submitted_at: Optional[float] = None
    ) -> None:
        item = (int(seq), frame, time.perf_counter() if submitted_at is None else submitted_at)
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

    def latest(self) -> Optional[LatestPoseResult]:
        with self._lock:
            return self._latest

    def stop(self, timeout: float = 5.0) -> bool:
        """Signal the worker to exit. Returns True if it stopped in time."""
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
            started = time.perf_counter()
            try:
                detections = self.engine.infer(frame)
            except BaseException as exc:  # keep the worker from dying silently
                with self._lock:
                    self.error = exc
                print(f"[async-pose] inference failed: {exc}", file=sys.stderr, flush=True)
                break

            finished = time.perf_counter()
            with self._lock:
                self._latest = LatestPoseResult(
                    seq=int(seq),
                    detections=detections,
                    infer_ms=1000.0 * (finished - started),
                    submitted_at=float(submitted_at),
                    finished_at=finished,
                )


class ObjectEngine:
    """Generic YOLO object detection (M3: COCO `cell phone`, class 67)."""

    def __init__(
        self,
        weights: str = "models/yolo26n.pt",
        device: str = "cpu",
        imgsz: int = 640,
        conf: float = 0.25,
        iou: float = 0.7,
        classes: tuple[int, ...] = (67,),
        verbose: bool = False,
        half: bool = False,
        quantize: int | str | None = None,
    ) -> None:
        from ultralytics import YOLO

        self.weights = ensure_weights(weights)
        self.model = YOLO(self.weights)
        self.device = device
        self.imgsz = int(imgsz)
        self.conf = float(conf)
        self.iou = float(iou)
        self.classes = [int(c) for c in classes]
        self.verbose = verbose
        self.quantize = _resolve_quantize(quantize, half, device)
        if Path(weights).suffix.lower() in (".onnx", ".engine", ".trt"):
            self.quantize = None
        self.half = self.quantize in (16, "fp16")

    def warmup(self) -> None:
        blank = np.zeros((480, 640, 3), dtype=np.uint8)
        self.model.predict(
            blank,
            imgsz=self.imgsz,
            device=self.device,
            quantize=self.quantize,
            verbose=False,
        )

    def infer(self, frame: np.ndarray) -> List[DetectionBox]:
        results = self.model.predict(
            source=frame,
            classes=self.classes or None,
            conf=self.conf,
            iou=self.iou,
            imgsz=self.imgsz,
            device=self.device,
            quantize=self.quantize,
            verbose=self.verbose,
        )
        if not results:
            return []
        result = results[0]
        if result.boxes is None or len(result.boxes) == 0:
            return []

        boxes = result.boxes.xyxy.detach().cpu().numpy()
        confs = result.boxes.conf.detach().cpu().numpy()
        classes = result.boxes.cls.detach().cpu().numpy().astype(int)
        names = getattr(result, "names", {}) or {}
        detections: List[DetectionBox] = []
        for i in range(len(boxes)):
            class_id = int(classes[i])
            detections.append(
                DetectionBox(
                    bbox=boxes[i].astype(np.float32),
                    conf=float(confs[i]),
                    label=str(names.get(class_id, class_id)),
                    class_id=class_id,
                )
            )
        return detections


class FaceEngine:
    """MediaPipe Face Landmarker on a BGR head crop (M3, for talking)."""

    def __init__(
        self,
        model_path: str = "models/face_landmarker.task",
        num_faces: int = 1,
        min_face_detection_confidence: float = 0.5,
    ) -> None:
        path = Path(model_path)
        if not path.exists():
            raise FileNotFoundError(f"Face landmarker model not found: {model_path}")

        import mediapipe as mp
        from mediapipe.tasks import python as mp_python
        from mediapipe.tasks.python import vision

        self._mp = mp
        options = vision.FaceLandmarkerOptions(
            base_options=mp_python.BaseOptions(model_asset_path=str(path)),
            running_mode=vision.RunningMode.IMAGE,
            num_faces=int(num_faces),
            min_face_detection_confidence=float(min_face_detection_confidence),
        )
        self._landmarker = vision.FaceLandmarker.create_from_options(options)
        # Initialize the inference graph now (blank crop: no face, returns None)
        # so the first real face attempt does not stall the pipeline worker.
        try:
            self.detect_crop(np.zeros((128, 128, 3), dtype=np.uint8))
        except Exception:
            pass

    def detect_crop(self, bgr_crop: np.ndarray) -> Optional[FaceDetection]:
        """Detect the first face in a BGR crop; returns landmarks + MAR."""
        if bgr_crop is None or bgr_crop.size == 0:
            return None

        import cv2

        height, width = bgr_crop.shape[:2]
        rgb = cv2.cvtColor(bgr_crop, cv2.COLOR_BGR2RGB)
        image = self._mp.Image(image_format=self._mp.ImageFormat.SRGB, data=rgb)
        result = self._landmarker.detect(image)

        faces = getattr(result, "face_landmarks", None)
        if not faces:
            return None

        landmarks = np.array(
            [[float(p.x) * width, float(p.y) * height] for p in faces[0]],
            dtype=np.float64,
        )
        mar = mouth_aspect_ratio(landmarks)
        if mar is None:
            return None

        confidence: Optional[float] = None
        try:
            detections = getattr(result, "face_detections", None)
            if detections:
                confidence = float(detections[0].categories[0].score)
        except Exception:
            confidence = None

        return FaceDetection(mar=float(mar), landmarks=landmarks, confidence=confidence)

    def close(self) -> None:
        try:
            self._landmarker.close()
        except Exception:
            pass

    def __enter__(self) -> "FaceEngine":
        return self

    def __exit__(self, *exc_info) -> None:
        self.close()


def _parse_pose(results) -> List[PoseDetection]:
    if not results:
        return []
    result = results[0]
    if result.boxes is None or len(result.boxes) == 0:
        return []

    # One stacked GPU->CPU transfer for boxes/conf/ids instead of three
    # separate synchronizing copies.
    import torch

    boxes_t = result.boxes.xyxy.detach()
    conf_t = result.boxes.conf.detach().reshape(-1, 1)
    if result.boxes.id is not None:
        ids_t = result.boxes.id.detach().reshape(-1, 1).to(boxes_t.dtype)
    else:
        ids_t = boxes_t.new_full((len(boxes_t), 1), -1)
    combined = torch.cat([boxes_t, conf_t, ids_t], dim=1).cpu().numpy()
    boxes = combined[:, :4]
    confs = combined[:, 4]
    ids = combined[:, 5].astype(int)

    if result.keypoints is not None and result.keypoints.data is not None:
        keypoints = result.keypoints.data.detach().cpu().numpy()
    else:
        keypoints = np.zeros((len(boxes), 17, 3), dtype=np.float32)

    detections: List[PoseDetection] = []
    for i in range(len(boxes)):
        track_id = int(ids[i]) if int(ids[i]) >= 0 else None
        detections.append(
            PoseDetection(
                track_id=track_id,
                bbox=boxes[i].astype(np.float32),
                conf=float(confs[i]),
                keypoints=keypoints[i].astype(np.float32),
            )
        )
    return detections
