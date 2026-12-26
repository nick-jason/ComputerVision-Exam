"""Overlay rendering: skeleton, bounding boxes, track IDs and HUD."""

from __future__ import annotations

import time
from collections import deque
from typing import Iterable, List, Sequence

import cv2
import numpy as np

from .models import DetectionBox, PoseDetection, SKELETON_EDGES

# BGR colors
COLOR_LEFT = (255, 144, 30)    # blue-ish
COLOR_RIGHT = (30, 144, 255)   # red-ish
COLOR_CENTER = (80, 220, 80)   # green
COLOR_BOX = (0, 200, 0)
COLOR_PHONE = (0, 220, 255)  # yellow (BGR), for detected phones
COLOR_TEXT = (255, 255, 255)
COLOR_BG = (0, 0, 0)
COLOR_DIM = (180, 180, 180)

_LEFT_IDX = {1, 3, 5, 7, 9, 11, 13, 15}
_RIGHT_IDX = {2, 4, 6, 8, 10, 12, 14, 16}

_FONT = cv2.FONT_HERSHEY_SIMPLEX


def _edge_color(a: int, b: int) -> tuple[int, int, int]:
    if a in _RIGHT_IDX or b in _RIGHT_IDX:
        return COLOR_RIGHT
    if a in _LEFT_IDX or b in _LEFT_IDX:
        return COLOR_LEFT
    return COLOR_CENTER


def _keypoint_color(index: int) -> tuple[int, int, int]:
    if index in _RIGHT_IDX:
        return COLOR_RIGHT
    if index in _LEFT_IDX:
        return COLOR_LEFT
    return COLOR_CENTER


def _draw_label(
    frame: np.ndarray,
    text: str,
    org: tuple[int, int],
    color: tuple[int, int, int],
    font_scale: float = 0.45,
) -> None:
    (tw, th), base = cv2.getTextSize(text, _FONT, font_scale, 1)
    x, y = org
    y = max(th + base + 2, y)
    cv2.rectangle(frame, (x, y - th - base - 4), (x + tw + 8, y), color, -1)
    cv2.putText(frame, text, (x + 4, y - base - 2), _FONT, font_scale, (0, 0, 0), 1, cv2.LINE_AA)


def draw_pose(
    frame: np.ndarray,
    detections: Sequence[PoseDetection],
    kpt_conf: float = 0.5,
    show_ids: bool = True,
    show_keypoints: bool = True,
    annotations: dict[int, str] | None = None,
) -> np.ndarray:
    """Draw boxes, track IDs, skeleton edges and keypoints in place.

    ``annotations`` optionally maps track ID to a short behavior tag shown in
    the box label, e.g. ``{3: "HEAD HAND"}`` renders as ``#3 0.91 HEAD HAND``.
    """
    if not detections:
        return frame

    h, w = frame.shape[:2]
    thickness = max(1, int(round(min(h, w) / 480)))
    radius = max(2, thickness + 1)

    for det in detections:
        x1, y1, x2, y2 = (int(round(v)) for v in det.bbox)
        cv2.rectangle(frame, (x1, y1), (x2, y2), COLOR_BOX, thickness)

        if show_ids:
            ident = f"#{det.track_id}" if det.track_id is not None else "det"
            label = f"{ident} {det.conf:.2f}"
            if annotations and det.track_id is not None:
                tag = annotations.get(int(det.track_id))
                if tag:
                    label = f"{label} {tag}"
            _draw_label(frame, label, (x1, y1 - 6), COLOR_BOX)

        pts = det.keypoints
        for a, b in SKELETON_EDGES:
            if pts[a, 2] < kpt_conf or pts[b, 2] < kpt_conf:
                continue
            p1 = (int(round(pts[a, 0])), int(round(pts[a, 1])))
            p2 = (int(round(pts[b, 0])), int(round(pts[b, 1])))
            cv2.line(frame, p1, p2, _edge_color(a, b), thickness, cv2.LINE_AA)

        if show_keypoints:
            for idx in range(pts.shape[0]):
                if pts[idx, 2] < kpt_conf:
                    continue
                center = (int(round(pts[idx, 0])), int(round(pts[idx, 1])))
                cv2.circle(frame, center, radius, _keypoint_color(idx), -1, cv2.LINE_AA)

    return frame


def draw_phone_boxes(
    frame: np.ndarray,
    phone_boxes: Sequence[DetectionBox],
) -> np.ndarray:
    """Draw yellow boxes + labels for the most recent detector output.

    Shown regardless of the PHONE behavior rule, so detector recall can be
    inspected directly: a phone with no yellow box was not detected.
    """
    if not phone_boxes:
        return frame

    h, w = frame.shape[:2]
    thickness = max(1, int(round(min(h, w) / 480)))
    for box in phone_boxes:
        x1, y1, x2, y2 = (int(round(v)) for v in box.bbox)
        cv2.rectangle(frame, (x1, y1), (x2, y2), COLOR_PHONE, thickness)
        label = box.label or "phone"
        _draw_label(frame, f"{label} {box.conf:.2f}", (x1, y1 - 6), COLOR_PHONE)
    return frame


def draw_hud(
    frame: np.ndarray,
    lines: Iterable[str],
    origin: tuple[int, int] = (10, 12),
    alpha: float = 0.45,
    font_scale: float = 0.5,
) -> np.ndarray:
    """Draw a translucent stats panel in the top-left corner."""
    lines = [str(line) for line in lines]
    if not lines:
        return frame

    sizes = [cv2.getTextSize(text, _FONT, font_scale, 1)[0] for text in lines]
    line_h = max(s[1] for s in sizes) + 10
    box_w = max(s[0] for s in sizes) + 24
    box_h = line_h * len(lines) + 12

    x, y = origin
    # Blend only the panel region instead of copying the whole frame.
    x2 = min(frame.shape[1], x + box_w)
    y2 = min(frame.shape[0], y + box_h)
    if x2 > x and y2 > y:
        roi = frame[y:y2, x:x2].copy()
        cv2.rectangle(roi, (0, 0), (x2 - x, y2 - y), COLOR_BG, -1)
        cv2.addWeighted(roi, alpha, frame[y:y2, x:x2], 1.0 - alpha, 0.0, frame[y:y2, x:x2])

    ty = y + line_h
    for text in lines:
        cv2.putText(frame, text, (x + 12, ty), _FONT, font_scale, COLOR_TEXT, 1, cv2.LINE_AA)
        ty += line_h
    return frame


class FpsMeter:
    """Sliding-window FPS estimate that stays readable when frames hitch."""

    def __init__(self, window_s: float = 2.0) -> None:
        self.window_s = float(window_s)
        self._timestamps: deque[float] = deque()

    def tick(self, now: float | None = None) -> None:
        now = time.perf_counter() if now is None else now
        self._timestamps.append(now)
        while self._timestamps and now - self._timestamps[0] > self.window_s:
            self._timestamps.popleft()

    @property
    def value(self) -> float:
        if len(self._timestamps) < 2:
            return 0.0
        span = self._timestamps[-1] - self._timestamps[0]
        return (len(self._timestamps) - 1) / span if span > 0 else 0.0
