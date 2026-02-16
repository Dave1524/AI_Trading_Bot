"""STRAT-002: Range detection and at-boundary gating (AC-07)."""

from __future__ import annotations


def range_support_resistance(
    price_series: list[tuple[float, float]],
    min_bars: int,
) -> tuple[float | None, float | None]:
    """Compute support (low) and resistance (high) over the last min_bars of price_series.

    price_series: list of (timestamp, price), oldest first.
    Returns (support, resistance); either may be None if insufficient data.
    """
    if not price_series or len(price_series) < min_bars:
        return (None, None)
    window = price_series[-min_bars:]
    prices = [p[1] for p in window]
    return (min(prices), max(prices))


def is_at_range_boundary(
    current_price: float,
    support: float | None,
    resistance: float | None,
    boundary_tolerance_pct: float,
) -> bool:
    """Return True if current_price is within boundary_tolerance_pct of support or resistance.

    Used to gate range-based setups (Wyckoff Spring/Upthrust): mid-range does not fire (AC-07).
    """
    if support is None or resistance is None:
        return False
    if support <= 0:
        return False
    tol = boundary_tolerance_pct  # e.g. 0.002 = 0.2%
    at_support = abs(current_price - support) / support <= tol
    at_resistance = abs(current_price - resistance) / resistance <= tol if resistance > 0 else False
    return at_support or at_resistance


def is_range_compressed(
    atr_short: float,
    atr_long: float,
    compression_threshold: float,
) -> bool:
    """Return True if ATR(short)/ATR(long) < compression_threshold (range/compression)."""
    if atr_long <= 0:
        return False
    return (atr_short / atr_long) < compression_threshold
