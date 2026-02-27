"""Unit tests for learner.regime_detector."""

import pytest
from learner.regime_detector import detect_regime, RegimeResult


class TestDetectRegime:
    def test_insufficient_data(self):
        result = detect_regime([100.0, 101.0])
        assert result.regime == "unknown"
        assert result.confidence == 0.0

    def test_trending_up(self):
        # Steadily rising prices
        prices = [100.0 + i * 0.5 for i in range(30)]
        result = detect_regime(prices)
        assert result.regime == "trending_up"
        assert result.confidence > 0.5

    def test_trending_down(self):
        # Steadily falling prices
        prices = [100.0 - i * 0.5 for i in range(30)]
        result = detect_regime(prices)
        assert result.regime == "trending_down"
        assert result.confidence > 0.5

    def test_ranging_market(self):
        # Oscillating tightly around 100 with alternating small moves
        prices = [100.0 + 0.02 * (1 if i % 4 < 2 else -1) for i in range(30)]
        result = detect_regime(prices)
        # Should be ranging — price stays near EMA, no clear directional bias
        assert result.regime == "ranging"

    def test_volatile_market(self):
        # Large swings with no direction
        prices = []
        for i in range(30):
            prices.append(100.0 + (5.0 if i % 2 == 0 else -5.0))
        result = detect_regime(prices)
        assert result.volatility_bucket in ("high", "extreme")

    def test_volatility_buckets(self):
        # Low volatility
        prices = [100.0 + i * 0.01 for i in range(30)]
        result = detect_regime(prices)
        assert result.volatility_bucket == "low"

    def test_result_has_atr_pct(self):
        prices = [100.0 + i * 0.5 for i in range(30)]
        result = detect_regime(prices)
        assert result.atr_pct >= 0

    def test_confidence_bounded(self):
        prices = [100.0 + i * 2.0 for i in range(30)]
        result = detect_regime(prices)
        assert 0 <= result.confidence <= 1.0
