"""Pure keypoint geometry helpers (COCO-17).

All distances are returned in pixels; behavior rules normalize them by
shoulder width so thresholds work at any distance from the camera.
Keypoints below the confidence threshold are treated as missing.
"""

from __future__ import annotations

from typing import Iterable, List, Optional, Sequence

import numpy as np

NOSE = 0
LEFT_EYE = 1
RIGHT_EYE = 2
LEFT_EAR = 3
RIGHT_EAR = 4
LEFT_SHOULDER = 5
RIGHT_SHOULDER = 6
LEFT_ELBOW = 7
RIGHT_ELBOW = 8
LEFT_WRIST = 9
RIGHT_WRIST = 10
LEFT_HIP = 11
RIGHT_HIP = 12
LEFT_KNEE = 13
RIGHT_KNEE = 14
LEFT_ANKLE = 15
RIGHT_ANKLE = 16

HEAD_INDICES = (NOSE, LEFT_EYE, RIGHT_EYE, LEFT_EAR, RIGHT_EAR)
ALL_INDICES = tuple(range(17))


def point(
    keypoints: np.ndarray, index: int, kpt_conf: float = 0.5
) -> Optional[np.ndarray]:
    """Return the (x, y) of a keypoint, or None if occluded/low-confidence."""
    if keypoints is None or index < 0 or index >= len(keypoints):
        return None
    p = keypoints[index]
    if len(p) < 3 or float(p[2]) < kpt_conf:
        return None
    if not (np.isfinite(p[0]) and np.isfinite(p[1])):
        return None
    return np.array([float(p[0]), float(p[1])], dtype=np.float64)


def points(
    keypoints: np.ndarray,
    indices: Iterable[int],
    kpt_conf: float = 0.5,
) -> List[np.ndarray]:
    found: List[np.ndarray] = []
    for idx in indices:
        p = point(keypoints, idx, kpt_conf)
        if p is not None:
            found.append(p)
    return found


def distance(a: np.ndarray, b: np.ndarray) -> float:
    return float(np.linalg.norm(np.asarray(a, dtype=np.float64) - np.asarray(b, dtype=np.float64)))


def shoulder_width(keypoints: np.ndarray, kpt_conf: float = 0.5) -> Optional[float]:
    """Body scale reference: shoulder distance, falling back to hip distance."""
    left = point(keypoints, LEFT_SHOULDER, kpt_conf)
    right = point(keypoints, RIGHT_SHOULDER, kpt_conf)
    if left is not None and right is not None:
        width = distance(left, right)
        if width > 1e-6:
            return width

    left_hip = point(keypoints, LEFT_HIP, kpt_conf)
    right_hip = point(keypoints, RIGHT_HIP, kpt_conf)
    if left_hip is not None and right_hip is not None:
        width = distance(left_hip, right_hip)
        if width > 1e-6:
            return width
    return None


def mean_point(
    keypoints: np.ndarray, indices: Iterable[int], kpt_conf: float = 0.5
) -> Optional[np.ndarray]:
    found = points(keypoints, indices, kpt_conf)
    if not found:
        return None
    return np.mean(np.stack(found), axis=0)


def head_center(keypoints: np.ndarray, kpt_conf: float = 0.5) -> Optional[np.ndarray]:
    return mean_point(keypoints, HEAD_INDICES, kpt_conf)


def torso_center(keypoints: np.ndarray, kpt_conf: float = 0.5) -> Optional[np.ndarray]:
    return mean_point(
        keypoints, (LEFT_SHOULDER, RIGHT_SHOULDER, LEFT_HIP, RIGHT_HIP), kpt_conf
    )


def head_yaw_proxy(keypoints: np.ndarray, kpt_conf: float = 0.5) -> Optional[float]:
    """Dimensionless head-turn proxy in [-1, 1].

    0 = nose centered between the ears (facing camera). Large |value| means
    the nose is displaced toward one ear (head turned). It is a heuristic
    stand-in for a real yaw angle, scaled so behavior thresholds can be
    expressed as a simple delta of this proxy.
    """
    nose = point(keypoints, NOSE, kpt_conf)
    left_ear = point(keypoints, LEFT_EAR, kpt_conf)
    right_ear = point(keypoints, RIGHT_EAR, kpt_conf)
    if nose is None or left_ear is None or right_ear is None:
        return None
    ear_width = distance(left_ear, right_ear)
    if ear_width < 1e-6:
        return None
    ear_mid_x = 0.5 * (left_ear[0] + right_ear[0])
    ratio = (nose[0] - ear_mid_x) / ear_width
    return float(np.clip(ratio, -1.0, 1.0))


def mean_displacement(
    a: np.ndarray,
    b: np.ndarray,
    indices: Iterable[int],
    kpt_conf: float = 0.5,
) -> Optional[float]:
    """Mean per-keypoint pixel displacement between two keypoint sets."""
    diffs: List[float] = []
    for idx in indices:
        pa = point(a, idx, kpt_conf)
        pb = point(b, idx, kpt_conf)
        if pa is None or pb is None:
            continue
        diffs.append(distance(pa, pb))
    if not diffs:
        return None
    return float(np.mean(diffs))


def bbox_center(bbox: Sequence[float]) -> np.ndarray:
    arr = np.asarray(bbox, dtype=np.float64)
    return np.array([0.5 * (arr[0] + arr[2]), 0.5 * (arr[1] + arr[3])], dtype=np.float64)


def head_size(keypoints: np.ndarray, kpt_conf: float = 0.5) -> Optional[float]:
    """Approximate head width in pixels (ear-to-ear when visible)."""
    left_ear = point(keypoints, LEFT_EAR, kpt_conf)
    right_ear = point(keypoints, RIGHT_EAR, kpt_conf)
    if left_ear is not None and right_ear is not None:
        width = distance(left_ear, right_ear)
        if width > 1e-6:
            return width

    left_eye = point(keypoints, LEFT_EYE, kpt_conf)
    right_eye = point(keypoints, RIGHT_EYE, kpt_conf)
    if left_eye is not None and right_eye is not None:
        width = distance(left_eye, right_eye)
        if width > 1e-6:
            return width * 2.2  # eye separation is only part of head width

    scale = shoulder_width(keypoints, kpt_conf)
    if scale is not None:
        return scale * 0.38
    return None


# MediaPipe Face Landmarker (478-point) mouth indices used for MAR.
MOUTH_UPPER_INNER = 13
MOUTH_LOWER_INNER = 14
MOUTH_LEFT_CORNER = 61
MOUTH_RIGHT_CORNER = 291


def mouth_aspect_ratio(landmarks: np.ndarray) -> Optional[float]:
    """Mouth Aspect Ratio from face landmarks in pixel coordinates.

    MAR = inner lip vertical distance / mouth corner horizontal distance.
    Talking raises MAR repeatedly; a closed/static mouth keeps it low/flat.
    """
    pts = np.asarray(landmarks, dtype=np.float64)
    if pts.ndim != 2 or len(pts) <= max(MOUTH_RIGHT_CORNER, MOUTH_LOWER_INNER):
        return None
    upper = pts[MOUTH_UPPER_INNER]
    lower = pts[MOUTH_LOWER_INNER]
    left = pts[MOUTH_LEFT_CORNER]
    right = pts[MOUTH_RIGHT_CORNER]
    if not np.all(np.isfinite([upper, lower, left, right])):
        return None
    denom = distance(left, right)
    if denom < 1e-6:
        return None
    return float(distance(upper, lower) / denom)


# MediaPipe Face Landmarker (478-point) eye indices used for EAR.
# Each eye: two corners and two vertical (upper, lower) pairs.
_LEFT_EYE = (33, 133, (159, 145), (160, 144))
_RIGHT_EYE = (362, 263, (386, 374), (385, 380))


def _eye_aspect_ratio(pts: np.ndarray, eye) -> Optional[float]:
    corner_a, corner_b, pair_a, pair_b = eye
    width = distance(pts[corner_a], pts[corner_b])
    if width < 1e-6:
        return None
    vertical = distance(pts[pair_a[0]], pts[pair_a[1]]) + distance(pts[pair_b[0]], pts[pair_b[1]])
    return float(vertical / (2.0 * width))


def eye_aspect_ratio(landmarks: np.ndarray) -> Optional[float]:
    """Eye Aspect Ratio from face landmarks in pixel coordinates.

    EAR = mean vertical eye opening / eye-corner width, averaged over both
    eyes. Open eyes sit around 0.25-0.35, closed eyes drop below ~0.15.
    """
    pts = np.asarray(landmarks, dtype=np.float64)
    if pts.ndim != 2 or len(pts) <= max(
        _LEFT_EYE[0], _LEFT_EYE[1], _RIGHT_EYE[0], _RIGHT_EYE[1], 386
    ):
        return None
    values = []
    for eye in (_LEFT_EYE, _RIGHT_EYE):
        indices = [eye[0], eye[1], eye[2][0], eye[2][1], eye[3][0], eye[3][1]]
        if not np.all(np.isfinite(pts[indices])):
            continue
        value = _eye_aspect_ratio(pts, eye)
        if value is not None:
            values.append(value)
    if not values:
        return None
    return float(np.mean(values))


def head_crop_bounds(
    keypoints: np.ndarray,
    frame_shape: Sequence[int],
    kpt_conf: float = 0.5,
    fallback_bbox: Optional[Sequence[float]] = None,
) -> Optional[tuple[int, int, int, int]]:
    """Square crop bounds (x1, y1, x2, y2) around the head, clipped to frame."""
    height, width = int(frame_shape[0]), int(frame_shape[1])
    if height <= 0 or width <= 0:
        return None

    center = head_center(keypoints, kpt_conf)
    if center is not None:
        ear_l = point(keypoints, LEFT_EAR, kpt_conf)
        ear_r = point(keypoints, RIGHT_EAR, kpt_conf)
        ear_width = distance(ear_l, ear_r) if ear_l is not None and ear_r is not None else 0.0
        scale = shoulder_width(keypoints, kpt_conf) or 0.0
        # Tight-ish crop so the face fills a good portion of it; MediaPipe's
        # detector misses faces that are small relative to a loose crop.
        side = max(2.6 * ear_width, 0.7 * scale, 96.0)
        cx, cy = float(center[0]), float(center[1])
    elif fallback_bbox is not None and len(fallback_bbox) >= 4:
        x1, y1, x2, y2 = (float(v) for v in fallback_bbox[:4])
        side = max(0.55 * (y2 - y1), 96.0)
        cx, cy = 0.5 * (x1 + x2), y1 + 0.18 * (y2 - y1)
    else:
        return None

    half = side / 2.0
    bx1 = int(max(0, round(cx - half)))
    by1 = int(max(0, round(cy - half)))
    bx2 = int(min(width, round(cx + half)))
    by2 = int(min(height, round(cy + half)))
    if bx2 - bx1 < 16 or by2 - by1 < 16:
        return None
    return bx1, by1, bx2, by2
