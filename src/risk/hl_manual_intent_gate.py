"""Risk gate for operator manual intents (Phase 3 Slice C).

The executor validates every manual intent INLINE through this gate — not via
HLRiskAgent, which early-returns while the kill switch is active and so could
never process a close-during-halt (the single most important manual action).

Risk model: closes / partial closes / stop tightens REDUCE risk by construction
and need no limit approval — they stay allowed while halted. A stop WIDEN is the
only intent that increases open risk: it requires the ``manual_stop_widen_allowed``
knob, a non-halted system, and a passing HLRiskLimits daily-loss gate. Stops and
targets that have already crossed the mark are rejected (they would fire
instantly at an unrealistic paper fill).

Never raises — always returns a ``RiskDecision`` (same contract as HLRiskLimits).
"""

from __future__ import annotations

import logging

from domain.manual_intent import ManualIntent, ManualIntentAction
from domain.types import Side
from risk.hl_limits import HLRiskLimits, RiskDecision

logger = logging.getLogger(__name__)

_APPROVED = RiskDecision(approved=True, reason="ok")


def validate_manual_intent(
    intent: ManualIntent,
    *,
    side: Side | None,
    current_stop_px: float,
    mark_px: float | None,
    candidate_stop_px: float,
    halted: bool,
    widen_allowed: bool,
    limits: HLRiskLimits,
    realized_pnl_usd: float,
    capital_usd: float,
) -> RiskDecision:
    """Approve or reject one manual intent against the open position + risk limits.

    ``side`` is None when the symbol has no open position. ``candidate_stop_px``
    is the effective stop the intent would set (the caller resolves breakeven).
    """
    try:
        if side is None:
            return RiskDecision(approved=False, reason="no_position")
        if mark_px is None:
            return RiskDecision(approved=False, reason="mark_unavailable")
        if intent.action is ManualIntentAction.CLOSE:
            return _APPROVED
        if intent.action is ManualIntentAction.PARTIAL_CLOSE:
            return _gate_partial(intent)
        if intent.action is ManualIntentAction.ADJUST_TARGET:
            return _gate_target(intent, side, mark_px, halted)
        return _gate_stop(
            intent, side, current_stop_px, mark_px, candidate_stop_px,
            halted, widen_allowed, limits, realized_pnl_usd, capital_usd,
        )
    except Exception:
        logger.warning("validate_manual_intent: unexpected error; rejecting", exc_info=True)
        return RiskDecision(approved=False, reason="gate_error")


def _gate_partial(intent: ManualIntent) -> RiskDecision:
    if not 0.0 < intent.pct < 1.0:
        return RiskDecision(approved=False, reason="invalid_pct")
    return _APPROVED


def _gate_target(
    intent: ManualIntent, side: Side, mark_px: float, halted: bool
) -> RiskDecision:
    if halted:
        return RiskDecision(approved=False, reason="halted_risk_reducing_only")
    if intent.target_px < 0:
        return RiskDecision(approved=False, reason="invalid_target")
    if intent.target_px > 0 and _crosses_mark(side, intent.target_px, mark_px, is_target=True):
        return RiskDecision(approved=False, reason="target_crosses_mark")
    return _APPROVED


def _gate_stop(
    intent: ManualIntent,
    side: Side,
    current_stop_px: float,
    mark_px: float,
    candidate_stop_px: float,
    halted: bool,
    widen_allowed: bool,
    limits: HLRiskLimits,
    realized_pnl_usd: float,
    capital_usd: float,
) -> RiskDecision:
    if candidate_stop_px <= 0:
        return RiskDecision(approved=False, reason="invalid_stop")
    if _crosses_mark(side, candidate_stop_px, mark_px, is_target=False):
        return RiskDecision(approved=False, reason="stop_crosses_mark")
    if not _is_widen(side, current_stop_px, candidate_stop_px):
        return _APPROVED
    if intent.action is ManualIntentAction.STOP_BREAKEVEN:
        return RiskDecision(approved=False, reason="already_beyond_breakeven")
    if not widen_allowed:
        return RiskDecision(approved=False, reason="stop_widen_blocked")
    if halted:
        return RiskDecision(approved=False, reason="halted_risk_reducing_only")
    daily = limits.check_daily_loss(realized_pnl_usd, capital_usd)
    return daily if not daily.approved else _APPROVED


def _is_widen(side: Side, current_stop_px: float, candidate_stop_px: float) -> bool:
    """A widen moves the stop AWAY from the mark. Adding a stop to a stopless
    position (current 0) always reduces risk — never a widen."""
    if current_stop_px <= 0:
        return False
    if side == Side.LONG:
        return candidate_stop_px < current_stop_px
    return candidate_stop_px > current_stop_px


def _crosses_mark(side: Side, px: float, mark_px: float, is_target: bool) -> bool:
    """True when the level is on the trigger side of the mark and would fire instantly.

    LONG: stop fires at/below the mark, target at/above; SHORT mirrored.
    """
    if side == Side.LONG:
        return px <= mark_px if is_target else px >= mark_px
    return px >= mark_px if is_target else px <= mark_px
