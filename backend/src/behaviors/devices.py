"""Earbuds/smartwatch association (camera-based device detection).

Per-frame association mirrors ``phone_near_person``: a detected device box
must overlap the person box and sit within ``near_threshold`` x head size
of the relevant keypoint (ears for earbuds, wrists for a smartwatch).
Temporal presence is read back from the per-track device samples recorded
by the app, with the same flicker grace the phone rule uses.
"""

from __future__ import annotations

import math
from typing import Sequence

import numpy as np

from ..geometry import LEFT_EAR, LEFT_WRIST, RIGHT_EAR, RIGHT_WRIST, head_size, point
from ..tracking import TrackState
from .phone_use import _point_box_distance


def _device_near_person(keypoints, bbox, boxes, indices, kpt_conf, near_threshold):
    if not boxes or bbox is None or len(bbox) < 4:
        return False, math.inf
    size = head_size(keypoints, kpt_conf)
    if size is None or size <= 1e-6:
        return False, math.inf
    targets = [point(keypoints, idx, kpt_conf) for idx in indices]
    targets = [t for t in targets if t is not None]
    if not targets:
        return False, math.inf
    x1, y1, x2, y2 = (float(v) for v in bbox[:4])
    best = math.inf
    for box in boxes:
        pb = np.asarray(getattr(box, "bbox", box), dtype=np.float64)
        if len(pb) < 4:
            continue
        overlaps = not (
            float(pb[2]) < x1 or float(pb[0]) > x2 or float(pb[3]) < y1 or float(pb[1]) > y2
        )
        norm = min(_point_box_distance(float(t[0]), float(t[1]), pb) for t in targets) / size
        best = min(best, float(norm))
        if overlaps and norm < near_threshold:
            return True, float(norm)
    return False, float(best)


def earbuds_near_person(keypoints, bbox, boxes, kpt_conf=0.5, near_threshold=0.6):
    return _device_near_person(
        keypoints, bbox, boxes, (LEFT_EAR, RIGHT_EAR), kpt_conf, near_threshold
    )


def smartwatch_near_person(keypoints, bbox, boxes, kpt_conf=0.5, near_threshold=0.6):
    return _device_near_person(
        keypoints,
        bbox,
        boxes,
        (LEFT_WRIST, RIGHT_WRIST),
        min(float(kpt_conf), 0.3),
        near_threshold,
    )


def device_presence(state: TrackState, hold_s: float = 1.0, grace_s: float = 0.6):
    """(earbuds_active, smartwatch_active) from recent device samples.

    Active when a near sample occurred in the last ``hold_s`` seconds and
    the most recent near sample is no older than ``grace_s`` relative to
    the newest device sample (detectors flicker on tiny objects).
    """
    if not state.device_samples:
        return False, False
    window = state.device_window(hold_s)
    latest_at = state.device_samples[-1].timestamp

    def _active(attr: str) -> bool:
        near = [s for s in window if getattr(s, attr)]
        return bool(near) and (latest_at - near[-1].timestamp) <= float(grace_s)

    return _active("earbuds"), _active("smartwatch")
