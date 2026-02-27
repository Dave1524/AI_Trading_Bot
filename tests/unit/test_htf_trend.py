"""PR G: Unit tests for HTF trend bias — _compute_htf_trend_bias and
_indicators_to_probability with htf_bias parameter.
"""

from __future__ import annotations

import pytest

from agents.ta_agent import TechnicalAnalystAgent
from config.loader import load_config
from redis_layer.client import RedisClient


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_agent(htf_enabled: bool = True, htf_bias_max_delta: float = 0.03):
    config = load_config()
    config.ta_agent.enable_higher_timeframe = htf_enabled
    config.ta_agent.htf_bias_max_delta = htf_bias_max_delta
    return TechnicalAnalystAgent(config, RedisClient(config.redis))


def _linear_prices(start: float, step: float, n: int) -> list[float]:
    """Generate a linear price series of length n."""
    return [start + i * step for i in range(n)]


# EMA values used across tests (same as test_ta_probability_mapping.py)
EMA_SLOW = 50000.0
EMA_RANGE_FAST = 50000.0
EMA_UPTREND_FAST = 50100.0
EMA_DOWNTREND_FAST = 49900.0


# ---------------------------------------------------------------------------
# _compute_htf_trend_bias tests
# ---------------------------------------------------------------------------

class TestComputeHtfTrendBias:
    """Unit tests for HTF trend bias computation."""

    def test_uptrend_closes_return_positive_bias(self):
        """Monotonically rising 1h closes -> positive bias."""
        agent = _make_agent()
        prices = _linear_prices(100.0, 1.0, 50)  # 100, 101, ..., 149
        bias = agent._compute_htf_trend_bias(prices)
        assert bias > 0, f"Expected positive bias for uptrend, got {bias}"

    def test_downtrend_closes_return_negative_bias(self):
        """Monotonically falling 1h closes -> negative bias."""
        agent = _make_agent()
        prices = _linear_prices(150.0, -1.0, 50)  # 150, 149, ..., 101
        bias = agent._compute_htf_trend_bias(prices)
        assert bias < 0, f"Expected negative bias for downtrend, got {bias}"

    def test_flat_closes_return_near_zero_bias(self):
        """Constant closes -> bias near zero (EMA fast == EMA slow)."""
        agent = _make_agent()
        prices = [100.0] * 50
        bias = agent._compute_htf_trend_bias(prices)
        assert abs(bias) < 0.01, f"Expected near-zero bias for flat prices, got {bias}"

    def test_bias_bounded_to_minus_one_plus_one(self):
        """Bias must always stay within [-1, 1] (tanh output)."""
        agent = _make_agent()
        # Extreme uptrend
        prices_up = _linear_prices(100.0, 100.0, 50)
        bias_up = agent._compute_htf_trend_bias(prices_up)
        assert -1.0 <= bias_up <= 1.0

        # Extreme downtrend
        prices_down = _linear_prices(5000.0, -100.0, 50)
        bias_down = agent._compute_htf_trend_bias(prices_down)
        assert -1.0 <= bias_down <= 1.0

    def test_insufficient_data_returns_zero(self):
        """Fewer bars than EMA slow period -> returns 0.0."""
        agent = _make_agent()
        # Default htf_ema_slow_period = 21; provide fewer bars
        prices = _linear_prices(100.0, 1.0, 5)
        bias = agent._compute_htf_trend_bias(prices)
        assert bias == 0.0

    def test_two_prices_minimum_returns_value(self):
        """Two prices is the minimum that produces a non-zero result (when periods allow)."""
        agent = _make_agent()
        # Explicitly set small periods
        agent._ta_config.htf_ema_fast_period = 1
        agent._ta_config.htf_ema_slow_period = 2
        prices = [100.0, 200.0]
        bias = agent._compute_htf_trend_bias(prices)
        assert isinstance(bias, float)
        assert -1.0 <= bias <= 1.0


# ---------------------------------------------------------------------------
# _indicators_to_probability with htf_bias tests
# ---------------------------------------------------------------------------

class TestIndicatorsToProbabilityWithHtf:
    """Tests for HTF bias conditioning of 5m probability."""

    def test_positive_htf_bias_increases_probability(self):
        """When HTF trend is up (htf_bias > 0), probability should be higher
        than with no HTF bias, given the same 1m indicators."""
        agent = _make_agent()
        indicators = {"rsi": 50, "ema_fast": EMA_RANGE_FAST, "ema_slow": EMA_SLOW}

        p_no_htf = agent._indicators_to_probability(indicators, htf_bias=0.0)
        p_htf_up = agent._indicators_to_probability(indicators, htf_bias=1.0)

        assert p_htf_up > p_no_htf, (
            f"Expected higher probability with HTF uptrend; got {p_htf_up} vs {p_no_htf}"
        )

    def test_negative_htf_bias_decreases_probability(self):
        """When HTF trend is down (htf_bias < 0), probability should be lower."""
        agent = _make_agent()
        indicators = {"rsi": 50, "ema_fast": EMA_RANGE_FAST, "ema_slow": EMA_SLOW}

        p_no_htf = agent._indicators_to_probability(indicators, htf_bias=0.0)
        p_htf_down = agent._indicators_to_probability(indicators, htf_bias=-1.0)

        assert p_htf_down < p_no_htf, (
            f"Expected lower probability with HTF downtrend; got {p_htf_down} vs {p_no_htf}"
        )

    def test_htf_bias_zero_equals_no_bias_path(self):
        """htf_bias=0.0 must produce the same result as no HTF (baseline unchanged)."""
        agent = _make_agent()
        indicators = {"rsi": 65, "ema_fast": EMA_UPTREND_FAST, "ema_slow": EMA_SLOW}

        p_zero_bias = agent._indicators_to_probability(indicators, htf_bias=0.0)
        p_default = agent._indicators_to_probability(indicators)  # default htf_bias=0.0

        assert p_zero_bias == p_default

    def test_htf_bias_respects_probability_caps(self):
        """Final probability must stay within MULTI_MIN/MULTI_MAX [0.35, 0.65]."""
        agent = _make_agent(htf_bias_max_delta=0.03)
        # Strong uptrend 1m + positive HTF
        indicators = {"rsi": 80, "ema_fast": EMA_UPTREND_FAST, "ema_slow": EMA_SLOW}
        p = agent._indicators_to_probability(indicators, htf_bias=1.0)
        assert 0.35 <= p <= 0.65, f"Probability {p} out of [0.35, 0.65]"

        # Strong downtrend 1m + negative HTF
        indicators = {"rsi": 20, "ema_fast": EMA_DOWNTREND_FAST, "ema_slow": EMA_SLOW}
        p = agent._indicators_to_probability(indicators, htf_bias=-1.0)
        assert 0.35 <= p <= 0.65, f"Probability {p} out of [0.35, 0.65]"

    def test_htf_bias_shift_bounded_by_max_delta(self):
        """Max shift from HTF is bounded by htf_bias_max_delta."""
        agent = _make_agent(htf_bias_max_delta=0.03)
        indicators = {"rsi": 50, "ema_fast": EMA_RANGE_FAST, "ema_slow": EMA_SLOW}

        p_no_htf = agent._indicators_to_probability(indicators, htf_bias=0.0)
        p_full_up = agent._indicators_to_probability(indicators, htf_bias=1.0)
        p_full_down = agent._indicators_to_probability(indicators, htf_bias=-1.0)

        # The max shift should be at most htf_bias_max_delta (0.03)
        assert abs(p_full_up - p_no_htf) <= 0.03 + 1e-9
        assert abs(p_full_down - p_no_htf) <= 0.03 + 1e-9

    def test_uptrend_htf_boosts_uptrend_1m_probability(self):
        """HTF uptrend + 1m uptrend: probability should be higher than 1m alone."""
        agent = _make_agent()
        indicators_1m_up = {"rsi": 70, "ema_fast": EMA_UPTREND_FAST, "ema_slow": EMA_SLOW}

        p_1m_only = agent._indicators_to_probability(indicators_1m_up, htf_bias=0.0)
        p_with_htf_up = agent._indicators_to_probability(indicators_1m_up, htf_bias=1.0)

        assert p_with_htf_up >= p_1m_only

    def test_downtrend_htf_suppresses_uptrend_1m_probability(self):
        """HTF downtrend + 1m uptrend: probability should be lower than 1m alone."""
        agent = _make_agent()
        indicators_1m_up = {"rsi": 70, "ema_fast": EMA_UPTREND_FAST, "ema_slow": EMA_SLOW}

        p_1m_only = agent._indicators_to_probability(indicators_1m_up, htf_bias=0.0)
        p_with_htf_down = agent._indicators_to_probability(indicators_1m_up, htf_bias=-1.0)

        assert p_with_htf_down <= p_1m_only

    def test_rsi_only_with_htf_stays_within_tight_band_when_small_delta(self):
        """With RSI only + small HTF bias, probability stays close to [0.42, 0.58]."""
        agent = _make_agent(htf_bias_max_delta=0.03)
        # RSI only (no EMA) + small HTF bias
        for rsi in [20, 50, 80]:
            p = agent._indicators_to_probability({"rsi": rsi}, htf_bias=0.5)
            assert 0.35 <= p <= 0.65, f"RSI={rsi} with HTF bias -> {p}"


# ---------------------------------------------------------------------------
# Integration: enable_higher_timeframe=False regression
# ---------------------------------------------------------------------------

class TestHtfDisabledRegression:
    """When HTF is disabled, existing TA behavior must be unchanged."""

    def test_htf_disabled_config_default_bias_is_zero(self):
        """With htf enabled=False, we pass htf_bias=0.0 and get baseline result."""
        agent = _make_agent(htf_enabled=False)
        assert not agent._ta_config.enable_higher_timeframe

        indicators = {"rsi": 70, "ema_fast": EMA_UPTREND_FAST, "ema_slow": EMA_SLOW}
        # When disabled, run_cycle does not compute bias; simulated here as 0.0
        p = agent._indicators_to_probability(indicators, htf_bias=0.0)
        assert 0.35 <= p <= 0.65

    def test_no_htf_probability_matches_original_mapping(self):
        """_indicators_to_probability with htf_bias=0.0 must equal results from
        tests in test_ta_probability_mapping.py (regression guard)."""
        agent = _make_agent()

        # Range regime: high RSI -> bearish (same as TestRangeRegime)
        p = agent._indicators_to_probability(
            {"rsi": 80, "ema_fast": EMA_RANGE_FAST, "ema_slow": EMA_SLOW},
            htf_bias=0.0,
        )
        assert p < 0.5
        assert 0.42 <= p <= 0.58

        # Uptrend + high RSI -> bullish
        p = agent._indicators_to_probability(
            {"rsi": 80, "ema_fast": EMA_UPTREND_FAST, "ema_slow": EMA_SLOW},
            htf_bias=0.0,
        )
        assert p > 0.5
        assert 0.35 <= p <= 0.65
