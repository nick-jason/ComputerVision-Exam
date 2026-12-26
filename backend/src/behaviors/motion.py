"""Head and whole-body motion rules (M2).

Scores are normalized by shoulder width, and time spans use the samples'
real timestamps, so results are independent of frame rate.

Short-movement exclusion: a rule only fires if movement is sustained —
the displacement/speed score must exceed threshold in the current window
**and** in a window ending ``min_duration_s`` earlier. A brief head shake
or step that is over within a fraction of a second therefore never
registers, even though it momentarily displaces keypoints.
"""

from __future__ import annotations

from typing import Optional

from ..geometry import (
    ALL_INDICES,
    HEAD_INDICES,
    bbox_center,
    distance,
    head_yaw_proxy,
    mean_displacement,
    shoulder_width,
)
from ..tracking import TrackSample, TrackState
from . import BehaviorResult


def _pair_ending_at(
    state: TrackState, end: TrackSample, window_s: float
) -> Optional[tuple[TrackSample, TrackSample]]:
    """(oldest, end) pair spanning roughly ``window_s`` ending at ``end``."""
    candidates = [s for s in state.samples if s.timestamp <= end.timestamp]
    if len(candidates) < 2:
        return None
    target = end.timestamp - float(window_s)
    oldest = candidates[0]
    for sample in candidates:
        if sample.timestamp >= target:
            oldest = sample
            break
    span = end.timestamp - oldest.timestamp
    if span < 0.6 * float(window_s) or span <= 0:
        return None
    return oldest, end


def _anchor_pair(
    state: TrackState, latest: TrackSample, window_s: float, min_duration_s: float
) -> Optional[tuple[TrackSample, TrackSample]]:
    """Pair ending ``min_duration_s`` before the latest sample, if history allows."""
    cutoff = latest.timestamp - float(min_duration_s)
    eligible = [s for s in state.samples if s.timestamp <= cutoff]
    if not eligible:
        return None
    return _pair_ending_at(state, eligible[-1], window_s)


def _head_pair_score(
    oldest: TrackSample, latest: TrackSample, kpt_conf: float
) -> Optional[tuple[float, float]]:
    """(normalized head displacement, yaw-proxy delta) for one pair."""
    scale = shoulder_width(latest.keypoints, kpt_conf)
    if scale is None:
        return None
    disp = mean_displacement(oldest.keypoints, latest.keypoints, HEAD_INDICES, kpt_conf)
    if disp is None:
        return None
    yaw_a = head_yaw_proxy(oldest.keypoints, kpt_conf)
    yaw_b = head_yaw_proxy(latest.keypoints, kpt_conf)
    yaw_delta = abs(yaw_b - yaw_a) if yaw_a is not None and yaw_b is not None else 0.0
    return disp / scale, yaw_delta


def head_motion(
    state: TrackState,
    kpt_conf: float = 0.5,
    threshold: float = 0.10,
    window_s: float = 0.5,
    yaw_threshold: float = 0.25,
    min_duration_s: float = 0.8,
) -> BehaviorResult:
    """Head moved if head keypoints displaced > threshold x shoulder width
    over ``window_s`` (or yaw proxy changed > ``yaw_threshold``) in both the
    current window and a window ending ``min_duration_s`` ago — i.e. the
    movement was sustained, not a brief flick."""
    pair = state.pair_within(window_s)
    if pair is None:
        return BehaviorResult(False, 0.0, "insufficient history")
    oldest, latest = pair
    current = _head_pair_score(oldest, latest, kpt_conf)
    if current is None:
        return BehaviorResult(False, 0.0, "head/scale not visible")
    disp_score, yaw_delta = current

    anchor_pair = _anchor_pair(state, latest, window_s, min_duration_s)
    if anchor_pair is None:
        return BehaviorResult(False, float(disp_score), "movement not yet sustained")
    anchor = _head_pair_score(anchor_pair[0], anchor_pair[1], kpt_conf)
    if anchor is None:
        return BehaviorResult(False, float(disp_score), "earlier window not visible")
    anchor_disp, anchor_yaw = anchor

    active = (disp_score > threshold and anchor_disp > threshold) or (
        yaw_delta > yaw_threshold and anchor_yaw > yaw_threshold
    )
    return BehaviorResult(
        active,
        float(disp_score),
        f"yaw_delta={yaw_delta:.2f} anchor_disp={anchor_disp:.2f}",
    )


def _body_pair_score(
    oldest: TrackSample, latest: TrackSample, kpt_conf: float
) -> Optional[tuple[float, float]]:
    """(keypoint speed x shoulder width/s, bbox-center speed x height/s)."""
    dt = latest.timestamp - oldest.timestamp
    if dt <= 0:
        return None
    scale = shoulder_width(latest.keypoints, kpt_conf)
    if scale is None:
        return None
    disp = mean_displacement(oldest.keypoints, latest.keypoints, ALL_INDICES, kpt_conf)
    if disp is None:
        return None
    speed = (disp / scale) / dt

    bbox_speed = distance(bbox_center(oldest.bbox), bbox_center(latest.bbox)) / dt
    bbox_h = float(latest.bbox[3] - latest.bbox[1]) if len(latest.bbox) >= 4 else 0.0
    bbox_score = (bbox_speed / bbox_h) if bbox_h > 1e-6 else 0.0
    return speed, bbox_score


def body_motion(
    state: TrackState,
    kpt_conf: float = 0.5,
    threshold: float = 0.15,
    window_s: float = 0.5,
    min_duration_s: float = 0.8,
) -> BehaviorResult:
    """Body moved if mean keypoint speed > threshold x shoulder width/s in
    both the current window and a window ending ``min_duration_s`` ago.
    A brief step/shift that stops within ``min_duration_s`` is excluded."""
    pair = state.pair_within(window_s)
    if pair is None:
        return BehaviorResult(False, 0.0, "insufficient history")
    oldest, latest = pair
    current = _body_pair_score(oldest, latest, kpt_conf)
    if current is None:
        return BehaviorResult(False, 0.0, "body/scale not visible")
    speed, bbox_score = current

    anchor_pair = _anchor_pair(state, latest, window_s, min_duration_s)
    if anchor_pair is None:
        return BehaviorResult(False, float(speed), "movement not yet sustained")
    anchor = _body_pair_score(anchor_pair[0], anchor_pair[1], kpt_conf)
    if anchor is None:
        return BehaviorResult(False, float(speed), "earlier window not visible")
    anchor_speed, _anchor_bbox = anchor

    active = speed > threshold and anchor_speed > threshold
    return BehaviorResult(
        active,
        float(speed),
        f"bbox_speed={bbox_score:.2f}/s anchor_speed={anchor_speed:.2f}/s",
    )
