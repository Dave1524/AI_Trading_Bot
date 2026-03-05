"""Tests: PR-U hypothesis cleanup — Wyckoff flag, tightened thresholds, length-4 guarantee."""

import pytest
from contracts import HypothesisEvaluatorInput, MarketState
from config.schema import HypothesisConfig
from hypotheses.evaluator import evaluate_hypotheses


# ---- Helpers ----

def _flat_series(n: int = 12, price: float = 0.50) -> list[tuple[float, float]]:
    """n bars at constant price — no active hypotheses expected."""
    return [(float(i), price) for i in range(n)]


def _make_input(
    price_series: list[tuple[float, float]],
    imbalance: float = 0.50,
    mid_price: float = 0.50,
    market_state: MarketState | None = MarketState.RANGE,
) -> HypothesisEvaluatorInput:
    return HypothesisEvaluatorInput(
        market_id="test_market",
        market_state=market_state,
        mid_price=mid_price,
        best_bid=mid_price - 0.005,
        best_ask=mid_price + 0.005,
        imbalance=imbalance,
        price_series=price_series,
    )


def _bos_series(break_bps: float, retest_ratio_target: float) -> list[tuple[float, float]]:
    """
    10-bar series for BOS: first 5 flat at 0.50, then break up and retrace.

    _break_and_retest with 10 bars: n=min(bos_min_bars*3, 10)=10, half=5.
    high_idx=5 (first bar of second half is the high), after_high=prices[5:].
    retest_ratio = (second_high - retest_low) / break_up = retest_ratio_target.
    """
    first_high = 0.50
    break_up = first_high * break_bps / 10_000.0
    second_high = first_high + break_up
    retest_low = second_high - retest_ratio_target * break_up
    second_half = [second_high, second_high, retest_low, retest_low, retest_low]
    return (
        [(float(i), 0.50) for i in range(5)]
        + [(float(i + 5), p) for i, p in enumerate(second_half)]
    )


# ---- Wyckoff flag tests ----

def test_wyckoff_disabled_by_default():
    """Default HypothesisConfig has wyckoff_enabled=False → spring and upthrust always inactive."""
    config = HypothesisConfig()  # wyckoff_enabled=False by default
    input_data = _make_input(_flat_series(12))
    results = evaluate_hypotheses(input_data, config)
    assert results[1].setup_id == "wyckoff_spring"
    assert results[1].active is False
    assert results[2].setup_id == "upthrust"
    assert results[2].active is False


def test_wyckoff_enabled_can_activate():
    """wyckoff_enabled=True with a clear spring pattern → at least one of spring/upthrust active."""
    config = HypothesisConfig(
        wyckoff_enabled=True,
        wyckoff_min_sweep_bps=5.0,
        wyckoff_min_reclaim_ratio=0.1,
        min_price_bars=10,
    )
    # Spring: sweep low at bar 5 (0.499), prior_low=0.51, later_high=0.515
    # sweep_depth_bps ≈ 215 bps, reclaim_ratio ≈ 0.31 — both above thresholds
    prices = [(float(i), p) for i, p in enumerate(
        [0.55, 0.54, 0.53, 0.52, 0.51, 0.499, 0.50, 0.505, 0.51, 0.515]
    )]
    input_data = _make_input(prices, mid_price=0.51)
    results = evaluate_hypotheses(input_data, config)
    assert len(results) == 4
    spring = next(r for r in results if r.setup_id == "wyckoff_spring")
    upthrust = next(r for r in results if r.setup_id == "upthrust")
    assert spring.active or upthrust.active


def test_always_returns_length_4_wyckoff_disabled():
    """evaluate_hypotheses always returns exactly 4 results when wyckoff_enabled=False."""
    config = HypothesisConfig()
    input_data = _make_input(_flat_series(12))
    results = evaluate_hypotheses(input_data, config)
    assert len(results) == 4


def test_always_returns_length_4_wyckoff_enabled():
    """evaluate_hypotheses always returns exactly 4 results when wyckoff_enabled=True."""
    config = HypothesisConfig(wyckoff_enabled=True)
    input_data = _make_input(_flat_series(12))
    results = evaluate_hypotheses(input_data, config)
    assert len(results) == 4


# ---- Odds-lag threshold tests ----

def test_odds_lag_below_new_threshold_inactive():
    """move_bps=15 < new threshold 30 → odds_lag inactive (was active under old 10 bps threshold)."""
    # price_series[-6]=0.50, price_series[-1]=0.50075 → move_bps = 15 bps
    prices = [(float(i), 0.50) for i in range(11)] + [(11.0, 0.50075)]
    config = HypothesisConfig(wyckoff_enabled=False, odds_lag_min_move_bps=30.0)
    input_data = _make_input(prices, imbalance=0.50)
    results = evaluate_hypotheses(input_data, config)
    assert results[0].setup_id == "odds_lag"
    assert results[0].active is False


def test_odds_lag_above_new_threshold_active():
    """move_bps=35 >= 30, imbalance=0.45 in [0.42, 0.58] → odds_lag active."""
    # price_series[-6]=0.50, price_series[-1]=0.50175 → move_bps = 35 bps
    prices = [(float(i), 0.50) for i in range(11)] + [(11.0, 0.50175)]
    config = HypothesisConfig(wyckoff_enabled=False, odds_lag_min_move_bps=30.0)
    input_data = _make_input(prices, imbalance=0.45)
    results = evaluate_hypotheses(input_data, config)
    assert results[0].setup_id == "odds_lag"
    assert results[0].active is True


# ---- BOS+retest threshold tests ----

def test_bos_below_new_threshold_inactive():
    """break_bps=40 < new threshold 60 → bos_retest inactive (was active under old 20 bps)."""
    prices = _bos_series(break_bps=40.0, retest_ratio_target=0.70)
    config = HypothesisConfig(wyckoff_enabled=False)
    input_data = _make_input(prices)
    results = evaluate_hypotheses(input_data, config)
    bos = next(r for r in results if r.setup_id == "bos_retest")
    assert bos.active is False


def test_bos_above_new_threshold_active():
    """break_bps=65 >= 60, retest_ratio≈0.70 >= 0.65 → bos_retest active."""
    prices = _bos_series(break_bps=65.0, retest_ratio_target=0.70)
    config = HypothesisConfig(wyckoff_enabled=False)
    input_data = _make_input(prices)
    results = evaluate_hypotheses(input_data, config)
    bos = next(r for r in results if r.setup_id == "bos_retest")
    assert bos.active is True


def test_bos_low_retest_ratio_inactive():
    """break_bps=65 >= 60, retest_ratio=0.60 < new min 0.65 → bos_retest inactive."""
    prices = _bos_series(break_bps=65.0, retest_ratio_target=0.60)
    config = HypothesisConfig(wyckoff_enabled=False)
    input_data = _make_input(prices)
    results = evaluate_hypotheses(input_data, config)
    bos = next(r for r in results if r.setup_id == "bos_retest")
    assert bos.active is False
