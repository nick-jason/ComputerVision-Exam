"""Threaded camera / video-file capture with a single-slot latest-frame buffer.

The reader thread pulls frames continuously so the inference loop always sees
the freshest one. Without this, OpenCV's internal buffer grows and the preview
lags further behind reality the longer the app runs.
"""

from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Optional, Union

import cv2
import numpy as np

# Windows-first backends, with CAP_ANY as the portable fallback.
_BACKEND_NAMES = ("CAP_DSHOW", "CAP_MSMF", "CAP_ANY")


def _is_camera_source(source: Union[int, str]) -> bool:
    if isinstance(source, int):
        return True
    return str(source).strip().isdigit()


class FrameSource:
    """Latest-frame reader for a webcam index or a video file path."""

    def __init__(
        self,
        source: Union[int, str] = 0,
        width: int = 1280,
        height: int = 720,
        fps: int = 30,
    ) -> None:
        self.source = source
        self.width = int(width)
        self.height = int(height)
        self.fps = int(fps)
        self.is_file = not _is_camera_source(source)
        self.backend_name = "file" if self.is_file else "?"
        self._cap: Optional[cv2.VideoCapture] = None
        self._cond = threading.Condition()
        self._frame: Optional[np.ndarray] = None
        self._seq = 0
        self._eof = False
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None

    # ---------------------------------------------------------------- lifecycle

    def start(self, first_frame_timeout: float = 8.0) -> "FrameSource":
        self._cap = self._open_capture()
        self._thread = threading.Thread(target=self._reader, name="frame-reader", daemon=True)
        self._thread.start()

        deadline = time.monotonic() + first_frame_timeout
        with self._cond:
            while self._frame is None and not self._eof:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                self._cond.wait(remaining)
            if self._frame is None:
                self.stop()
                raise RuntimeError(
                    f"No frames received from {self.source!r} (backend {self.backend_name})."
                )
        return self

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=2.0)
        if self._cap is not None:
            self._cap.release()
            self._cap = None
        with self._cond:
            self._cond.notify_all()

    def __enter__(self) -> "FrameSource":
        return self.start()

    def __exit__(self, *exc_info) -> None:
        self.stop()

    # -------------------------------------------------------------------- reads

    def read(self, last_seq: int = -1, timeout: float = 1.0) -> tuple[Optional[np.ndarray], int]:
        """Return (frame, seq) for the newest frame newer than ``last_seq``.

        Returns ``(None, seq)`` once a video file has ended. Webcam reads keep
        returning the latest frame even if no new one arrived within ``timeout``.
        """
        with self._cond:
            if self._seq == last_seq and not self._eof:
                self._cond.wait(timeout)
            if self._frame is None or (self._eof and self._seq == last_seq):
                return None, self._seq
            return self._frame.copy(), self._seq

    @property
    def eof(self) -> bool:
        return self._eof

    # ------------------------------------------------------------------ internals

    def _open_capture(self) -> cv2.VideoCapture:
        if self.is_file:
            path = str(self.source)
            if not Path(path).exists():
                raise FileNotFoundError(f"Video file not found: {path}")
            cap = cv2.VideoCapture(path)
            if not cap.isOpened():
                raise RuntimeError(f"Could not open video file: {path}")
            src_fps = int(cap.get(cv2.CAP_PROP_FPS) or 0)
            if src_fps > 0:
                self.fps = src_fps
            return cap

        index = int(self.source)
        tried: list[str] = []
        for name in _BACKEND_NAMES:
            backend = getattr(cv2, name, None)
            cap = cv2.VideoCapture(index, backend) if backend is not None else cv2.VideoCapture(index)
            if not cap.isOpened():
                cap.release()
                tried.append(name)
                continue
            # MJPG unlocks higher FPS on many USB webcams at 720p.
            cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, self.width)
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, self.height)
            cap.set(cv2.CAP_PROP_FPS, self.fps)
            cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
            self.width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or self.width)
            self.height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or self.height)
            self.backend_name = name
            return cap

        raise RuntimeError(
            f"Could not open camera index {index} (tried {', '.join(tried)}). "
            "Close other apps that use the camera, check Windows camera permission, "
            "or pass a different --source index."
        )

    def _reader(self) -> None:
        misses = 0
        assert self._cap is not None
        while not self._stop.is_set():
            ok, frame = self._cap.read()
            if not ok or frame is None:
                misses += 1
                # A few misses can happen when the camera is renegotiating format.
                if self.is_file or misses > 30:
                    break
                time.sleep(0.005)
                continue

            misses = 0
            with self._cond:
                self._frame = frame
                self._seq += 1
                self._cond.notify_all()

        with self._cond:
            self._eof = True
            self._cond.notify_all()
