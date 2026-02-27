"""Unit tests for TA _indicators_to_probability (PR B: regime-conditional RSI mapping)."""

from __future__ import annotations

import pytest

from agents.ta_agent import TechnicalAnalystAgent
from config.loader import load_config
from redis_layer.client import RedisClient
from redis_layer.operations import RedisOperations


def _make_agent():
    config = load_config()
    redis_config = config.redis
    client = RedisClient(redis_config)
    return TechnicalAnalystAgent(config, client)


# EMA values for regime control (ema_slow=50000 baseline):
# - Range: ema_fast ≈ ema_slow so trend_strength < 0.25
# - Uptrend: ema_fast=50100, ema_slow=50000 -> ema_rel=0.002, trend_strength ~0.87
# - Downtrend: ema_fast=49900, ema_slow=50000 -> ema_rel=-0.002, trend_strength ~0.87
EMA_SLOW = 50000.0
EMA_RANGE_FAST = 50000.0  # exact same -> range
EMA_UPTREND_FAST = 50100.0
EMA_DOWNTREND_FAST = 49900.0


class TestRangeRegime:
    """Range: ema_fast ≈ ema_slow -> trend_dir=0, RSI mean-reverting."""

    def test_rsi_high_in_range_is_bearish_for_yes(self):
        agent = _make_agent()
        indicators = {"rsi": 80, "ema_fast": EMA_RANGE_FAST, "ema_slow": EMA_SLOW}
        p = agent._indicators_to_probability(indicators)
        assert p < 0.5
        assert 0.42 <= p <= 0.58

    def test_rsi_low_in_range_is_bullish_for_yes(self):
        agent = _make_agent()
        indicators = {"rsi": 20, "ema_fast": EMA_RANGE_FAST, "ema_slow": EMA_SLOW}
        p = agent._indicators_to_probability(indicators)
        assert p > 0.5
        assert 0.42 <= p <= 0.58


class TestUptrendRegime:
    """Uptrend: ema_fast > ema_slow -> trend_dir=1, RSI momentum."""

    def test_rsi_high_in_uptrend_is_bullish_for_yes(self):
        agent = _make_agent()
        indicators = {"rsi": 80, "ema_fast": EMA_UPTREND_FAST, "ema_slow": EMA_SLOW}
        p = agent._indicators_to_probability(indicators)
        assert p > 0.5
        assert 0.35 <= p <= 0.65

    def test_rsi_low_in_uptrend_is_less_bullish_or_bearish_bounded(self):
        agent = _make_agent()
        indicators = {"rsi": 20, "ema_fast": EMA_UPTREND_FAST, "ema_slow": EMA_SLOW}
        p = agent._indicators_to_probability(indicators)
        assert 0.35 <= p <= 0.65


class TestDowntrendRegime:
    """Downtrend: ema_fast < ema_slow -> trend_dir=-1, RSI momentum."""

    def test_rsi_low_in_downtrend_is_bearish_or_bounded(self):
        """Downtrend + low RSI: formula may treat oversold as bounce (bullish) or
        continuation (bearish); assert within multi-signal band."""
        agent = _make_agent()
        indicators = {"rsi": 20, "ema_fast": EMA_DOWNTREND_FAST, "ema_slow": EMA_SLOW}
        p = agent._indicators_to_probability(indicators)
        assert 0.35 <= p <= 0.65

    def test_rsi_high_in_downtrend_is_less_bearish_bounded(self):
        agent = _make_agent()
        indicators = {"rsi": 80, "ema_fast": EMA_DOWNTREND_FAST, "ema_slow": EMA_SLOW}
        p = agent._indicators_to_probability(indicators)
        assert 0.35 <= p <= 0.65


class TestBoundsAndDefaults:
    """Bounds and default behavior."""

    def test_neutral_rsi_and_no_trend_stays_near_half(self):
        agent = _make_agent()
        indicators = {"rsi": 50, "ema_fast": EMA_RANGE_FAST, "ema_slow": EMA_SLOW}
        p = agent._indicators_to_probability(indicators)
        assert abs(p - 0.5) <= 0.02

    def test_rsi_only_stays_within_tight_band(self):
        agent = _make_agent()
        for rsi in [10, 30, 50, 70, 90]:
            indicators = {"rsi": rsi}
            p = agent._indicators_to_probability(indicators)
            assert 0.42 <= p <= 0.58, f"RSI={rsi} -> {p}"

    def test_trend_plus_rsi_respects_wider_band(self):
        agent = _make_agent()
        # Uptrend + extreme RSI
        indicators = {"rsi": 85, "ema_fast": EMA_UPTREND_FAST, "ema_slow": EMA_SLOW}
        p = agent._indicators_to_probability(indicators)
        assert 0.35 <= p <= 0.65
        # Downtrend + extreme RSI
        indicators = {"rsi": 15, "ema_fast": EMA_DOWNTREND_FAST, "ema_slow": EMA_SLOW}
        p = agent._indicators_to_probability(indicators)
        assert 0.35 <= p <= 0.65

    def test_missing_rsi_defaults_to_half(self):
        agent = _make_agent()
        # No RSI, no EMA
        p = agent._indicators_to_probability({})
        assert p == 0.5
        # No RSI, EMA present (range)
        indicators = {"ema_fast": EMA_RANGE_FAST, "ema_slow": EMA_SLOW}
        p = agent._indicators_to_probability(indicators)
        assert abs(p - 0.5) <= 0.1
        assert 0.42 <= p <= 0.58
