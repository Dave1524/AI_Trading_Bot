"""Phase 1 (HL structural-R) — Reachable structural take-profit target.

When the published range levels are present, ``net_target_1_px`` becomes the
NEAREST structural level in the profit direction that still clears ``min_net_r``
after costs (the cost screen stays). The arithmetic ``min_r``/``min_r_range``
floor is demoted to a FALLBACK used only when no structural level qualifies or
during warmup. ``target_basis`` reports ``"structure"`` vs ``"arithmetic"``.

Pure synthetic inputs — no Redis, no contracts.
"""

from __future__ import annotations

from typing import Any

import pytest

from exits.stop_engine import StopPlan
from exits.target_planner import compute_target_plan

ENTRY = 100.0
STOP_DISTANCE = 2.0  # 1R = 2.0 price units


def _stop_plan(side: str, regime: str, stop_distance: float = STOP_DISTANCE) -> StopPlan:
    stop_px = ENTRY - stop_distance if side.upper() == "LONG" else ENTRY + stop_distance
    return StopPlan(
        stop_px=stop_px,
        stop_distance=stop_distance,
        k_used=2.5,
        basis="atr",
        regime=regime,
        reduce_size_signal=(regime == "VOLATILE"),
    )


def _cfg(**overrides: Any) -> dict[str, Any]:
    base = {
        "min_r": 1.5,
        "min_r_trending": 1.5,
        "min_r_range": 2.0,
        "min_net_r": 0.5,
        "structure_target": True,
        "k_trail": 3.0,
        "partial_size_pct_trending": 0.0,
        "partial_size_pct_range": 0.5,
        "breakeven_at_r": 1.0,
        "breakeven_enabled": True,
        "time_stop_sec": 3600,
        "time_stop_sec_range": 1800,
        # Low costs so the gate passes unless a test raises them.
        "entry_slippage_bps": 1.0,
        "exit_slippage_bps": 1.0,
        "taker_fee_entry_bps": 1.0,
        "taker_fee_exit_bps": 1.0,
        "expected_hold_hours": 4,
    }
    base.update(overrides)
    return base


def _feats(**overrides: Any) -> dict[str, Any]:
    base = {"atr_1m": 2.0, "spread_bps": 2.0, "funding_rate": 0.0}
    base.update(overrides)
    return base


# ── Structural target chosen (nearest qualifying level) ─────────────────────


class TestStructuralTargetLong:
    def test_long_targets_range_mid_when_near_low(self):
        # entry near range low; range_mid=105 is the nearest level ABOVE entry.
        # 1R = 2.0, so 105 = entry + 2.5R, comfortably clears min_net_r after cost.
        feats = _feats(range_pct=0.2, range_mid=105.0, range_key_upper=107.5, range_high=110.0)
        plan = compute_target_plan(_stop_plan("LONG", "RANGE"), ENTRY, "LONG", feats, _cfg())
        assert plan is not None
        assert plan.target_basis == "structure"
        assert plan.net_target_1_px == pytest.approx(105.0)

    def test_long_picks_nearest_level_above_entry(self):
        # range_mid=101.0 is below the net-floor after cost; the NEAREST level that
        # still clears min_net_r is range_key_upper=106.0.
        # Arithmetic net floor ~= 1.5R - cost ~= entry + ~2.9 (=> >= 102.9).
        feats = _feats(range_pct=0.45, range_mid=101.0, range_key_upper=106.0, range_high=110.0)
        plan = compute_target_plan(_stop_plan("LONG", "TRENDING"), ENTRY, "LONG", feats, _cfg())
        assert plan is not None
        assert plan.target_basis == "structure"
        assert plan.net_target_1_px == pytest.approx(106.0)

    def test_long_net_target_clears_min_net_r(self):
        feats = _feats(range_pct=0.2, range_mid=105.0)
        plan = compute_target_plan(_stop_plan("LONG", "RANGE"), ENTRY, "LONG", feats, _cfg())
        assert plan is not None
        assert plan.expected_net_r >= _cfg()["min_net_r"]

    def test_long_structure_target_above_entry(self):
        feats = _feats(range_pct=0.2, range_mid=105.0)
        plan = compute_target_plan(_stop_plan("LONG", "RANGE"), ENTRY, "LONG", feats, _cfg())
        assert plan is not None
        assert plan.net_target_1_px > ENTRY


class TestStructuralTargetShort:
    def test_short_targets_range_mid_when_near_high(self):
        # SHORT near range high; range_mid=95 is the nearest level BELOW entry.
        feats = _feats(range_pct=0.8, range_mid=95.0, range_key_lower=92.5, range_low=90.0)
        plan = compute_target_plan(_stop_plan("SHORT", "RANGE"), ENTRY, "SHORT", feats, _cfg())
        assert plan is not None
        assert plan.target_basis == "structure"
        assert plan.net_target_1_px == pytest.approx(95.0)
        assert plan.net_target_1_px < ENTRY

    def test_short_picks_nearest_qualifying_level_below_entry(self):
        feats = _feats(range_pct=0.55, range_mid=99.0, range_key_lower=94.0, range_low=90.0)
        plan = compute_target_plan(_stop_plan("SHORT", "TRENDING"), ENTRY, "SHORT", feats, _cfg())
        assert plan is not None
        assert plan.target_basis == "structure"
        assert plan.net_target_1_px == pytest.approx(94.0)


# ── Fallback: no structural level qualifies / warmup -> arithmetic ───────────


class TestStructuralTargetFallback:
    def test_no_range_levels_is_arithmetic(self):
        plan = compute_target_plan(_stop_plan("LONG", "RANGE"), ENTRY, "LONG", _feats(), _cfg())
        assert plan is not None
        assert plan.target_basis == "arithmetic"
        # arithmetic RANGE floor at min_r_range=2.0 -> entry + 2.0*2.0 = 104.0 gross
        assert plan.gross_target_1_px == pytest.approx(ENTRY + 2.0 * STOP_DISTANCE)

    def test_structure_target_off_is_arithmetic(self):
        feats = _feats(range_pct=0.2, range_mid=105.0)
        plan = compute_target_plan(
            _stop_plan("LONG", "RANGE"), ENTRY, "LONG", feats, _cfg(structure_target=False)
        )
        assert plan is not None
        assert plan.target_basis == "arithmetic"

    def test_structural_level_inside_cost_floor_falls_back_to_arithmetic(self):
        # All structural levels are too close to clear min_net_r -> arithmetic.
        # range_mid=100.5 (=0.25R) cannot clear the 0.5 min_net_r after any cost.
        feats = _feats(range_pct=0.45, range_mid=100.5, range_key_upper=100.8, range_high=101.0)
        plan = compute_target_plan(_stop_plan("LONG", "TRENDING"), ENTRY, "LONG", feats, _cfg())
        assert plan is not None
        assert plan.target_basis == "arithmetic"
        assert plan.net_target_1_px > ENTRY

    def test_both_structural_and_arithmetic_fail_returns_none(self):
        # Enormous costs sink even the arithmetic floor -> None (no trade).
        cfg = _cfg(
            taker_fee_entry_bps=5000.0, taker_fee_exit_bps=5000.0,
            entry_slippage_bps=5000.0, exit_slippage_bps=5000.0,
        )
        feats = _feats(range_pct=0.2, range_mid=105.0, spread_bps=5000.0)
        plan = compute_target_plan(_stop_plan("LONG", "RANGE"), ENTRY, "LONG", feats, cfg)
        assert plan is None

    def test_structural_level_below_entry_on_long_ignored(self):
        # A structural level on the WRONG side (below entry for a LONG) must not be
        # picked; only the qualifying above-entry level counts.
        feats = _feats(range_pct=0.8, range_mid=95.0, range_key_upper=106.0, range_high=110.0)
        plan = compute_target_plan(_stop_plan("LONG", "TRENDING"), ENTRY, "LONG", feats, _cfg())
        assert plan is not None
        # range_mid=95 is below entry (wrong side); nearest valid above = 106.
        assert plan.net_target_1_px == pytest.approx(106.0)
        assert plan.target_basis == "structure"


# ── TP-split ladder builds off the new d1 ───────────────────────────────────


class TestStructuralTargetLadder:
    def test_ladder_uses_structural_d1(self):
        from exits.tp_split_policy import PRESET_40_40_20

        feats = _feats(range_pct=0.2, range_mid=105.0)
        tp = PRESET_40_40_20
        plan = compute_target_plan(
            _stop_plan("LONG", "RANGE"), ENTRY, "LONG", feats, _cfg(), tp_split=tp
        )
        assert plan is not None
        assert plan.target_basis == "structure"
        # rung 1 == net target 1 == structural 105.0; ladder steps off d1 = 5.0.
        assert plan.targets_px[0] == pytest.approx(105.0)
        d1 = 105.0 - ENTRY
        for k, px in enumerate(plan.targets_px, start=1):
            assert px == pytest.approx(ENTRY + k * d1)
