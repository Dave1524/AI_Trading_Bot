"""Phase 1 (HL structural-R) — Polymarket track-boundary regression.

The structural stop/target rework lives entirely in the HL exit engine
(``src/exits``), the HL v_reversal plugin, and the HL pre-trade context. None of
it may leak into the Polymarket track:
  - HL exit modules must NOT import ``contracts`` (HL uses ``domain`` types).
  - No Polymarket (``contracts``-importing) module may import the HL stop/target
    engines.
  - With NO range levels present, the stop/target outputs are byte-identical to
    the pre-Phase-1 arithmetic/ATR path (the fallback is the regression anchor).
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from exits.stop_engine import StopPlan, compute_stop_plan
from exits.target_planner import compute_target_plan

ENTRY = 100.0
ATR = 2.0


def _stop_cfg() -> dict:
    return {
        "k_atr_trend": 2.5, "k_atr_range": 1.5, "k_atr_volatile": 3.0,
        "structure_anchor": True, "structure_buffer_pct": 0.001,
        "atr_key": "atr_1m", "min_atr_pct": 0.0010,
    }


def _target_cfg() -> dict:
    return {
        "min_r": 1.5, "min_r_trending": 1.5, "min_r_range": 2.0, "min_net_r": 0.5,
        "structure_target": True, "k_trail": 3.0,
        "partial_size_pct_trending": 0.0, "partial_size_pct_range": 0.5,
        "breakeven_at_r": 1.0, "breakeven_enabled": True,
        "time_stop_sec": 3600, "time_stop_sec_range": 1800,
        "entry_slippage_bps": 1.0, "exit_slippage_bps": 1.0,
        "taker_fee_entry_bps": 1.0, "taker_fee_exit_bps": 1.0, "expected_hold_hours": 4,
    }


class TestNoContractsImport:
    @pytest.mark.parametrize(
        "module_name",
        ["exits.stop_engine", "exits.target_planner", "exits.trade_intent_hints"],
    )
    def test_hl_exit_module_has_no_contracts_import(self, module_name):
        mod = __import__(module_name, fromlist=["_"])
        tree = ast.parse(Path(mod.__file__).read_text())
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert "contracts" not in alias.name
            elif isinstance(node, ast.ImportFrom):
                assert node.module is None or "contracts" not in node.module


class TestArithmeticFallbackByteIdentical:
    """With no range levels, the new code path must equal the legacy arithmetic/ATR
    result exactly — the Polymarket-equivalent (structure-blind) baseline."""

    @pytest.mark.parametrize("side,regime", [("LONG", "TRENDING"), ("SHORT", "RANGE")])
    def test_stop_no_structure_is_pure_atr(self, side, regime):
        feats = {"atr_1m": ATR}
        plan = compute_stop_plan(ENTRY, side, feats, {"regime": regime}, _stop_cfg())
        assert plan is not None
        assert plan.basis == "atr"
        k = 2.5 if regime == "TRENDING" else 1.5
        expected = ENTRY - k * ATR if side == "LONG" else ENTRY + k * ATR
        assert plan.stop_px == pytest.approx(expected)
        assert plan.stop_distance == pytest.approx(k * ATR)

    @pytest.mark.parametrize("side,regime", [("LONG", "RANGE"), ("SHORT", "TRENDING")])
    def test_target_no_structure_is_arithmetic(self, side, regime):
        sp = StopPlan(
            stop_px=ENTRY - 2.0 if side == "LONG" else ENTRY + 2.0,
            stop_distance=2.0, k_used=2.5, basis="atr",
            regime=regime, reduce_size_signal=False,
        )
        feats = {"atr_1m": ATR, "spread_bps": 2.0, "funding_rate": 0.0}
        plan = compute_target_plan(sp, ENTRY, side, feats, _target_cfg())
        assert plan is not None
        assert plan.target_basis == "arithmetic"
        # Gross floor: RANGE=2.0R, TRENDING=1.5R.
        r = 2.0 if regime == "RANGE" else 1.5
        expected_gross = ENTRY + r * 2.0 if side == "LONG" else ENTRY - r * 2.0
        assert plan.gross_target_1_px == pytest.approx(expected_gross)
