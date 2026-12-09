"""Hand-to-body rule (M2): a wrist held near the torso for a sustained time."""

from __future__ import annotations

from typing import Optional

import numpy as np

from ..geometry import (
    LEFT_HIP,
    LEFT_SHOULDER,
    LEFT_WRIST,
    RIGHT_HIP,
    RIGHT_SHOULDER,
    RIGHT_WRIST,
    distance,
    point,
    shoulder_width,
    torso_center,
)
from ..tracking import TrackSample, TrackState
from . import BehaviorResult

_TARGET_INDICES = (LEFT_SHOULDER, RIGHT_SHOULDER, LEFT_HIP, RIGHT_HIP)


def _min_wrist_distance_norm(
    sample: TrackSample, kpt_conf: float
) -> Optional[float]:
    """Smallest wrist-to-body distance, normalized by shoulder width."""
    scale = shoulder_width(sample.keypoints, kpt_conf)
    if scale is None:
        return None

    targets = []
    center = torso_center(sample.keypoints, kpt_conf)
    if center is not None:
        targets.append(center)
    for idx in _TARGET_INDICES:
        p = point(sample.keypoints, idx, kpt_conf)
        if p is not None:
            targets.append(p)
    if not targets:
        return None

    best: Optional[float] = None
    # A hand on the torso often partly occludes its own wrist; accept
    # lower-confidence wrists for this rule (body targets stay strict).
    wrist_conf = min(float(kpt_conf), 0.3)
    for wrist_idx in (LEFT_WRIST, RIGHT_WRIST):
        wrist = point(sample.keypoints, wrist_idx, wrist_conf)
        if wrist is None:
            continue
        for target in targets:
            d = distance(wrist, np.asarray(target, dtype=np.float64)) / scale
            if best is None or d < best:
                best = d
    return best


def hand_to_body(
    state: TrackState,
    kpt_conf: float = 0.5,
    threshold: float = 0.35,
    hold_s: float = 1.0,
    sustain_fraction: float = 0.7,
) -> BehaviorResult:
    """Active when a wrist stays within ``threshold`` x shoulder width of the
    torso in at least ``sustain_fraction`` of samples over the last ``hold_s``
    — and is still there in the latest sample. Score is the latest normalized
    wrist distance (smaller = closer to the body)."""
    latest = state.latest
    if latest is None:
        return BehaviorResult(False, float("inf"), "no samples")

    latest_dist = _min_wrist_distance_norm(latest, kpt_conf)
    if latest_dist is None:
        return BehaviorResult(False, float("inf"), "wrist/body not visible")

    window = state.window(hold_s)
    if len(window) < 2:
        return BehaviorResult(False, float(latest_dist), "insufficient history")

    near = 0
    scored = 0
    for sample in window:
        d = _min_wrist_distance_norm(sample, kpt_conf)
        if d is None:
            continue
        scored += 1
        if d < threshold:
            near += 1
    if scored == 0:
        return BehaviorResult(False, float(latest_dist), "insufficient history")

    fraction = near / scored
    active = latest_dist < threshold and fraction >= sustain_fraction
    return BehaviorResult(
        active, float(latest_dist), f"near_fraction={fraction:.2f} over {hold_s:.1f}s"
    )
