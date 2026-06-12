"""Strategy trade-intent hints — validated overrides of the planner outputs (M1 seam).

Strategies may publish ``stop_px`` / ``targets`` price hints with a Signal
(North Star §5: the strategy PRODUCES the trade intent). The risk agent prefers
a hint over its own ATR/regime planner output ONLY when the hint passes the
same safety floors the planners enforce; anything else falls back to the
planner plan with a WARNING.

A hint can relocate a plan the planners already allow, but can never CREATE
one: a None plan stays None, so the VOLATILE no-TP rule, the net-of-costs
expectancy screen, and the ATR-warmup "no plan = no trade" decision all stand.

Pure, no I/O — mirrors ``stop_engine`` / ``target_planner`` (NO Redis, NO
``contracts`` imports). Never raises into the trading path.
"""

from __future__ import annotations

import logging
import math
from collections.abc import Sequence
from dataclasses import replace

from exits.stop_engine import StopPlan, min_stop_distance
from exits.target_planner import TargetPlan

logger = logging.getLogger(__name__)

# StopPlan.basis token marking a strategy-authored stop (vs "atr"/"structure"/
# "hybrid"); k_used is 0.0 on these plans because no ATR multiplier was applied.
BASIS_STRATEGY_HINT = "strategy_hint"


def apply_stop_hint(
    plan: StopPlan | None,
    hint_px: float | None,
    entry_px: float,
    side: str,
    config: dict,
) -> StopPlan | None:
    """Replace the planner stop with the strategy's hint when it is safe.

    Falls back to ``plan`` unchanged when there is no hint, no plan (warmup —
    the floor cannot be validated without ATR context), the hint sits on the
    wrong side of entry, or the hint is tighter than the ``min_atr_pct`` floor.
    Regime facts (``regime``, ``reduce_size_signal``) survive the override —
    they describe the market, not the stop.
    """
    if plan is None or hint_px is None:
        return plan
    distance = _stop_hint_distance(hint_px, entry_px, side)
    if distance is None:
        logger.warning(
            "[trade_intent] Stop hint %.6g on the wrong side of entry %.6g (%s) — using planner stop",
            hint_px,
            entry_px,
            side,
        )
        return plan
    floor = min_stop_distance(entry_px, config)
    if distance < floor:
        logger.warning(
            "[trade_intent] Stop hint %.6g within the noise floor (%.6g < %.6g) — using planner stop",
            hint_px,
            distance,
            floor,
        )
        return plan
    logger.info(
        "[trade_intent] Using strategy stop hint %.6g (planner %.6g, %s)",
        hint_px,
        plan.stop_px,
        side,
    )
    return replace(
        plan,
        stop_px=float(hint_px),
        stop_distance=distance,
        basis=BASIS_STRATEGY_HINT,
        k_used=0.0,
    )


def apply_targets_hint(
    plan: TargetPlan | None,
    hints: Sequence[float],
    entry_px: float,
    side: str,
) -> TargetPlan | None:
    """Replace the planner take-profit prices with the strategy's hints when safe.

    Falls back to ``plan`` unchanged when there are no hints or no plan, when a
    hint sits on the wrong side of entry or the ladder does not strictly walk
    away from it, or when the FIRST hint is nearer than ``net_target_1_px`` —
    that price already IS the minimum the net-of-costs expectancy screen
    accepts, so a nearer target would loosen the gate. On a multi-tranche plan
    the hint count must match the rung count (tranche fractions stay paired).
    """
    if plan is None or not hints:
        return plan
    if not _hints_walk_away_from_entry(hints, entry_px, side, plan.net_target_1_px):
        logger.warning(
            "[trade_intent] Target hints %s invalid vs entry %.6g / net floor %.6g (%s) — using planner targets",
            list(hints),
            entry_px,
            plan.net_target_1_px,
            side,
        )
        return plan
    if plan.targets_px:
        return _replace_ladder(plan, hints)
    if len(hints) > 1:
        logger.debug(
            "[trade_intent] Single-target plan: using first of %d target hints",
            len(hints),
        )
    logger.info(
        "[trade_intent] Using strategy target hint %.6g (planner %.6g)",
        hints[0],
        plan.net_target_1_px,
    )
    return replace(plan, net_target_1_px=float(hints[0]))


def _stop_hint_distance(hint_px: float, entry_px: float, side: str) -> float | None:
    """Stop distance when the hint is finite and on the loss side of entry; else None."""
    if not math.isfinite(hint_px):
        return None
    if _is_long(side):
        return entry_px - hint_px if hint_px < entry_px else None
    return hint_px - entry_px if hint_px > entry_px else None


def _hints_walk_away_from_entry(
    hints: Sequence[float], entry_px: float, side: str, net_target_1_px: float
) -> bool:
    """All hints finite, on the profit side, strictly farther one-by-one, and the
    first one at least as far as the expectancy-screened first target.

    The explicit finiteness check matters: NaN compares False against everything,
    so without it a NaN in the MIDDLE of a ladder would sail through the pairwise
    monotonicity test."""
    if not all(math.isfinite(float(h)) for h in hints):
        return False
    sign = 1.0 if _is_long(side) else -1.0
    distances = [sign * (float(h) - entry_px) for h in hints]
    if any(d <= 0 for d in distances):
        return False
    if any(later <= earlier for earlier, later in zip(distances, distances[1:])):
        return False
    return distances[0] >= sign * (net_target_1_px - entry_px)


def _replace_ladder(plan: TargetPlan, hints: Sequence[float]) -> TargetPlan:
    if len(hints) != len(plan.targets_px):
        logger.warning(
            "[trade_intent] %d target hints vs %d-rung ladder — using planner targets",
            len(hints),
            len(plan.targets_px),
        )
        return plan
    logger.info(
        "[trade_intent] Using strategy target ladder %s (planner %s)",
        list(hints),
        list(plan.targets_px),
    )
    return replace(
        plan,
        net_target_1_px=float(hints[0]),
        targets_px=tuple(float(h) for h in hints),
    )


def _is_long(side: str) -> bool:
    return side.upper() == "LONG"
