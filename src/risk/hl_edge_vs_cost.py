"""Pure edge-vs-cost entry gate for the HL risk pipeline.

ONE responsibility: decide whether a signal's planned TP distance clears the
round-trip fee by a configurable factor. No Redis, no agent state, no I/O.

Gate rule (in bps of entry price):
    expected_move_bps = size-weighted mean of TP-tranche distances
                        (degrades to single net_target_1_px when no ladder)
    round_trip_cost_bps = edge_vs_cost_round_trip_bps (config knob)
    veto if expected_move_bps < edge_vs_cost_min_ratio × round_trip_cost_bps

Fail-safe: never raises. Disabled gate, None target_plan, entry_px <= 0, or
any missing field → None (no veto). Consistent with codebase "do not lock out
on missing data" default (see hl_no_trade_zone.py, hl_volatile_gate.py).
"""

from __future__ import annotations

from exits.target_planner import TargetPlan

_BPS = 10_000.0


def edge_vs_cost_reason(
    target_plan: TargetPlan | None, entry_px: float, config: dict
) -> str | None:
    """Return 'edge_below_cost' when planned TP cannot clear round-trip fees, else None."""
    if not config.get("edge_vs_cost_enabled", False):
        return None
    if target_plan is None or entry_px <= 0:
        return None
    expected_bps = _expected_move_bps(target_plan, entry_px)
    if expected_bps is None:
        return None
    min_ratio = float(config.get("edge_vs_cost_min_ratio", 2.0))
    cost_bps = float(config.get("edge_vs_cost_round_trip_bps", 5.0))
    if expected_bps < min_ratio * cost_bps:
        return "edge_below_cost"
    return None


def _expected_move_bps(target_plan: TargetPlan, entry_px: float) -> float | None:
    """Size-weighted mean of TP distances in bps; falls back to single net TP."""
    targets = target_plan.targets_px
    fractions = target_plan.tranche_fractions
    if targets and fractions and len(targets) == len(fractions):
        return _weighted_distance_bps(targets, fractions, entry_px)
    return _single_tp_distance_bps(target_plan.net_target_1_px, entry_px)


def _weighted_distance_bps(
    targets: tuple[float, ...], fractions: tuple[float, ...], entry_px: float
) -> float | None:
    total_weight = sum(fractions)
    if total_weight <= 0:
        return None
    weighted = sum(
        f * abs(tp - entry_px) / entry_px * _BPS
        for f, tp in zip(fractions, targets)
    )
    return weighted / total_weight


def _single_tp_distance_bps(tp_px: float | None, entry_px: float) -> float | None:
    if tp_px is None:
        return None
    return abs(tp_px - entry_px) / entry_px * _BPS
