"""Suspicious-score aggregation (0-100) over sustained behavior signals.

Only sustained situations add points (the caller passes signals from rules
that already require holding for a duration): phone use, interaction with
another person, and excessive lean/head-turn. Ordinary movement
(head/body motion, walking) adds nothing. Weights live in config
(``thresholds.suspicious_weights``) so they can be tuned without code edits.
"""

from __future__ import annotations

from typing import Mapping, Optional

DEFAULT_WEIGHTS = {
    "phone_use": 50,
    "sleeping": 50,
    "interaction": 30,
    "lean": 30,
    "head_turn": 30,
    "earbuds": 15,
    "smartwatch": 15,
}

# Signals that count at full weight when present/active.
_FULL_WEIGHT = ("phone_use", "sleeping", "interaction", "earbuds", "smartwatch")


def suspicious_score(
    signals: Optional[Mapping[str, float]], weights: Optional[Mapping[str, float]] = None
) -> int:
    """Score 0-100 from per-behavior signals for one person.

    ``signals`` maps behavior name to strength: 1.0 when active for the
    full-weight signals, or the sustained share (0-1) for ``lean`` /
    ``head_turn``. Lean and head-turn share one bucket capped at their
    weight, scaled by the larger share.
    """
    if not signals:
        return 0
    merged = {**DEFAULT_WEIGHTS, **dict(weights or {})}
    total = 0.0
    for name in _FULL_WEIGHT:
        if signals.get(name):
            total += float(merged.get(name, 0))
    share = max(float(signals.get("lean", 0.0) or 0.0), float(signals.get("head_turn", 0.0) or 0.0))
    share = min(max(share, 0.0), 1.0)
    total += float(merged.get("lean", 0)) * share
    return int(round(min(max(total, 0.0), 100.0)))
