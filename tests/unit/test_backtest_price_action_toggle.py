"""Price-action microstructure-gate toggle (backtest harness Phase 1, test plan #3).

Live default (flag absent) must be byte-identical to today: a None l2_imbalance
blocks the entry. Price-action mode (gates off) emits on price action alone.
"""

from __future__ import annotations

import pytest

from domain.types import Side
from strategy.trend import TrendContinuationStrategy


def _trend_features(*, imbalance: float | None) -> dict:
    """A snapshot that passes trend regime + EMA-cross LONG; imbalance varies."""
    return {
        "adx_1m": 30.0,            # > adx_trend_min (25) → is_trend
        "ema9_5m": 101.0,
        "ema21_5m": 100.0,         # ema9 > ema21 → LONG candidate
        "l2_imbalance": imbalance,
        "spread_bps": None,
        "oracle_px": None,
        "atr_1m": None,
        "symbol": "BTC",
        "updated_ts_ms": 1_000,
    }


def test_gates_off_emits_on_price_action_with_none_imbalance() -> None:
    strat = TrendContinuationStrategy({"require_microstructure_gates": False})
    signal = strat.on_bar(_trend_features(imbalance=None))
    assert signal is not None
    assert signal.side == Side.LONG


def test_gates_on_blocks_on_none_imbalance() -> None:
    strat = TrendContinuationStrategy({"require_microstructure_gates": True})
    assert strat.on_bar(_trend_features(imbalance=None)) is None


def test_live_default_flag_absent_equals_gates_on() -> None:
    """Regression: flag absent === current live behaviour (None imbalance blocks)."""
    default = TrendContinuationStrategy({})
    gates_on = TrendContinuationStrategy({"require_microstructure_gates": True})
    features = _trend_features(imbalance=None)
    assert default.on_bar(features) is None
    assert gates_on.on_bar(features) is None


def test_gates_on_still_confirms_with_real_imbalance() -> None:
    """Live path with a confirming imbalance still emits (no behaviour change)."""
    strat = TrendContinuationStrategy({})
    signal = strat.on_bar(_trend_features(imbalance=0.5))
    assert signal is not None
    assert signal.side == Side.LONG


def test_gates_on_blocks_non_confirming_imbalance() -> None:
    """LONG candidate with negative imbalance is rejected (byte-identical gate)."""
    strat = TrendContinuationStrategy({})
    assert strat.on_bar(_trend_features(imbalance=-0.5)) is None
