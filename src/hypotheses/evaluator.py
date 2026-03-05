"""Hypothesis evaluator: entry point for STRAT-001 (AC-05, AC-06)."""

from contracts import (
    HypothesisEvaluatorInput,
    HypothesisResult,
    SETUP_REGISTRY,
    HYPOTHESIS_ODDS_LAG,
    HYPOTHESIS_WYCKOFF_SPRING,
    HYPOTHESIS_WYCKOFF_UPTHRUST,
    HYPOTHESIS_BOS_RETEST,
)
from config.schema import HypothesisConfig, GlobalConfig

from . import odds_lag
from . import wyckoff
from . import bos_retest


def evaluate_hypotheses(
    input_data: HypothesisEvaluatorInput,
    config: HypothesisConfig | None = None,
) -> list[HypothesisResult]:
    """
    Evaluate all MVP hypotheses. Deterministic: same inputs -> same outputs (NFR-01).

    If market_state is None, all hypotheses are inactive (AC-05).
    Every result has setup_id in registry (AC-06).
    """
    if config is None:
        config = HypothesisConfig()
    min_bars = config.min_price_bars
    price_series = input_data.price_series

    if input_data.market_state is None:
        # AC-05: no hypothesis activates when market_state undefined
        return [
            HypothesisResult(HYPOTHESIS_ODDS_LAG, False, {"recent_move_bps": 0.0, "book_imbalance": input_data.imbalance}, "odds_lag"),
            HypothesisResult(HYPOTHESIS_WYCKOFF_SPRING, False, {"sweep_depth_bps": 0.0, "reclaim_ratio": 0.0, "bar_count": 0.0}, "wyckoff_spring"),
            HypothesisResult(HYPOTHESIS_WYCKOFF_UPTHRUST, False, {"sweep_depth_bps": 0.0, "reclaim_ratio": 0.0, "bar_count": 0.0}, "upthrust"),
            HypothesisResult(HYPOTHESIS_BOS_RETEST, False, {"break_magnitude_bps": 0.0, "retest_ratio": 0.0, "bar_count": 0.0}, "bos_retest"),
        ]

    results: list[HypothesisResult] = []
    # Odds-lag
    r_odds = odds_lag.evaluate_odds_lag(
        input_data.mid_price,
        input_data.imbalance,
        price_series,
        config,
        min_bars,
    )
    assert r_odds.setup_id in SETUP_REGISTRY
    results.append(r_odds)
    # Wyckoff spring + upthrust — disabled by default (not valid on binary prediction markets)
    if config.wyckoff_enabled:
        r_spring = wyckoff.evaluate_wyckoff_spring(price_series, config, min_bars)
        assert r_spring.setup_id in SETUP_REGISTRY
        results.append(r_spring)
        r_upthrust = wyckoff.evaluate_wyckoff_upthrust(price_series, config, min_bars)
        assert r_upthrust.setup_id in SETUP_REGISTRY
        results.append(r_upthrust)
    else:
        results.append(HypothesisResult(HYPOTHESIS_WYCKOFF_SPRING, False, {"sweep_depth_bps": 0.0, "reclaim_ratio": 0.0, "bar_count": 0.0}, "wyckoff_spring"))
        results.append(HypothesisResult(HYPOTHESIS_WYCKOFF_UPTHRUST, False, {"sweep_depth_bps": 0.0, "reclaim_ratio": 0.0, "bar_count": 0.0}, "upthrust"))
    # BOS+retest
    r_bos = bos_retest.evaluate_bos_retest(price_series, config, min_bars)
    assert r_bos.setup_id in SETUP_REGISTRY
    results.append(r_bos)

    return results


def evaluate_hypotheses_from_config(
    input_data: HypothesisEvaluatorInput,
    global_config: GlobalConfig,
) -> list[HypothesisResult]:
    """Convenience: evaluate using GlobalConfig.hypotheses."""
    return evaluate_hypotheses(input_data, config=global_config.hypotheses)
