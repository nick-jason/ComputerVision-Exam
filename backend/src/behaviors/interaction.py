"""Interaction rule (M3): two people close together, facing each other.

Proximity + orientation heuristic (plan section 10). Facing is judged
primarily by nose-vs-torso direction (robust when people are side-on to the
camera, where their shoulder line collapses to a point), with the
shoulder-vector dot product as a fallback.
"""

from __future__ import annotations

from dataclasses import dataclass
from itertools import combinations
from typing import Dict, List, Mapping, Optional, Tuple

import numpy as np

from ..geometry import (
    LEFT_SHOULDER,
    NOSE,
    RIGHT_SHOULDER,
    point,
    shoulder_width,
    torso_center,
)
from ..tracking import TrackSample, TrackState
from . import BehaviorResult


@dataclass(slots=True)
class InteractionResult:
    pair: Tuple[int, int]
    result: BehaviorResult  # score = latest bbox gap / avg person height


def _bbox_gap(a: np.ndarray, b: np.ndarray) -> float:
    dx = max(float(b[0] - a[2]), float(a[0] - b[2]), 0.0)
    dy = max(float(b[1] - a[3]), float(a[1] - b[3]), 0.0)
    return float(np.hypot(dx, dy))


def _nose_direction(sample: TrackSample, kpt_conf: float) -> Optional[float]:
    """Signed nose offset from torso center, normalized by body scale.

    Positive = nose right of torso center (facing right), negative = facing
    left. Near zero = facing the camera (or nose not visible)."""
    nose = point(sample.keypoints, NOSE, kpt_conf)
    center = torso_center(sample.keypoints, kpt_conf)
    if nose is None or center is None:
        return None
    scale = shoulder_width(sample.keypoints, kpt_conf)
    if scale is None and len(sample.bbox) >= 4:
        scale = float(sample.bbox[2] - sample.bbox[0])
    if scale is None or scale <= 1e-6:
        return None
    return float((nose[0] - center[0]) / scale)


def _facing_each_other(
    sa: TrackSample, sb: TrackSample, kpt_conf: float, dot_threshold: float
) -> bool:
    # Primary test (profile-robust): left person's nose points right and the
    # right person's nose points left.
    ordered = sorted((sa, sb), key=lambda s: 0.5 * (float(s.bbox[0]) + float(s.bbox[2])))
    dir_left = _nose_direction(ordered[0], kpt_conf)
    dir_right = _nose_direction(ordered[1], kpt_conf)
    if dir_left is not None and dir_right is not None:
        if dir_left > 0.08 and dir_right < -0.08:
            return True

    # Fallback: opposite shoulder-line directions.
    va = _shoulder_vector(sa.keypoints, kpt_conf)
    vb = _shoulder_vector(sb.keypoints, kpt_conf)
    if va is None or vb is None:
        return False
    return float(np.dot(va, vb)) < dot_threshold


def _shoulder_vector(keypoints: np.ndarray, kpt_conf: float) -> Optional[np.ndarray]:
    left = point(keypoints, LEFT_SHOULDER, kpt_conf)
    right = point(keypoints, RIGHT_SHOULDER, kpt_conf)
    if left is None or right is None:
        return None
    vec = np.asarray(right, dtype=np.float64) - np.asarray(left, dtype=np.float64)
    norm = float(np.linalg.norm(vec))
    if norm < 1e-6:
        return None
    return vec / norm


def _pair_active(
    sa: TrackSample,
    sb: TrackSample,
    kpt_conf: float,
    gap_threshold: float,
    dot_threshold: float,
) -> tuple[bool, float]:
    heights = [float(s.bbox[3] - s.bbox[1]) for s in (sa, sb) if len(s.bbox) >= 4]
    avg_h = float(np.mean(heights)) if heights else 0.0
    if avg_h <= 1e-6:
        return False, 0.0
    gap_norm = _bbox_gap(sa.bbox, sb.bbox) / avg_h
    facing = _facing_each_other(sa, sb, kpt_conf, dot_threshold)
    return bool(gap_norm < gap_threshold and facing), float(gap_norm)


def interaction_pairs(
    states: Mapping[int, TrackState],
    kpt_conf: float = 0.5,
    gap_threshold: float = 0.5,
    hold_s: float = 1.0,
    sustain_fraction: float = 0.7,
    facing_dot: float = -0.3,
) -> List[InteractionResult]:
    """Evaluate every person pair. Active requires the pair condition in the
    latest samples and in >= ``sustain_fraction`` of matched-timestamp
    samples over the last ``hold_s`` seconds."""
    results: List[InteractionResult] = []
    for id_a, id_b in combinations(sorted(int(i) for i in states), 2):
        state_a, state_b = states[id_a], states[id_b]
        latest_a, latest_b = state_a.latest, state_b.latest
        if latest_a is None or latest_b is None:
            results.append(
                InteractionResult((id_a, id_b), BehaviorResult(False, 0.0, "no pose history"))
            )
            continue

        latest_active, gap_norm = _pair_active(
            latest_a, latest_b, kpt_conf, gap_threshold, facing_dot
        )

        by_ts: Dict[float, TrackSample] = {
            round(s.timestamp, 6): s for s in state_b.window(hold_s)
        }
        scored = 0
        matched = 0
        for sample_a in state_a.window(hold_s):
            sample_b = by_ts.get(round(sample_a.timestamp, 6))
            if sample_b is None:
                continue
            scored += 1
            active_ab, _ = _pair_active(
                sample_a, sample_b, kpt_conf, gap_threshold, facing_dot
            )
            if active_ab:
                matched += 1
        fraction = (matched / scored) if scored else 0.0
        sustained = scored >= 2 and fraction >= sustain_fraction
        results.append(
            InteractionResult(
                (id_a, id_b),
                BehaviorResult(
                    bool(latest_active and sustained),
                    float(gap_norm),
                    f"gap={gap_norm:.2f} matched={fraction:.2f} n={scored}",
                ),
            )
        )
    return results
