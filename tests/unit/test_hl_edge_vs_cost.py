"""Unit tests for the HL edge-vs-cost entry gate (pure module).

Gate rule: veto when expected_move_bps < min_ratio × round_trip_cost_bps, where
expected_move_bps is the distance to **TP1** (the first realized target) — NOT the
size-weighted ladder mean (HL trade analysis 2026-06-15 §4.1).
Defaults: min_ratio=2.0, round_trip_bps=5.0 → floor = 10 bps.

Price math: bps = distance / entry_px * 10_000.
At entry_px=50_000: 1 bp = 5.0 price units.
Floor = 10 bps = 50 price units from entry.

Boundary: < vetoes, >= passes.
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "src"))

from exits.target_planner import TargetPlan
from risk.hl_edge_vs_cost import edge_vs_cost_reason

_ENTRY = 50_000.0


def _plan(net_tp: float, targets: tuple = (), fractions: tuple = ()) -> TargetPlan:
    return TargetPlan(
        regime="TRENDING",
        gross_target_1_px=net_tp,
        net_target_1_px=net_tp,
        trailing_atr_multiplier=None,
        partial_size_pct=0.0,
        breakeven_at_r=1.0,
        breakeven_enabled=True,
        time_stop_sec=3600,
        expected_net_r=1.5,
        cost_deduction_r=0.1,
        targets_px=targets,
        tranche_fractions=fractions,
    )


def _cfg(**overrides) -> dict:
    base = {
        "edge_vs_cost_enabled": True,
        "edge_vs_cost_min_ratio": 2.0,
        "edge_vs_cost_round_trip_bps": 5.0,
    }
    base.update(overrides)
    return base


class TestSingleTpGate:
    def test_tp_below_floor_vetoed(self):
        # 0.5 bps (distance=2.5) < 10 bps floor → veto
        plan = _plan(net_tp=_ENTRY + 2.5)
        assert edge_vs_cost_reason(plan, _ENTRY, _cfg()) == "edge_below_cost"

    def test_tp_above_floor_allowed(self):
        # 12 bps (distance=60) > 10 bps floor → pass
        plan = _plan(net_tp=_ENTRY + 60.0)
        assert edge_vs_cost_reason(plan, _ENTRY, _cfg()) is None

    def test_tp_exactly_at_floor_passes(self):
        # 10 bps exactly = 2.0 × 5.0 → >= floor → passes
        plan = _plan(net_tp=_ENTRY + 50.0)
        assert edge_vs_cost_reason(plan, _ENTRY, _cfg()) is None

    def test_tp_one_unit_below_floor_vetoed(self):
        # 9.98 bps (distance=49.9) < 10 bps → veto
        plan = _plan(net_tp=_ENTRY + 49.9)
        assert edge_vs_cost_reason(plan, _ENTRY, _cfg()) == "edge_below_cost"

    def test_short_tp_above_floor_allowed(self):
        # SHORT: TP below entry, 12 bps away → abs distance passes
        plan = _plan(net_tp=_ENTRY - 60.0)
        assert edge_vs_cost_reason(plan, _ENTRY, _cfg()) is None

    def test_short_tp_below_floor_vetoed(self):
        # SHORT: TP very close, 0.5 bps away → veto
        plan = _plan(net_tp=_ENTRY - 2.5)
        assert edge_vs_cost_reason(plan, _ENTRY, _cfg()) == "edge_below_cost"


class TestTp1Measurement:
    """The gate measures TP1 (rung 0), never the size-weighted ladder mean."""

    def test_tp1_above_floor_passes(self):
        # TP1=12 bps > 10 floor → pass (TP2 irrelevant to the decision).
        tp1 = _ENTRY + 60.0
        tp2 = _ENTRY + 120.0
        plan = _plan(net_tp=tp1, targets=(tp1, tp2), fractions=(0.5, 0.5))
        assert edge_vs_cost_reason(plan, _ENTRY, _cfg()) is None

    def test_tp1_below_floor_vetoed(self):
        # TP1=3 bps < 10 floor → veto regardless of the far rung.
        tp1 = _ENTRY + 15.0
        tp2 = _ENTRY + 75.0
        plan = _plan(net_tp=tp1, targets=(tp1, tp2), fractions=(0.8, 0.2))
        assert edge_vs_cost_reason(plan, _ENTRY, _cfg()) == "edge_below_cost"

    def test_tp1_at_floor_passes(self):
        # TP1=10 bps exactly = floor → passes.
        tp1 = _ENTRY + 50.0
        tp2 = _ENTRY + 200.0
        plan = _plan(net_tp=tp1, targets=(tp1, tp2), fractions=(0.5, 0.5))
        assert edge_vs_cost_reason(plan, _ENTRY, _cfg()) is None

    def test_weighted_mean_passes_but_tp1_vetoes(self):
        # The crux (§4.1): TP1=8 bps (frac 0.7), TP2=40 bps (frac 0.3).
        # size-weighted mean = 0.7·8 + 0.3·40 = 17.6 bps → would PASS the 10-bip
        # floor under the old code. TP1=8 bps < 10 → the gate now VETOES, because
        # most exits land at or below TP1, so the realized edge is the small one.
        tp1 = _ENTRY + 40.0   # 8 bps
        tp2 = _ENTRY + 200.0  # 40 bps
        plan = _plan(net_tp=tp1, targets=(tp1, tp2), fractions=(0.7, 0.3))
        assert edge_vs_cost_reason(plan, _ENTRY, _cfg()) == "edge_below_cost"

    def test_ladder_uses_first_rung_not_net_tp_when_they_differ(self):
        # Defensive: targets_px[0] is authoritative for TP1 even if net_target_1_px
        # were set lower; here rung0=12 bps passes while net_tp is a stale 3 bps.
        rung0 = _ENTRY + 60.0  # 12 bps
        rung1 = _ENTRY + 120.0
        plan = _plan(net_tp=_ENTRY + 15.0, targets=(rung0, rung1), fractions=(0.5, 0.5))
        assert edge_vs_cost_reason(plan, _ENTRY, _cfg()) is None


class TestFailOpen:
    def test_gate_disabled_returns_none(self):
        plan = _plan(net_tp=_ENTRY + 2.5)  # would veto if enabled
        assert edge_vs_cost_reason(plan, _ENTRY, _cfg(edge_vs_cost_enabled=False)) is None

    def test_none_target_plan_returns_none(self):
        assert edge_vs_cost_reason(None, _ENTRY, _cfg()) is None

    def test_zero_entry_px_returns_none(self):
        plan = _plan(net_tp=_ENTRY + 60.0)
        assert edge_vs_cost_reason(plan, 0.0, _cfg()) is None

    def test_negative_entry_px_returns_none(self):
        plan = _plan(net_tp=_ENTRY + 60.0)
        assert edge_vs_cost_reason(plan, -1.0, _cfg()) is None

    def test_mismatched_tranche_lengths_falls_back_to_net_tp(self):
        # len(targets)=2 but len(fractions)=1 → fall back to net_target_1_px (12 bps → pass)
        tp = _ENTRY + 60.0
        plan = _plan(net_tp=tp, targets=(tp, _ENTRY + 120.0), fractions=(1.0,))
        assert edge_vs_cost_reason(plan, _ENTRY, _cfg()) is None

    def test_empty_ladder_uses_net_tp(self):
        # No ladder → fall back to net_target_1_px
        plan = _plan(net_tp=_ENTRY + 60.0, targets=(), fractions=())
        assert edge_vs_cost_reason(plan, _ENTRY, _cfg()) is None

    def test_gate_off_when_key_absent(self):
        # edge_vs_cost_enabled absent → defaults False → no veto
        plan = _plan(net_tp=_ENTRY + 2.5)
        assert edge_vs_cost_reason(plan, _ENTRY, {}) is None


class TestConfigKnobs:
    def test_tighter_ratio_allows_smaller_tp(self):
        # k=1.0, cost=5 bps → floor=5 bps. 6 bps TP (distance=30) → passes
        plan = _plan(net_tp=_ENTRY + 30.0)
        cfg = _cfg(edge_vs_cost_min_ratio=1.0, edge_vs_cost_round_trip_bps=5.0)
        assert edge_vs_cost_reason(plan, _ENTRY, cfg) is None

    def test_higher_cost_raises_floor(self):
        # k=2.0, cost=10 bps → floor=20 bps. 12 bps TP (distance=60) → veto
        plan = _plan(net_tp=_ENTRY + 60.0)
        cfg = _cfg(edge_vs_cost_min_ratio=2.0, edge_vs_cost_round_trip_bps=10.0)
        assert edge_vs_cost_reason(plan, _ENTRY, cfg) == "edge_below_cost"
