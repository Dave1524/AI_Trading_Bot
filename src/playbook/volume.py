"""STRAT-002: Volume as confidence modifier (FR-17). Never primary trigger."""

from __future__ import annotations


def volume_ma(volume_series: list[float], bars: int) -> float | None:
    """Simple MA of last `bars` volume values. Returns None if insufficient data."""
    if not volume_series or len(volume_series) < bars:
        return None
    window = volume_series[-bars:]
    return sum(window) / len(window)


def apply_volume_confidence_modifier(
    confidence: float,
    volume_series: list[float] | None,
    volume_ma_multiplier: float,
    volume_ma_bars: int,
    low_volume_penalty: float,
    missing_volume_no_penalty: bool = True,
) -> float:
    """Apply low-volume penalty to confidence (FR-17). Volume is confirmatory only.

    If volume_series is None or missing_volume_no_penalty: return confidence unchanged (no penalty).
    If volume < volume_ma_multiplier * MA(volume, volume_ma_bars): confidence *= low_volume_penalty.
    """
    if volume_series is None or missing_volume_no_penalty and len(volume_series or []) == 0:
        return confidence
    if not volume_series or len(volume_series) < volume_ma_bars:
        return confidence
    ma = volume_ma(volume_series, volume_ma_bars)
    if ma is None or ma <= 0:
        return confidence
    last_vol = volume_series[-1]
    if last_vol < volume_ma_multiplier * ma:
        return max(0.0, min(1.0, confidence * low_volume_penalty))
    return confidence
