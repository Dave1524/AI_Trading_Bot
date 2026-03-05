"""Unit tests for STRAT-001: hypothesis contracts, evaluator, determinism, boundaries (Phase 2 gate 1)."""

import pytest
from contracts import (
    MarketState,
    SETUP_IDS,
    SETUP_REGISTRY,
    is_valid_setup_id,
    Hypothesis,
    HypothesisResult,
    ValidationRecord,
    HypothesisEvaluatorInput,
    should_drop_hypothesis,
    VALIDATION_MIN_SAMPLE_SIZE,
    HYPOTHESIS_ODDS_LAG,
    HYPOTHESIS_BOS_RETEST,
)
from config.schema import HypothesisConfig, GlobalConfig
from hypotheses import evaluate_hypotheses
from hypotheses.odds_lag import evaluate_odds_lag
from hypotheses.wyckoff import evaluate_wyckoff_spring, evaluate_wyckoff_upthrust
from hypotheses.bos_retest import evaluate_bos_retest


# ---- Price series helpers (oldest first) ----
def _price_series_flat(n: int, price: float = 100.0, start_ts: float = 1000.0):
    return [(start_ts + i, price) for i in range(n)]


def _price_series_with_move(n: int, start: float, end: float, start_ts: float = 1000.0):
    """Linear move from start to end over n points."""
    return [(start_ts + i, start + (end - start) * i / max(1, n - 1)) for i in range(n)]


class TestSetupRegistry:
    def test_setup_ids_in_registry(self):
        for sid in SETUP_IDS:
            assert sid in SETUP_REGISTRY
            assert is_valid_setup_id(sid)

    def test_odds_lag_in_registry(self):
        assert "odds_lag" in SETUP_REGISTRY
        assert is_valid_setup_id("odds_lag")

    def test_invalid_setup_id(self):
        assert not is_valid_setup_id("unknown")
        assert not is_valid_setup_id("")


class TestValidationRecord:
    def test_should_drop_negative_net_ev_over_sample(self):
        r = ValidationRecord(
            hypothesis_id="odds_lag",
            backtest_run_id="run1",
            paper_trade_window="w1",
            win_rate=0.48,
            expected_edge_bps=20.0,
            expected_cost_bps=50.0,
            net_ev_bps=-30.0,
            sample_size=500,
        )
        assert should_drop_hypothesis(r) is True

    def test_should_not_drop_positive_net_ev(self):
        r = ValidationRecord(
            hypothesis_id="odds_lag",
            backtest_run_id="run1",
            paper_trade_window="w1",
            win_rate=0.55,
            expected_edge_bps=80.0,
            expected_cost_bps=40.0,
            net_ev_bps=40.0,
            sample_size=500,
        )
        assert should_drop_hypothesis(r) is False

    def test_should_not_drop_below_min_sample(self):
        r = ValidationRecord(
            hypothesis_id="odds_lag",
            backtest_run_id="run1",
            paper_trade_window="w1",
            win_rate=0.45,
            expected_edge_bps=10.0,
            expected_cost_bps=60.0,
            net_ev_bps=-50.0,
            sample_size=400,
        )
        assert should_drop_hypothesis(r) is False
        assert r.sample_size < VALIDATION_MIN_SAMPLE_SIZE


class TestHypothesisEvaluatorInput:
    def test_input_creation(self):
        inp = HypothesisEvaluatorInput(
            market_id="m1",
            market_state=MarketState.RANGE,
            mid_price=0.5,
            best_bid=0.48,
            best_ask=0.52,
            imbalance=0.5,
            price_series=[(1000.0, 100.0), (1001.0, 101.0)],
        )
        assert inp.market_id == "m1"
        assert inp.market_state == MarketState.RANGE
        assert len(inp.price_series) == 2
        assert inp.liquidity_snapshot is None


class TestEvaluatorMarketStateNone:
    """AC-05: market_state undefined -> no hypothesis activates."""

    def test_all_inactive_when_market_state_none(self):
        inp = HypothesisEvaluatorInput(
            market_id="m1",
            market_state=None,
            mid_price=0.5,
            best_bid=0.48,
            best_ask=0.52,
            imbalance=0.5,
            price_series=_price_series_with_move(20, 100.0, 102.0),
        )
        results = evaluate_hypotheses(inp)
        assert len(results) == 4
        for r in results:
            assert r.active is False

    def test_every_result_has_setup_id_in_registry(self):
        inp = HypothesisEvaluatorInput(
            market_id="m1",
            market_state=MarketState.RANGE,
            mid_price=0.5,
            best_bid=0.48,
            best_ask=0.52,
            imbalance=0.5,
            price_series=_price_series_flat(15),
        )
        results = evaluate_hypotheses(inp)
        for r in results:
            assert r.setup_id in SETUP_REGISTRY, f"setup_id {r.setup_id!r} not in registry"


class TestDeterminism:
    """NFR-01: same inputs -> same feature vector and active/inactive."""

    def test_same_input_same_output_twice(self):
        inp = HypothesisEvaluatorInput(
            market_id="m1",
            market_state=MarketState.RANGE,
            mid_price=100.0,
            best_bid=99.0,
            best_ask=101.0,
            imbalance=0.5,
            price_series=_price_series_with_move(15, 100.0, 101.5),
        )
        r1 = evaluate_hypotheses(inp)
        r2 = evaluate_hypotheses(inp)
        assert len(r1) == len(r2)
        for a, b in zip(r1, r2):
            assert a.hypothesis_id == b.hypothesis_id
            assert a.active == b.active
            assert a.features == b.features
            assert a.setup_id == b.setup_id


class TestOddsLag:
    def test_feature_computation_same_input_same_features(self):
        config = HypothesisConfig()
        price_series = _price_series_with_move(15, 100.0, 101.2)
        r1 = evaluate_odds_lag(100.0, 0.5, price_series, config, 10)
        r2 = evaluate_odds_lag(100.0, 0.5, price_series, config, 10)
        assert r1.features == r2.features
        assert "recent_move_bps" in r1.features
        assert "book_imbalance" in r1.features

    def test_active_when_move_and_imbalance_in_range(self):
        config = HypothesisConfig(
            odds_lag_min_move_bps=10.0,
            odds_lag_imbalance_min=0.35,
            odds_lag_imbalance_max=0.65,
        )
        # Move from 100 to 101.5 over 10 bars ~ 150 bps
        price_series = _price_series_with_move(15, 100.0, 101.5)
        r = evaluate_odds_lag(100.0, 0.5, price_series, config, 10)
        assert r.active is True
        assert abs(r.features["recent_move_bps"]) >= 10.0

    def test_inactive_when_imbalance_below_min(self):
        config = HypothesisConfig(
            odds_lag_min_move_bps=10.0,
            odds_lag_imbalance_min=0.35,
            odds_lag_imbalance_max=0.65,
        )
        price_series = _price_series_with_move(15, 100.0, 101.5)
        r = evaluate_odds_lag(100.0, 0.2, price_series, config, 10)
        assert r.active is False

    def test_inactive_insufficient_bars(self):
        config = HypothesisConfig()
        price_series = _price_series_with_move(5, 100.0, 102.0)
        r = evaluate_odds_lag(100.0, 0.5, price_series, config, min_bars=10)
        assert r.active is False


class TestWyckoff:
    def test_spring_feature_vector_deterministic(self):
        config = HypothesisConfig()
        # Down then up (sweep low then reclaim)
        prices = [(1000 + i, 100.0 - i * 0.5) for i in range(8)]
        prices += [(1008 + i, 96.0 + i * 1.0) for i in range(7)]
        r1 = evaluate_wyckoff_spring(prices, config, 5)
        r2 = evaluate_wyckoff_spring(prices, config, 5)
        assert r1.features == r2.features
        assert "sweep_depth_bps" in r1.features
        assert "reclaim_ratio" in r1.features

    def test_boundary_at_exact_threshold(self):
        config = HypothesisConfig(
            wyckoff_min_sweep_bps=15.0,
            wyckoff_min_reclaim_ratio=0.5,
            wyckoff_min_bars=5,
        )
        # Minimal series that barely meets threshold
        prices = [(1000 + i, 100.0) for i in range(3)]
        prices += [(1003, 98.5)]  # sweep ~150 bps below 100
        prices += [(1004 + i, 99.0 + i * 0.5) for i in range(5)]
        r = evaluate_wyckoff_spring(prices, config, 5)
        assert "sweep_depth_bps" in r.features
        assert "reclaim_ratio" in r.features


class TestBosRetest:
    def test_feature_vector_deterministic(self):
        config = HypothesisConfig()
        # First half range, second half break up
        prices = [(1000 + i, 100.0 + (i % 3) * 0.2) for i in range(6)]
        prices += [(1006 + i, 101.0 + i * 0.5) for i in range(6)]
        r1 = evaluate_bos_retest(prices, config, 5)
        r2 = evaluate_bos_retest(prices, config, 5)
        assert r1.features == r2.features
        assert "break_magnitude_bps" in r1.features
        assert "retest_ratio" in r1.features

    def test_inactive_insufficient_bars(self):
        config = HypothesisConfig()
        prices = _price_series_flat(5)
        r = evaluate_bos_retest(prices, config, min_bars=10)
        assert r.active is False


class TestConfigHypotheses:
    def test_default_config_has_hypotheses(self, default_config):
        assert hasattr(default_config, "hypotheses")
        assert isinstance(default_config.hypotheses, HypothesisConfig)
        assert default_config.hypotheses.odds_lag_min_move_bps == 30.0
        assert default_config.hypotheses.min_price_bars == 10
