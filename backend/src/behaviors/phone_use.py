"""Phone-use rule (M3): a detected phone near the head/hand, sustained.

Per-frame association lives in ``phone_near_person``; the temporal rule in
``phone_use`` reads the per-track phone samples recorded by the app.
"""

from __future__ import annotations

import math
from typing import Sequence

import numpy as np

from ..geometry import (
    LEFT_ELBOW,
    LEFT_WRIST,
    RIGHT_ELBOW,
    RIGHT_WRIST,
    head_center,
    head_size,
    point,
    torso_center,
)
from ..tracking import TrackState
from . import BehaviorResult


def _point_box_distance(px: float, py: float, box: np.ndarray) -> float:
    """Distance from a point to an axis-aligned box (0 when inside)."""
    dx = max(float(box[0]) - px, 0.0, px - float(box[2]))
    dy = max(float(box[1]) - py, 0.0, py - float(box[3]))
    return float(np.hypot(dx, dy))


def phone_near_person(
    keypoints: np.ndarray,
    bbox: np.ndarray,
    phone_boxes: Sequence,
    kpt_conf: float = 0.5,
    near_threshold: float = 0.6,
) -> tuple[bool, float]:
    """Return (near, best_distance/head_size) for the closest phone box.

    ``phone_boxes`` is a sequence of objects with a ``bbox`` attribute
    (``DetectionBox``). Near means: the phone box **overlaps** the person
    bbox and its distance to a wrist/elbow or the head/torso center is
    within ``near_threshold`` x head size. Distances are point-to-box (0
    when the target is inside the phone box), not center-to-point: a hand
    holding a phone touches its edge, so the wrist is naturally about half
    a phone-length from the box center. Torso/elbow targets cover the
    natural looking-down-at-phone pose, where the holding wrist is often
    occluded by the phone itself. Wrist/elbow keypoints are accepted at a
    lower confidence (0.3) than body keypoints for the same reason.
    """
    if not phone_boxes or bbox is None or len(bbox) < 4:
        return False, math.inf

    size = head_size(keypoints, kpt_conf)
    if size is None or size <= 1e-6:
        return False, math.inf

    targets = []
    center = head_center(keypoints, kpt_conf)
    if center is not None:
        targets.append(center)
    torso = torso_center(keypoints, kpt_conf)
    if torso is not None:
        targets.append(torso)
    limb_conf = min(float(kpt_conf), 0.3)
    for limb_idx in (LEFT_WRIST, RIGHT_WRIST, LEFT_ELBOW, RIGHT_ELBOW):
        limb = point(keypoints, limb_idx, limb_conf)
        if limb is not None:
            targets.append(limb)
    if not targets:
        return False, math.inf

    x1, y1, x2, y2 = (float(v) for v in bbox[:4])
    best_any = math.inf
    best_overlap = math.inf
    near = False
    for phone in phone_boxes:
        pb = np.asarray(getattr(phone, "bbox", phone), dtype=np.float64)
        if len(pb) < 4:
            continue
        overlaps = not (
            float(pb[2]) < x1 or float(pb[0]) > x2 or float(pb[3]) < y1 or float(pb[1]) > y2
        )
        dmin = min(
            _point_box_distance(float(t[0]), float(t[1]), pb) for t in targets
        )
        norm = dmin / size
        best_any = min(best_any, float(norm))
        if overlaps:
            best_overlap = min(best_overlap, float(norm))
            if norm < near_threshold:
                near = True
    best = best_overlap if math.isfinite(best_overlap) else best_any
    return near, float(best)


def phone_use(
    state: TrackState,
    hold_s: float = 1.5,
    min_near: int = 3,
    grace_s: float = 0.6,
) -> BehaviorResult:
    """Active when at least ``min_near`` near-samples occurred in the last
    ``hold_s`` seconds and the most recent near sample is no older than
    ``grace_s`` (the detector flickers on small phones; requiring the very
    latest sample to be near makes the tag blink off constantly).
    Score is the near-fraction, kept for diagnostics."""
    if not state.phone_samples:
        return BehaviorResult(False, 0.0, "no phone samples")

    window = state.phone_window(hold_s)
    near_samples = [s for s in window if s.near]
    near_count = len(near_samples)
    fraction = (near_count / len(window)) if window else 0.0
    if not near_samples:
        return BehaviorResult(False, float(fraction), "phone never near")

    last_near_at = near_samples[-1].timestamp
    latest_at = state.phone_samples[-1].timestamp
    fresh = (latest_at - last_near_at) <= float(grace_s)
    active = bool(fresh and near_count >= int(min_near))
    return BehaviorResult(
        active,
        float(fraction),
        f"near_count={near_count} last_near_age={latest_at - last_near_at:.2f}s",
    )
