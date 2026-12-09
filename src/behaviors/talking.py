"""Talking rule (M3): mouth-open cycles in the MAR time series.

Video-only heuristic (plan section 10): repeated mouth opening/closing
looks like speaking, but chewing/yawning can trigger it too. There is no
audio analysis.

Precision matters here: a closed, still mouth still produces landmark
jitter, and jitter alone crosses any mean/median threshold many times.
So a cycle only counts when MAR crosses a **hysteresis band derived from
the person's own MAR range** (lower inset, then upper inset), and talking
additionally requires a minimum MAR range and an
absolute open-mouth peak. A constant/jittering closed mouth therefore
cannot trigger it, while a person whose resting/speech MAR baseline sits
above any fixed band still can.
"""

from __future__ import annotations

import numpy as np

from ..tracking import TrackState
from . import BehaviorResult

def _count_open_cycles(values: np.ndarray) -> int:
    """Count excursions across an adaptive hysteresis band.

    The band is inset into the smoothed signal's own range (30% / 70%), so
    it adapts to each person's baseline without coinciding with clustered
    values the way percentile thresholds can. Amplitude is gated separately
    in ``talking`` (range/peak), so jitter-only signals cannot fire.
    """
    if len(values) < 2:
        return 0
    lo_val = float(np.min(values))
    hi_val = float(np.max(values))
    span = hi_val - lo_val
    if span < 1e-9:
        return 0
    low = lo_val + 0.3 * span
    high = lo_val + 0.7 * span
    cycles = 0
    below = bool(values[0] < low)
    for value in values[1:]:
        if value < low:
            below = True
        elif value > high and below:
            cycles += 1
            below = False
    return cycles


def _smooth(values: np.ndarray, window: int = 3) -> np.ndarray:
    """Median filter (width 3): removes single-frame landmark spikes while
    preserving real open/close transitions (a mean filter would average
    alternating open/closed samples into a flat middle signal)."""
    if len(values) < window:
        return values
    padded = np.pad(values, (window // 2, window // 2), mode="edge")
    windows = np.lib.stride_tricks.sliding_window_view(padded, window)
    return np.median(windows, axis=1)


def talking(
    state: TrackState,
    window_s: float = 3.0,
    cycles_threshold: int = 3,
    std_threshold: float = 0.03,
    min_samples: int = 6,
    min_range: float = 0.08,
    open_peak: float = 0.25,
) -> BehaviorResult:
    """Active only with real mouth-open evidence in the last ``window_s``:
    at least ``cycles_threshold`` hysteresis open/close cycles, a MAR range
    (p95-p5) of at least ``min_range``, and an open peak (p90) of at least
    ``open_peak``. ``std_threshold`` only raises the range floor
    (``max(min_range, 2*std_threshold)``); std alone never triggers.
    Score is MAR std, kept for diagnostics."""
    samples = state.face_window(window_s)
    scored = [s for s in samples if s.mar is not None]
    if len(samples) < int(min_samples) or len(scored) < int(min_samples):
        return BehaviorResult(False, 0.0, "insufficient face history")

    values = np.array([float(s.mar) for s in scored], dtype=np.float64)
    values = values[np.isfinite(values)]
    if len(values) < int(min_samples):
        return BehaviorResult(False, 0.0, "insufficient face history")

    smoothed = _smooth(values)
    # Brief mouth closures between syllables can last a single sample and be
    # erased by the median filter, so also count cycles on the raw series.
    # The range/peak gates below still block jitter-only signals.
    cycles = max(_count_open_cycles(smoothed), _count_open_cycles(values))
    range_floor = max(float(min_range), 2.0 * float(std_threshold))
    mar_range = float(
        max(
            np.percentile(smoothed, 95) - np.percentile(smoothed, 5),
            np.percentile(values, 95) - np.percentile(values, 5),
        )
    )
    peak = float(np.percentile(values, 90))
    std = float(np.std(values))

    active = (
        cycles >= int(cycles_threshold)
        and mar_range >= range_floor
        and peak >= float(open_peak)
    )
    return BehaviorResult(
        active,
        std,
        f"cycles={cycles} range={mar_range:.2f} peak={peak:.2f} samples={len(values)}",
    )
