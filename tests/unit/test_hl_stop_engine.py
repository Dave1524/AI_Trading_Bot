"""Unit tests for the ATR + structure stop engine (SPEC-009 S3, S3.1).

Pure synthetic dicts — no Redis, no I/O, no live clock.
"""

from __future__ import annotations

import ast
from pathlib import Path
from typing import Any

import pytest

from exits.stop_engine import StopPlan, compute_stop_plan, min_stop_distance
from pre_trade.context import build_context_from_signal
from pre_trade.framework_gate import completeness_count

ENTRY = 100.0
ATR = 2.0


def _cfg(**overrides: Any) -> dict[str, Any]:
    base = {
        "k_atr_trend": 2.5,
        "k_atr_range": 1.5,
        "k_atr_volatile": 3.0,
        "structure_buffer_pct": 0.001,
        "atr_key": "atr_1m",
    }
    base.update(overrides)
    return base


def _regime(token: str) -> dict[str, Any]:
    return {
        "regime": token,
        "adx": 25.0,
        "atr_pct": 1.0,
        "atr_percentile": 0.5,
        "confidence": 0.8,
        "symbol": "BTC",
        "ts_ms": 1700000000000,
    }


class TestComputeStopPlan:
    def test_long_atr_stop_basic(self):
        plan = compute_stop_plan(ENTRY, "LONG", {"atr_1m": ATR}, _regime("TRENDING"), _cfg())
        assert plan is not None
        assert plan.stop_px == pytest.approx(ENTRY - 2.5 * ATR)  # 95.0
        assert plan.basis == "atr"
        assert plan.k_used == 2.5

    def test_short_atr_stop_basic(self):
        plan = compute_stop_plan(ENTRY, "SHORT", {"atr_1m": ATR}, _regime("RANGE"), _cfg())
        assert plan is not None
        assert plan.stop_px == pytest.approx(ENTRY + 1.5 * ATR)  # 103.0
        assert plan.basis == "atr"
        assert plan.k_used == 1.5

    def test_volatile_regime_widens_k(self):
        plan = compute_stop_plan(ENTRY, "LONG", {"atr_1m": ATR}, _regime("VOLATILE"), _cfg())
        assert plan is not None
        assert plan.k_used == 3.0
        assert plan.reduce_size_signal is True

    def test_trending_regime_widens_k(self):
        plan = compute_stop_plan(ENTRY, "LONG", {"atr_1m": ATR}, _regime("TRENDING"), _cfg())
        assert plan is not None
        assert plan.k_used == 2.5
        assert plan.reduce_size_signal is False

    def test_range_regime_tightens_k(self):
        plan = compute_stop_plan(ENTRY, "LONG", {"atr_1m": ATR}, _regime("RANGE"), _cfg())
        assert plan is not None
        assert plan.k_used == 1.5
        assert plan.reduce_size_signal is False

    def test_unknown_regime_fallback(self):
        plan = compute_stop_plan(ENTRY, "LONG", {"atr_1m": ATR}, None, _cfg())
        assert plan is not None
        assert plan.k_used == 1.5  # conservative range fallback
        assert plan.regime == "unknown"
        assert plan.reduce_size_signal is False

    def test_atr_warmup_returns_none(self):
        assert compute_stop_plan(ENTRY, "LONG", {"atr_1m": None}, _regime("TRENDING"), _cfg()) is None

    def test_atr_zero_returns_none(self):
        assert compute_stop_plan(ENTRY, "LONG", {"atr_1m": 0.0}, _regime("TRENDING"), _cfg()) is None

    def test_atr_missing_key_returns_none(self):
        assert compute_stop_plan(ENTRY, "LONG", {}, _regime("TRENDING"), _cfg()) is None

    def test_entry_px_zero_returns_none(self):
        assert compute_stop_plan(0.0, "LONG", {"atr_1m": ATR}, _regime("TRENDING"), _cfg()) is None

    def test_entry_px_negative_returns_none(self):
        assert compute_stop_plan(-1.0, "LONG", {"atr_1m": ATR}, _regime("TRENDING"), _cfg()) is None

    def test_structure_tighter_than_atr_keeps_atr(self):
        # Phase 1 (HL structural-R): Level-2 takes structure ONLY when WIDER than ATR.
        # LONG entry=100, atr=2, k=2.5 -> atr stop dist=5.0, atr stop=95.0.
        # range_key_lower=98 (support 2 below entry, INSIDE the 5-wide band) is TIGHTER
        # -> ignored (a tighter stop would size the position larger). ATR stands.
        feats = {"atr_1m": ATR, "range_key_lower": 98.0}
        plan = compute_stop_plan(ENTRY, "LONG", feats, _regime("TRENDING"), _cfg())
        assert plan is not None
        assert plan.basis == "atr"
        assert plan.stop_px == pytest.approx(ENTRY - 2.5 * ATR)  # 95.0 ATR stop retained

    def test_structure_wider_than_atr_uses_structure(self):
        # range_key_lower=90 (10 below entry, OUTSIDE the 5-wide band) is WIDER ->
        # Level-2 structure: stop a buffer BELOW 90 (90*(1-0.001)=89.91).
        feats = {"atr_1m": ATR, "range_key_lower": 90.0}
        plan = compute_stop_plan(ENTRY, "LONG", feats, _regime("TRENDING"), _cfg())
        assert plan is not None
        assert plan.basis == "structure"
        assert plan.stop_px == pytest.approx(90.0 * (1 - 0.001))  # 89.91 — beyond the level
        assert plan.stop_distance > 2.5 * ATR  # wider than the bare ATR stop

    def test_no_range_levels_is_atr_basis(self):
        for token in ("TRENDING", "RANGE", "VOLATILE"):
            plan = compute_stop_plan(
                ENTRY, "LONG", {"atr_1m": ATR}, _regime(token), _cfg()
            )
            assert plan is not None
            assert plan.basis == "atr"

    @pytest.mark.parametrize(
        "side,token,feats",
        [
            ("LONG", "TRENDING", {"atr_1m": ATR}),
            ("SHORT", "RANGE", {"atr_1m": ATR}),
            ("LONG", "VOLATILE", {"atr_1m": ATR, "range_key_lower": 90.0}),
            ("SHORT", "TRENDING", {"atr_1m": ATR, "range_key_upper": 112.0}),
        ],
    )
    def test_stop_distance_positive(self, side, token, feats):
        plan = compute_stop_plan(ENTRY, side, feats, _regime(token), _cfg())
        assert plan is not None
        assert plan.stop_distance > 0

    @pytest.mark.parametrize("token", ["TRENDING", "RANGE", "VOLATILE"])
    def test_stop_px_below_entry_for_long(self, token):
        plan = compute_stop_plan(ENTRY, "LONG", {"atr_1m": ATR}, _regime(token), _cfg())
        assert plan is not None
        assert plan.stop_px < ENTRY
        # Level-2 structure variant (wider) stays below entry too
        struct = compute_stop_plan(
            ENTRY, "LONG", {"atr_1m": ATR, "range_key_lower": 88.0}, _regime(token), _cfg()
        )
        assert struct is not None
        assert struct.stop_px < ENTRY

    @pytest.mark.parametrize("token", ["TRENDING", "RANGE", "VOLATILE"])
    def test_stop_px_above_entry_for_short(self, token):
        plan = compute_stop_plan(ENTRY, "SHORT", {"atr_1m": ATR}, _regime(token), _cfg())
        assert plan is not None
        assert plan.stop_px > ENTRY
        struct = compute_stop_plan(
            ENTRY, "SHORT", {"atr_1m": ATR, "range_key_upper": 112.0}, _regime(token), _cfg()
        )
        assert struct is not None
        assert struct.stop_px > ENTRY

    def test_custom_k_config_override(self):
        plan = compute_stop_plan(
            ENTRY, "LONG", {"atr_1m": ATR}, _regime("TRENDING"), _cfg(k_atr_trend=4.0)
        )
        assert plan is not None
        assert plan.k_used == 4.0
        assert plan.stop_px == pytest.approx(ENTRY - 4.0 * ATR)  # 92.0

    def test_custom_atr_key_5m(self):
        feats = {"atr_5m": 3.0}  # no atr_1m present
        plan = compute_stop_plan(
            ENTRY, "LONG", feats, _regime("TRENDING"), _cfg(atr_key="atr_5m")
        )
        assert plan is not None
        assert plan.stop_px == pytest.approx(ENTRY - 2.5 * 3.0)  # 92.5

    def test_returns_stopplan_type(self):
        plan = compute_stop_plan(ENTRY, "LONG", {"atr_1m": ATR}, _regime("TRENDING"), _cfg())
        assert isinstance(plan, StopPlan)


class TestMinAtrFloor:
    """Bug 3: a warmup/too-fine ATR must not place the stop inside the noise band."""

    def test_warmup_atr_floored_to_min_pct(self):
        # entry 1640, atr 0.18, k_trend 2.5 -> k*atr = 0.45 pt (~0.028%, inside spread).
        # Floor at min_atr_pct (default 0.0010): 1640 * 0.0010 = 1.64 pt.
        plan = compute_stop_plan(1640.0, "LONG", {"atr_1m": 0.18}, _regime("TRENDING"), _cfg())
        assert plan is not None
        assert plan.stop_distance == pytest.approx(1.64)
        assert plan.stop_px == pytest.approx(1640.0 - 1.64)

    def test_normal_atr_above_floor_unchanged(self):
        # entry 100, atr 2, k 2.5 -> 5.0 pt >> floor (0.10) -> floor inert.
        plan = compute_stop_plan(ENTRY, "LONG", {"atr_1m": ATR}, _regime("TRENDING"), _cfg())
        assert plan is not None
        assert plan.stop_distance == pytest.approx(2.5 * ATR)

    def test_floor_does_not_resurrect_zero_atr(self):
        assert compute_stop_plan(1640.0, "LONG", {"atr_1m": 0.0}, _regime("TRENDING"), _cfg()) is None

    def test_floor_does_not_resurrect_none_atr(self):
        assert compute_stop_plan(1640.0, "LONG", {"atr_1m": None}, _regime("TRENDING"), _cfg()) is None

    def test_floored_long_stop_below_entry(self):
        plan = compute_stop_plan(1640.0, "LONG", {"atr_1m": 0.18}, _regime("TRENDING"), _cfg())
        assert plan is not None
        assert plan.stop_px < 1640.0

    def test_floored_short_stop_above_entry(self):
        plan = compute_stop_plan(1640.0, "SHORT", {"atr_1m": 0.18}, _regime("RANGE"), _cfg())
        assert plan is not None
        assert plan.stop_px > 1640.0
        assert plan.stop_distance == pytest.approx(1.64)

    def test_custom_min_atr_pct_raises_floor(self):
        # 50 bps floor: 1640 * 0.005 = 8.2 pt; k*atr (0.45) floored up to 8.2.
        plan = compute_stop_plan(
            1640.0, "LONG", {"atr_1m": 0.18}, _regime("TRENDING"), _cfg(min_atr_pct=0.005)
        )
        assert plan is not None
        assert plan.stop_distance == pytest.approx(8.2)


class TestCostFloor:
    """Cost floor: no stop tighter than min_stop_cost_mult × round-trip cost."""

    def test_cost_floor_disabled_by_default(self):
        # No min_stop_cost_mult key → bare min_atr_pct floor (back-compat / live golden).
        assert min_stop_distance(100.0, _cfg()) == pytest.approx(100.0 * 0.0010)

    def test_cost_floor_zero_mult_disabled(self):
        cfg = _cfg(min_stop_cost_mult=0.0, edge_vs_cost_round_trip_bps=12.0)
        assert min_stop_distance(100.0, cfg) == pytest.approx(100.0 * 0.0010)

    def test_cost_floor_dominates_when_wider(self):
        # 3.0 × 12 bps = 36 bps = 0.36 pt; min_atr_pct 10 bps = 0.10 pt → cost wins.
        cfg = _cfg(min_stop_cost_mult=3.0, edge_vs_cost_round_trip_bps=12.0)
        assert min_stop_distance(100.0, cfg) == pytest.approx(0.36)

    def test_min_atr_pct_dominates_when_wider(self):
        # min_atr_pct 50 bps (0.50) > cost floor 36 bps (0.36) → min_atr_pct wins.
        cfg = _cfg(
            min_stop_cost_mult=3.0, edge_vs_cost_round_trip_bps=12.0, min_atr_pct=0.005
        )
        assert min_stop_distance(100.0, cfg) == pytest.approx(0.50)

    def test_cost_floor_widens_atr_stop(self):
        # entry 1640, atr 0.18, k 2.5 → k*atr = 0.45 pt. min_atr_pct floor = 1.64 pt.
        # Cost floor 3 × 12 bps = 36 bps = 5.904 pt → dominates both.
        cfg = _cfg(min_stop_cost_mult=3.0, edge_vs_cost_round_trip_bps=12.0)
        plan = compute_stop_plan(1640.0, "LONG", {"atr_1m": 0.18}, _regime("TRENDING"), cfg)
        assert plan is not None
        assert plan.stop_distance == pytest.approx(1640.0 * 0.0036)  # 5.904


class TestIntervalResolution:
    """Interval overlay: 1m/absent is a pure no-op; a 1d override widens floors/k."""

    def _interval_cfg(self, interval: str, **overrides: Any) -> dict[str, Any]:
        return _cfg(
            bar_interval=interval,
            stop_params_by_interval={
                "1d": {"min_atr_pct": 0.01, "k_atr_trend": 3.5},
            },
            **overrides,
        )

    def test_1m_interval_is_no_op(self):
        cfg = self._interval_cfg("1m")
        assert min_stop_distance(100.0, cfg) == pytest.approx(100.0 * 0.0010)
        plan = compute_stop_plan(ENTRY, "LONG", {"atr_1m": ATR}, _regime("TRENDING"), cfg)
        assert plan is not None
        assert plan.k_used == 2.5  # flat k_atr_trend, not the 1d override

    def test_absent_interval_is_no_op(self):
        # No bar_interval key at all → flat keys.
        cfg = _cfg(stop_params_by_interval={"1d": {"min_atr_pct": 0.01}})
        assert min_stop_distance(100.0, cfg) == pytest.approx(100.0 * 0.0010)

    def test_1d_override_widens_floor_and_k(self):
        cfg = self._interval_cfg("1d")
        # min_atr_pct override 0.01 → 1.0 pt floor at entry 100.
        assert min_stop_distance(100.0, cfg) == pytest.approx(1.0)
        plan = compute_stop_plan(ENTRY, "LONG", {"atr_1m": ATR}, _regime("TRENDING"), cfg)
        assert plan is not None
        assert plan.k_used == 3.5  # the 1d k override applied

    def test_missing_interval_entry_falls_back(self):
        # bar_interval points at an interval with no override entry → flat keys.
        cfg = self._interval_cfg("4h")
        assert min_stop_distance(100.0, cfg) == pytest.approx(100.0 * 0.0010)


class TestLiveGoldenPlan:
    """A live-shape config (1m, no cost floor, no overlay) is byte-identical."""

    def test_live_plan_unchanged(self):
        # Mirrors the pre-change behavior exactly: k_atr_trend stop, floor inert.
        plan = compute_stop_plan(ENTRY, "LONG", {"atr_1m": ATR}, _regime("TRENDING"), _cfg())
        assert plan == StopPlan(
            stop_px=pytest.approx(ENTRY - 2.5 * ATR),
            stop_distance=pytest.approx(2.5 * ATR),
            k_used=2.5,
            basis="atr",
            regime="TRENDING",
            reduce_size_signal=False,
        )


class TestBuildContextWithStop:
    def _plan(self) -> StopPlan:
        plan = compute_stop_plan(ENTRY, "LONG", {"atr_1m": ATR}, _regime("TRENDING"), _cfg())
        assert plan is not None
        return plan

    def test_populates_stop_loss(self):
        plan = self._plan()
        ctx = build_context_from_signal(
            "BTC", "setup_x", "LONG", 0.7, 1700000000000,
            features={"oracle_px": ENTRY}, stop_plan=plan,
        )
        assert ctx.stop_loss == plan.stop_px
        assert ctx.stop_loss > 0

    def test_populates_invalidation_price(self):
        plan = self._plan()
        ctx = build_context_from_signal(
            "BTC", "setup_x", "LONG", 0.7, 1700000000000,
            features={"oracle_px": ENTRY}, stop_plan=plan,
        )
        assert ctx.exit_rules.invalidation_price == plan.stop_px

    def test_returns_none_plan_on_warmup(self):
        plan = compute_stop_plan(ENTRY, "LONG", {"atr_1m": None}, _regime("TRENDING"), _cfg())
        assert plan is None
        ctx = build_context_from_signal(
            "BTC", "setup_x", "LONG", 0.7, 1700000000000,
            features={"oracle_px": ENTRY}, stop_plan=plan,
        )
        assert ctx.stop_loss == 0.0  # Phase-1 placeholder unchanged

    def test_no_stop_plan_is_backward_compatible(self):
        ctx = build_context_from_signal(
            "BTC", "setup_x", "LONG", 0.7, 1700000000000, features={"oracle_px": ENTRY}
        )
        assert ctx.stop_loss == 0.0
        assert ctx.exit_rules.invalidation_price == 0.0

    def test_completeness_increases(self):
        feats = {"oracle_px": ENTRY}
        baseline = build_context_from_signal(
            "BTC", "setup_x", "LONG", 0.7, 1700000000000, features=feats
        )
        with_stop = build_context_from_signal(
            "BTC", "setup_x", "LONG", 0.7, 1700000000000, features=feats, stop_plan=self._plan()
        )
        assert completeness_count(with_stop) >= completeness_count(baseline) + 2

    def test_no_contracts_import(self):
        import exits.stop_engine as mod

        tree = ast.parse(Path(mod.__file__).read_text())
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert "contracts" not in alias.name
            elif isinstance(node, ast.ImportFrom):
                assert node.module is None or "contracts" not in node.module
