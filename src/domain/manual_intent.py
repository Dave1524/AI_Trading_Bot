"""Operator manual-intent contract for the HL write path (Phase 3 Slice C).

A ``ManualIntent`` is one operator request from the terminal, transported on the
``hl:manual_intent:{symbol}`` Redis Stream. The executor is the single consumer;
it validates each intent through ``risk.hl_manual_intent_gate`` and acks. Pure —
no Redis, no I/O, and (HL track boundary) never imports ``contracts``.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class ManualIntentAction(str, Enum):
    """The five manual actions the terminal may request (IA §4 co-pilot semantics)."""

    CLOSE = "close"
    PARTIAL_CLOSE = "partial_close"
    STOP_BREAKEVEN = "stop_breakeven"
    ADJUST_STOP = "adjust_stop"
    ADJUST_TARGET = "adjust_target"


@dataclass(frozen=True)
class ManualIntent:
    """One parsed operator request. ``pct``/``stop_px``/``target_px`` apply per action."""

    intent_id: str
    action: ManualIntentAction
    pct: float = 0.0
    stop_px: float = 0.0
    target_px: float = 0.0
    ts_ms: int = 0


def parse_manual_intent(fields: dict[str, str]) -> ManualIntent | None:
    """Parse raw stream fields into a ``ManualIntent``; None when malformed.

    Never raises — a malformed entry must yield a rejected ack, not an executor
    error (failure-safe).
    """
    intent_id = fields.get("intent_id", "")
    raw_action = fields.get("action", "")
    if not intent_id or raw_action not in ManualIntentAction._value2member_map_:
        return None
    try:
        return ManualIntent(
            intent_id=intent_id,
            action=ManualIntentAction(raw_action),
            pct=float(fields.get("pct", 0) or 0),
            stop_px=float(fields.get("stop_px", 0) or 0),
            target_px=float(fields.get("target_px", 0) or 0),
            ts_ms=int(float(fields.get("ts_ms", 0) or 0)),
        )
    except (TypeError, ValueError):
        return None
