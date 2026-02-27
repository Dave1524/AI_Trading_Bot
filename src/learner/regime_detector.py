"""Deterministic regime classifier from price bars + ATR.

Volatility buckets:
  - low:     ATR% < 0.3%
  - medium:  0.3% - 0.7%
  - high:    0.7% - 1.5%
  - extreme: > 1.5%

Regime classification based on price trend + volatility:
  - trending_up:   price above EMA and rising
  - trending_down: price below EMA and falling
  - ranging:       price oscillating around EMA
  - volatile:      high/extreme volatility with no clear direction
"""

import logging
from dataclasses import dataclass

logger = logging.getLogger(__name__)


@dataclass
class RegimeResult:
    regime: str
    volatility_bucket: str
    confidence: float
    atr_pct: float


def _compute_atr_pct(prices: list[float], period: int = 14) -> float:
    """Compute ATR as percentage of current price from a list of prices."""
    if len(prices) < period + 1:
        return 0.0

    true_ranges = []
    for i in range(1, len(prices)):
        high_low = abs(prices[i] - prices[i - 1])
        true_ranges.append(high_low)

    if len(true_ranges) < period:
        return 0.0

    atr = sum(true_ranges[-period:]) / period
    current_price = prices[-1]
    if current_price <= 0:
        return 0.0
    return (atr / current_price) * 100


def _compute_ema(prices: list[float], period: int) -> list[float]:
    """Compute EMA series."""
    if not prices:
        return []
    ema = [prices[0]]
    multiplier = 2.0 / (period + 1)
    for price in prices[1:]:
        ema.append(price * multiplier + ema[-1] * (1 - multiplier))
    return ema


def _volatility_bucket(atr_pct: float) -> str:
    if atr_pct < 0.3:
        return "low"
    if atr_pct < 0.7:
        return "medium"
    if atr_pct < 1.5:
        return "high"
    return "extreme"


def detect_regime(prices: list[float], ema_period: int = 21) -> RegimeResult:
    """Classify current market regime from price history.

    Args:
        prices: List of recent prices (oldest first), minimum 25 bars recommended.
        ema_period: EMA period for trend detection.

    Returns:
        RegimeResult with regime, volatility_bucket, confidence, atr_pct.
    """
    if len(prices) < 5:
        return RegimeResult(
            regime="unknown", volatility_bucket="low", confidence=0.0, atr_pct=0.0
        )

    atr_pct = _compute_atr_pct(prices)
    vol_bucket = _volatility_bucket(atr_pct)

    # High/extreme volatility with no clear trend → volatile
    if vol_bucket in ("high", "extreme"):
        # Check for directional bias
        recent = prices[-5:]
        direction = recent[-1] - recent[0]
        range_pct = abs(direction) / recent[0] * 100 if recent[0] > 0 else 0
        if range_pct < atr_pct * 0.5:
            return RegimeResult(
                regime="volatile", volatility_bucket=vol_bucket,
                confidence=min(0.9, 0.5 + atr_pct / 3), atr_pct=atr_pct,
            )

    # EMA-based trend detection
    ema = _compute_ema(prices, ema_period)
    if len(ema) < 5:
        return RegimeResult(
            regime="unknown", volatility_bucket=vol_bucket, confidence=0.3, atr_pct=atr_pct,
        )

    current_price = prices[-1]
    current_ema = ema[-1]
    prev_ema = ema[-5]

    # Price position relative to EMA
    price_above_ema = current_price > current_ema
    ema_rising = current_ema > prev_ema
    ema_falling = current_ema < prev_ema

    # Distance from EMA as confidence factor
    ema_dist_pct = abs(current_price - current_ema) / current_ema * 100 if current_ema > 0 else 0

    if price_above_ema and ema_rising:
        confidence = min(0.9, 0.5 + ema_dist_pct / 2)
        return RegimeResult(
            regime="trending_up", volatility_bucket=vol_bucket,
            confidence=confidence, atr_pct=atr_pct,
        )

    if not price_above_ema and ema_falling:
        confidence = min(0.9, 0.5 + ema_dist_pct / 2)
        return RegimeResult(
            regime="trending_down", volatility_bucket=vol_bucket,
            confidence=confidence, atr_pct=atr_pct,
        )

    # Ranging: price near EMA, no clear direction
    confidence = max(0.3, 0.7 - ema_dist_pct)
    return RegimeResult(
        regime="ranging", volatility_bucket=vol_bucket,
        confidence=confidence, atr_pct=atr_pct,
    )
