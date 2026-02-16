"""STRAT-002: Candle behavior proxies — wick ratios, close location, absorption (MVP)."""

from __future__ import annotations


def candle_wick_ratios(
    open_p: float,
    high: float,
    low: float,
    close: float,
) -> tuple[float, float]:
    """Return (upper_wick_ratio, lower_wick_ratio) in [0, 1]. Body = abs(close - open)."""
    body = abs(close - open)
    full_range = high - low if high > low else 1e-9
    upper_wick = high - max(open, close)
    lower_wick = min(open, close) - low
    upper_ratio = upper_wick / full_range if full_range > 0 else 0.0
    lower_ratio = lower_wick / full_range if full_range > 0 else 0.0
    return (min(1.0, max(0.0, upper_ratio)), min(1.0, max(0.0, lower_ratio)))


def close_location_pct(open_p: float, high: float, low: float, close: float) -> float:
    """Close location within range: 0 = at low, 1 = at high. Doji -> 0.5."""
    r = high - low
    if r <= 0:
        return 0.5
    return (close - low) / r
