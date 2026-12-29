"""More movement variety (head turn, lean, hidden hands, standing, raised hand).

Every rule is a pose-only heuristic normalized by shoulder width and must
hold for most of a ``hold_s`` window, so a single noisy frame never fires.
"""

from __future__ import annotations

from typing import Callable, Optional

import numpy as np

from ..geometry import (
    LEFT_EAR,
    LEFT_HIP,
    LEFT_SHOULDER,
    LEFT_WRIST,
    NOSE,
    RIGHT_EAR,
    RIGHT_HIP,
    RIGHT_SHOULDER,
    RIGHT_WRIST,
    head_yaw_proxy,
    point,
    shoulder_width,
)
from ..tracking import TrackSample, TrackState
from . import BehaviorResult


def _sustained(
    state: TrackState,
    hold_s: float,
    predicate: Callable[[TrackSample], Optional[bool]],
    fraction: float = 0.8,
) -> tuple[bool, float, list]:
    """Run ``predicate`` (value, or None when not measurable) over the last
    ``hold_s``. Active when the window is long enough and >= ``fraction`` of
    the measurable samples returned True. Returns (active, share, values)."""
    samples = state.window(hold_s)
    if len(samples) < 2 or samples[-1].timestamp - samples[0].timestamp < 0.6 * hold_s:
        return False, 0.0, []
    values = [v for v in (predicate(s) for s in samples) if v is not None]
    if len(values) < max(2, len(samples) // 2):
        return False, 0.0, values
    share = sum(1 for v in values if v) / len(values)
    return share >= fraction, share, values


def _over(value: Optional[float], threshold: float) -> Optional[bool]:
    return None if value is None else abs(value) > threshold


def yaw(keypoints: np.ndarray, kpt_conf: float) -> Optional[float]:
    """Head yaw proxy in [-1, 1], also in full profile (one ear hidden):
    then the nose sits off to one side of the only visible ear."""
    value = head_yaw_proxy(keypoints, kpt_conf)
    if value is not None:
        return value
    nose = point(keypoints, NOSE, kpt_conf)
    left = point(keypoints, LEFT_EAR, kpt_conf)
    right = point(keypoints, RIGHT_EAR, kpt_conf)
    ear = left if right is None else right if left is None else None
    if nose is None or ear is None:
        return None
    return 1.0 if nose[0] > ear[0] else -1.0


def _turns(state: TrackState, kpt_conf: float, threshold: float) -> int:
    """Separate held turns in the track history (looking around counts)."""
    signs: list[int] = []
    for sample in state.samples:
        value = yaw(sample.keypoints, kpt_conf)
        if value is None or abs(value) <= threshold:
            continue
        sign = 1 if value > 0 else -1
        if signs and sign != signs[-1]:
            signs.append(sign)
        elif not signs:
            signs.append(sign)
    return max(0, len(signs) - 1) if signs else 0


def head_turn(
    state: TrackState,
    kpt_conf: float = 0.5,
    threshold: float = 0.35,
    hold_s: float = 1.0,
) -> BehaviorResult:
    """Head held turned to one side (looking at a neighbour) for ``hold_s``."""
    def turned(sample: TrackSample) -> Optional[bool]:
        return _over(yaw(sample.keypoints, kpt_conf), threshold)

    active, share, _ = _sustained(state, hold_s, turned)
    turns = _turns(state, kpt_conf, threshold)
    return BehaviorResult(active, float(share), f"share={share:.2f} turns={turns}")


def lean(
    state: TrackState,
    kpt_conf: float = 0.5,
    threshold: float = 0.35,
    hold_s: float = 1.5,
) -> BehaviorResult:
    """Sideways lean: shoulder midpoint displaced from hip midpoint by more
    than ``threshold`` x shoulder width, sustained for ``hold_s``."""
    def leaning(sample: TrackSample) -> Optional[bool]:
        keypoints = sample.keypoints
        left_s = point(keypoints, LEFT_SHOULDER, kpt_conf)
        right_s = point(keypoints, RIGHT_SHOULDER, kpt_conf)
        left_h = point(keypoints, LEFT_HIP, kpt_conf)
        right_h = point(keypoints, RIGHT_HIP, kpt_conf)
        scale = shoulder_width(keypoints, kpt_conf)
        if left_s is None or right_s is None or left_h is None or right_h is None or not scale:
            return None
        shoulder_mid = (left_s + right_s) / 2.0
        hip_mid = (left_h + right_h) / 2.0
        return abs(float(shoulder_mid[0] - hip_mid[0])) / scale > threshold

    active, share, _ = _sustained(state, hold_s, leaning)
    return BehaviorResult(active, float(share), f"share={share:.2f}")


def hands_hidden(
    state: TrackState,
    kpt_conf: float = 0.3,
    hold_s: float = 3.0,
) -> BehaviorResult:
    """Both wrists out of sight (missing/low-confidence) for ``hold_s`` --
    e.g. resting under the desk. Wrist confidence uses a low bar because
    hands behind/occluded still return a point."""
    def hidden(sample: TrackSample) -> Optional[bool]:
        left = point(sample.keypoints, LEFT_WRIST, kpt_conf)
        right = point(sample.keypoints, RIGHT_WRIST, kpt_conf)
        return left is None and right is None

    active, share, _ = _sustained(state, hold_s, hidden)
    return BehaviorResult(active, float(share), f"share={share:.2f}")


def hand_raise(
    state: TrackState,
    kpt_conf: float = 0.3,
    hold_s: float = 1.0,
) -> BehaviorResult:
    """Either wrist held above the head (nose level) for ``hold_s``."""
    def raised(sample: TrackSample) -> Optional[bool]:
        nose = point(sample.keypoints, NOSE, kpt_conf)
        if nose is None:
            return None
        wrists = [
            point(sample.keypoints, idx, kpt_conf)
            for idx in (LEFT_WRIST, RIGHT_WRIST)
        ]
        visible = [w for w in wrists if w is not None]
        if not visible:
            return None
        return any(float(w[1]) < float(nose[1]) for w in visible)

    active, share, _ = _sustained(state, hold_s, raised)
    return BehaviorResult(active, float(share), f"share={share:.2f}")


def stand_up(
    state: TrackState,
    kpt_conf: float = 0.5,
    rise_threshold: float = 0.6,
    window_s: float = 5.0,
) -> BehaviorResult:
    """Stood up: shoulder midpoint rises by > ``rise_threshold`` x shoulder
    width within the last ``window_s`` relative to the lowest shoulder level
    in that window (seated baseline)."""
    samples = state.window(window_s)
    if len(samples) < 2:
        return BehaviorResult(False, 0.0, "insufficient history")
    heights: list[float] = []  # shoulder midpoint y, pixels
    widths: list[float] = []
    for sample in samples:
        left_s = point(sample.keypoints, LEFT_SHOULDER, kpt_conf)
        right_s = point(sample.keypoints, RIGHT_SHOULDER, kpt_conf)
        scale = shoulder_width(sample.keypoints, kpt_conf)
        if left_s is None or right_s is None or not scale:
            continue
        heights.append(float(((left_s + right_s) / 2.0)[1]))
        widths.append(float(scale))
    if len(heights) < 2:
        return BehaviorResult(False, 0.0, "shoulders not visible")
    span = samples[-1].timestamp - samples[0].timestamp
    if span < 0.6 * float(window_s):
        return BehaviorResult(False, 0.0, "insufficient history")
    # Image y grows downward: seated = larger y, standing = smaller y.
    # One scale for the whole window: dividing each frame's y by its own width
    # made a seated person who only turned look like they had risen.
    rise = (max(heights) - heights[-1]) / float(np.median(widths))
    return BehaviorResult(
        rise > float(rise_threshold),
        float(rise),
        f"rise={rise:.2f}",
    )
