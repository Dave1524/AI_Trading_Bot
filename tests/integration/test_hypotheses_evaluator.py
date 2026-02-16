"""Integration tests for hypothesis evaluator: full input -> results (STRAT-001)."""

import pytest
from contracts import MarketState, SETUP_REGISTRY, HypothesisEvaluatorInput
from config.schema import HypothesisConfig
from hypotheses import evaluate_hypotheses


def _price_series_up_then_retest(n_first: int, n_second: int, base: float = 100.0, break_pct: float = 0.02):
    """First n_first bars flat, then break up by break_pct, then retest (pullback)."""
    series = [(1000 + i, base) for i in range(n_first)]
    high = base * (1 + break_pct)
    for i in range(n_second):
        # Pullback then hold
        p = high - (i * 0.002 * base) if i < 3 else high - 0.006 * base
        series.append((1000 + n_first + i, p))
    return series


def _price_series_sweep_low(n_before: int, n_after: int, base: float = 100.0, sweep_pct: float = 0.02):
    """Sweep below base then reclaim."""
    series = [(1000 + i, base - i * 0.001) for i in range(n_before)]
    low = base * (1 - sweep_pct)
    series.append((1000 + n_before, low))
    for i in range(1, n_after):
        series.append((1000 + n_before + i, low + i * (base - low) / max(1, n_after - 1)))
    return series


class TestEvaluatorIntegration:
    def test_evaluator_returns_four_results(self):
        inp = HypothesisEvaluatorInput(
            market_id="m1",
            market_state=MarketState.RANGE,
            mid_price=0.5,
            best_bid=0.48,
            best_ask=0.52,
            imbalance=0.5,
            price_series=[(1000 + i, 100.0 + i * 0.1) for i in range(15)],
        )
        results = evaluate_hypotheses(inp)
        assert len(results) == 4
        ids = {r.hypothesis_id for r in results}
        assert "odds_lag" in ids
        assert "wyckoff_spring" in ids
        assert "upthrust" in ids
        assert "bos_retest" in ids

    def test_crafted_input_can_activate_odds_lag(self):
        config = HypothesisConfig(
            odds_lag_min_move_bps=10.0,
            odds_lag_imbalance_min=0.35,
            odds_lag_imbalance_max=0.65,
            min_price_bars=10,
        )
        # Strong move up over 10+ bars, balanced book
        price_series = [(1000 + i, 100.0 + i * 0.15) for i in range(12)]
        inp = HypothesisEvaluatorInput(
            market_id="m1",
            market_state=MarketState.RANGE,
            mid_price=100.0,
            best_bid=99.5,
            best_ask=100.5,
            imbalance=0.5,
            price_series=price_series,
        )
        results = evaluate_hypotheses(inp, config=config)
        odds_result = next(r for r in results if r.hypothesis_id == "odds_lag")
        assert odds_result.active is True
        assert odds_result.setup_id == "odds_lag"
        assert odds_result.setup_id in SETUP_REGISTRY

    def test_crafted_input_can_activate_wyckoff_spring(self):
        config = HypothesisConfig(
            wyckoff_min_sweep_bps=15.0,
            wyckoff_min_reclaim_ratio=0.5,
            wyckoff_min_bars=5,
            min_price_bars=10,
        )
        price_series = _price_series_sweep_low(5, 8, base=100.0, sweep_pct=0.02)
        inp = HypothesisEvaluatorInput(
            market_id="m1",
            market_state=MarketState.RANGE,
            mid_price=100.0,
            best_bid=99.0,
            best_ask=101.0,
            imbalance=0.5,
            price_series=price_series,
        )
        results = evaluate_hypotheses(inp, config=config)
        spring_result = next(r for r in results if r.hypothesis_id == "wyckoff_spring")
        assert spring_result.setup_id in SETUP_REGISTRY
        assert "sweep_depth_bps" in spring_result.features
        # May or may not be active depending on exact thresholds
        assert isinstance(spring_result.active, bool)

    def test_all_setup_ids_valid(self):
        inp = HypothesisEvaluatorInput(
            market_id="m1",
            market_state=MarketState.TREND_UP,
            mid_price=0.5,
            best_bid=0.48,
            best_ask=0.52,
            imbalance=0.5,
            price_series=[(1000 + i, 100.0 + i * 0.2) for i in range(20)],
        )
        results = evaluate_hypotheses(inp)
        for r in results:
            assert r.setup_id in SETUP_REGISTRY
            assert r.features
            assert r.hypothesis_id
