"""Behavior rules evaluated per tracked person (M2: motion, M3: the rest)."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(slots=True)
class BehaviorResult:
    """Outcome of one behavior rule for one track at one moment."""

    active: bool
    score: float = 0.0
    detail: str = ""


# Imports placed after BehaviorResult so submodules can `from . import BehaviorResult`.
from .devices import device_presence, earbuds_near_person, smartwatch_near_person  # noqa: E402
from .hand_to_body import hand_to_body  # noqa: E402
from .interaction import InteractionResult, interaction_pairs  # noqa: E402
from .motion import body_motion, head_motion  # noqa: E402
from .movement import hand_raise, hands_hidden, head_turn, lean, stand_up  # noqa: E402
from .phone_use import phone_near_person, phone_use  # noqa: E402
from .posture import sleeping, walking  # noqa: E402
from .suspicious import suspicious_score  # noqa: E402
from .talking import talking  # noqa: E402

__all__ = [
    "BehaviorResult",
    "InteractionResult",
    "body_motion",
    "device_presence",
    "earbuds_near_person",
    "hand_raise",
    "hand_to_body",
    "hands_hidden",
    "head_motion",
    "head_turn",
    "lean",
    "interaction_pairs",
    "phone_near_person",
    "phone_use",
    "sleeping",
    "smartwatch_near_person",
    "stand_up",
    "suspicious_score",
    "talking",
    "walking",
]
