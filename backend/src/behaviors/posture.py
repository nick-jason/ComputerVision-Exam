"""Posture/activity rules: sleeping and walking.

Both rules use real sample timestamps (frame-rate independent) and require
the qualifying state to be *sustained* -- checked in the current window and
in an anchor window ending ``min_duration_s`` earlier -- mirroring the
head/body motion rules in motion.py.

Sleeping is a heuristic proxy: pose alone cannot prove sleep (a person
reading with their head down looks similar). It fires only for a sustained
sleep posture -- torso near-horizontal (lying) or head dropped to shoulder
level (slumped) -- combined with near-total stillness over the window.
"""

from __future__ import annotations

import math
from typing import Optional

from ..geometry import (
    LEFT_ANKLE,
    LEFT_EAR,
    LEFT_HIP,
    LEFT_SHOULDER,
    NOSE,
    RIGHT_ANKLE,
    RIGHT_EAR,
    RIGHT_HIP,
    RIGHT_SHOULDER,
    bbox_center,
    distance,
    head_center,
    mean_point,
    point,
    shoulder_width,
)
from ..tracking import TrackSample, TrackState
from . import BehaviorResult
from .motion import _anchor_pair


# ------------------------------------------------------------------ sleeping

def _sleep_posture(keypoints, kpt_conf: float) -> tuple[Optional[str], bool]:
    """(posture, evaluable): 'lying' | 'head_down' | None for one sample."""
    shoulder_center = mean_point(keypoints, (LEFT_SHOULDER, RIGHT_SHOULDER), kpt_conf)
    hip_center = mean_point(keypoints, (LEFT_HIP, RIGHT_HIP), kpt_conf)
    scale = shoulder_width(keypoints, kpt_conf)

    # Lying: torso axis shoulder->hip far from vertical.
    if shoulder_center is not None and hip_center is not None:
        torso = hip_center - shoulder_center
        length = float(distance(shoulder_center, hip_center))
        if length > 1e-6:
            vertical_ratio = min(1.0, abs(float(torso[1])) / length)
            if math.degrees(math.acos(vertical_ratio)) >= 55.0:
                return "lying", True

    # Head-down: nose well below the ear line (head flexed forward).
    nose = point(keypoints, NOSE, kpt_conf)
    left_ear = point(keypoints, LEFT_EAR, kpt_conf)
    right_ear = point(keypoints, RIGHT_EAR, kpt_conf)
    if nose is not None and left_ear is not None and right_ear is not None:
        ear_width = distance(left_ear, right_ear)
        ear_mid_y = 0.5 * (float(left_ear[1]) + float(right_ear[1]))
        if ear_width > 1e-6 and (float(nose[1]) - ear_mid_y) / ear_width >= 0.60:
            return "head_down", True

    # Head-down (slumped): head dropped to about shoulder level.
    head = head_center(keypoints, kpt_conf)
    if head is not None and shoulder_center is not None and scale:
        gap = (float(shoulder_center[1]) - float(head[1])) / scale
        if gap <= 0.12:
            return "head_down", True

    evaluable = shoulder_center is not None or head is not None
    return None, evaluable


def sleeping(
    state: TrackState,
    kpt_conf: float = 0.5,
    window_s: float = 5.0,
    min_duration_s: float = 4.0,
    still_threshold: float = 0.10,
    posture_fraction: float = 0.8,
    ear_threshold: float = 0.20,
    ear_closed_fraction: float = 0.6,
) -> BehaviorResult:
    """Sleeping if a sleep posture (lying / head-down) holds for most of the
    last ``window_s``, was already present ``min_duration_s`` ago, and the
    person barely moved (bbox center wander < ``still_threshold`` x bbox
    height over the whole window). When eye-aspect-ratio data is available
    in the window, the eyes must also be closed most of the time (or the
    head must be nodding repeatedly) -- a person reading head-down with
    open eyes is not sleeping. Without EAR data the posture+stillness
    heuristic applies unchanged."""
    samples = state.window(window_s)
    if len(samples) < 3:
        return BehaviorResult(False, 0.0, "insufficient history")
    latest = samples[-1]
    span = latest.timestamp - samples[0].timestamp
    if span < 0.6 * float(window_s):
        return BehaviorResult(False, 0.0, "insufficient history")

    postures: list[Optional[str]] = []
    centers = []
    for sample in samples:
        posture, evaluable = _sleep_posture(sample.keypoints, kpt_conf)
        if evaluable:
            postures.append(posture)
        centers.append(bbox_center(sample.bbox))
    if len(postures) < 3:
        return BehaviorResult(False, 0.0, "posture not visible")

    latest_posture, _ = _sleep_posture(latest.keypoints, kpt_conf)
    if latest_posture is None:
        return BehaviorResult(False, 0.0, "not a sleep posture")

    held = sum(1 for p in postures if p is not None)
    fraction = held / len(postures)
    if fraction < float(posture_fraction):
        return BehaviorResult(
            False, float(fraction), f"posture={latest_posture} frac={fraction:.2f} (not sustained)"
        )

    # Anchor: the same posture must already hold min_duration_s ago.
    anchor_candidates = [s for s in samples if s.timestamp <= latest.timestamp - float(min_duration_s)]
    if not anchor_candidates:
        return BehaviorResult(False, float(fraction), "posture not yet sustained")
    anchor_posture, _ = _sleep_posture(anchor_candidates[-1].keypoints, kpt_conf)
    if anchor_posture is None:
        return BehaviorResult(
            False, float(fraction), f"posture={latest_posture} frac={fraction:.2f} (not sustained)"
        )

    bbox_h = float(latest.bbox[3] - latest.bbox[1]) if len(latest.bbox) >= 4 else 0.0
    if bbox_h <= 1e-6:
        return BehaviorResult(False, float(fraction), "bbox not visible")
    first_center = centers[0]
    still = max(distance(c, first_center) for c in centers) / bbox_h

    # Eye gate (only when EAR samples exist in this window): eyes closed
    # most of the time, or repeated nodding into the sleep posture.
    ear_detail = ""
    ears = [s.ear for s in state.face_window(window_s) if s.ear is not None]
    if ears:
        closed = sum(1 for e in ears if e < float(ear_threshold)) / len(ears)
        nods = sum(
            1
            for prev, cur in zip(postures, postures[1:])
            if prev is None and cur is not None
        )
        ear_detail = f" ear_closed={closed:.2f} nods={nods}"
        if closed < float(ear_closed_fraction) and nods < 2:
            return BehaviorResult(
                False,
                float(fraction),
                f"posture={latest_posture} frac={fraction:.2f} still={still:.3f}{ear_detail} (eyes open)",
            )

    active = still < float(still_threshold)
    return BehaviorResult(
        active,
        float(fraction),
        f"posture={latest_posture} frac={fraction:.2f} still={still:.3f}{ear_detail}",
    )


# ------------------------------------------------------------------- walking

def _ankle_series(state: TrackState, start_ts: float, end_ts: float, kpt_conf: float):
    """(dx, dy) ankle-separation series normalized by shoulder width."""
    dx_rel: list[float] = []
    dy_rel: list[float] = []
    for sample in state.samples:
        if not (start_ts <= sample.timestamp <= end_ts):
            continue
        scale = shoulder_width(sample.keypoints, kpt_conf)
        left = point(sample.keypoints, LEFT_ANKLE, kpt_conf)
        right = point(sample.keypoints, RIGHT_ANKLE, kpt_conf)
        if scale is None or left is None or right is None:
            continue
        dx_rel.append((float(left[0]) - float(right[0])) / scale)
        dy_rel.append((float(left[1]) - float(right[1])) / scale)
    return dx_rel, dy_rel


def _direction_changes(series: list[float], epsilon: float = 0.05) -> int:
    changes = 0
    prev_sign = 0
    for prev, cur in zip(series, series[1:]):
        delta = cur - prev
        if abs(delta) <= epsilon:
            continue
        sign = 1 if delta > 0 else -1
        if prev_sign and sign != prev_sign:
            changes += 1
        prev_sign = sign
    return changes


def _walk_pair_metrics(state: TrackState, pair, kpt_conf: float):
    """(bbox speed x bbox-height/s, gait range, gait direction changes)."""
    oldest, latest = pair
    dt = latest.timestamp - oldest.timestamp
    if dt <= 0:
        return None
    bbox_h = float(latest.bbox[3] - latest.bbox[1]) if len(latest.bbox) >= 4 else 0.0
    if bbox_h <= 1e-6:
        return None
    speed = distance(bbox_center(oldest.bbox), bbox_center(latest.bbox)) / bbox_h / dt

    dx_rel, dy_rel = _ankle_series(state, oldest.timestamp, latest.timestamp, kpt_conf)
    gait = 0.0
    changes = 0
    if len(dx_rel) >= 2:
        gait = max(gait, max(dx_rel) - min(dx_rel))
        changes = max(changes, _direction_changes(dx_rel))
    if len(dy_rel) >= 2:
        gait = max(gait, max(dy_rel) - min(dy_rel))
        changes = max(changes, _direction_changes(dy_rel))
    return speed, gait, changes


def walking(
    state: TrackState,
    kpt_conf: float = 0.5,
    window_s: float = 1.2,
    min_duration_s: float = 1.2,
    speed_threshold: float = 0.12,
    gait_threshold: float = 0.6,
) -> BehaviorResult:
    """Walking if sustained over the window and an anchor window ending
    ``min_duration_s`` ago: either the bbox translates across the scene
    (speed > ``speed_threshold`` bbox-heights/s) with leg gait, or the legs
    oscillate in place (ankle-separation range > ``gait_threshold`` x
    shoulder width with direction changes -- walking in place / treadmill)."""
    pair = state.pair_within(window_s)
    if pair is None:
        return BehaviorResult(False, 0.0, "insufficient history")
    current = _walk_pair_metrics(state, pair, kpt_conf)
    if current is None:
        return BehaviorResult(False, 0.0, "body not visible")
    speed, gait, changes = current

    anchor_pair = _anchor_pair(state, pair[1], window_s, min_duration_s)
    if anchor_pair is None:
        return BehaviorResult(False, float(speed), "gait not yet sustained")
    anchor = _walk_pair_metrics(state, anchor_pair, kpt_conf)
    if anchor is None:
        return BehaviorResult(False, float(speed), "earlier window not visible")
    anchor_speed, anchor_gait, anchor_changes = anchor

    translating = (
        speed > float(speed_threshold)
        and anchor_speed > float(speed_threshold)
        and gait >= 0.5 * float(gait_threshold)
        and anchor_gait >= 0.5 * float(gait_threshold)
    )
    gait_in_place = (
        gait > float(gait_threshold)
        and anchor_gait > float(gait_threshold)
        and changes >= 1
        and anchor_changes >= 1
    )
    return BehaviorResult(
        bool(translating or gait_in_place),
        float(speed),
        f"speed={speed:.2f}/s gait={gait:.2f} anchor_speed={anchor_speed:.2f}/s anchor_gait={anchor_gait:.2f}",
    )
