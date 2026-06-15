"""Pure edge-vs-cost entry gate for the HL risk pipeline.

ONE responsibility: decide whether a signal's planned TP distance clears the
round-trip fee by a configurable factor. No Redis, no agent state, no I/O.

Gate rule (in bps of entry price):
    expected_move_bps = distance to TP1 (the first realized target — rung 0 of the
                        ladder, or net_target_1_px when no ladder)
    round_trip_cost_bps = edge_vs_cost_round_trip_bps (config knob)
    veto if expected_move_bps < edge_vs_cost_min_ratio × round_trip_cost_bps

TP1, not the size-weighted ladder mean: most exits land at or below TP1
(reversal_signal / stop_hit), so the edge a trade actually realizes is the TP1
distance. The mean (~1.5×TP1 on a 30/30 ladder) let a 6.7-bip TP1 clear a 10-bip
floor — the calibration hole that leaked 41/87 sub-edge trades on 2026-06-15
(HL trade analysis 2026-06-15 §4.1).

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
    """Distance to TP1 (the first realized target) in bps.

    TP1 is rung 0 of the priced ladder when one exists, else ``net_target_1_px``
    (rung 0 == net target 1 by construction in ``target_planner._ladder_px``).
    """
    tp1_px = target_plan.targets_px[0] if target_plan.targets_px else target_plan.net_target_1_px
    return _single_tp_distance_bps(tp1_px, entry_px)


def _single_tp_distance_bps(tp_px: float | None, entry_px: float) -> float | None:
    if tp_px is None:
        return None
    return abs(tp_px - entry_px) / entry_px * _BPS
