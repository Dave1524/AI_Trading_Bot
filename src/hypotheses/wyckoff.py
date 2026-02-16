"""Wyckoff spring/upthrust hypothesis: liquidity sweep then mean-reversion (STRAT-001 FR-02)."""

from contracts import HypothesisResult, HYPOTHESIS_WYCKOFF_SPRING, HYPOTHESIS_WYCKOFF_UPTHRUST, SETUP_REGISTRY
from config.schema import HypothesisConfig


def _spring_metrics(
    price_series: list[tuple[float, float]], min_bars: int
) -> tuple[float, float, int]:
    """Sweep low then reclaim. Returns (sweep_depth_bps, reclaim_ratio, bar_count)."""
    if len(price_series) < min_bars:
        return 0.0, 0.0, 0
    n = min(min_bars * 2, len(price_series))
    window = price_series[-n:]
    prices = [p[1] for p in window]
    low_idx = min(range(len(prices)), key=lambda i: prices[i])
    sweep_low = prices[low_idx]
    prior_low = min(prices[:low_idx]) if low_idx > 0 else sweep_low
    later_high = max(prices[low_idx:]) if low_idx < len(prices) - 1 else sweep_low
    range_before = (max(prices[: low_idx + 1]) - min(prices[: low_idx + 1])) if low_idx > 0 else 0.0
    sweep_depth_bps = (
        (prior_low - sweep_low) / prior_low * 10_000.0
        if prior_low > 0 and sweep_low < prior_low
        else 0.0
    )
    reclaim_ratio = (later_high - sweep_low) / (range_before or 1e-9)
    return sweep_depth_bps, min(1.0, max(0.0, reclaim_ratio)), n


def _upthrust_metrics(
    price_series: list[tuple[float, float]], min_bars: int
) -> tuple[float, float, int]:
    """Sweep high then reclaim down. Returns (sweep_depth_bps, reclaim_ratio, bar_count)."""
    if len(price_series) < min_bars:
        return 0.0, 0.0, 0
    n = min(min_bars * 2, len(price_series))
    window = price_series[-n:]
    prices = [p[1] for p in window]
    high_idx = max(range(len(prices)), key=lambda i: prices[i])
    sweep_high = prices[high_idx]
    prior_high = max(prices[:high_idx]) if high_idx > 0 else sweep_high
    later_low = min(prices[high_idx:]) if high_idx < len(prices) - 1 else sweep_high
    range_before = (max(prices[: high_idx + 1]) - min(prices[: high_idx + 1])) if high_idx > 0 else 0.0
    sweep_depth_bps = (
        (sweep_high - prior_high) / prior_high * 10_000.0
        if prior_high > 0 and sweep_high > prior_high
        else 0.0
    )
    reclaim_ratio = (sweep_high - later_low) / (range_before or 1e-9)
    return sweep_depth_bps, min(1.0, max(0.0, reclaim_ratio)), n


def evaluate_wyckoff_spring(
    price_series: list[tuple[float, float]],
    config: HypothesisConfig,
    min_bars: int,
) -> HypothesisResult:
    """Evaluate Wyckoff spring: sweep low then reclaim above threshold."""
    sweep_bps, reclaim_ratio, bar_count = _spring_metrics(price_series, config.wyckoff_min_bars)
    features: dict[str, float] = {
        "sweep_depth_bps": sweep_bps,
        "reclaim_ratio": reclaim_ratio,
        "bar_count": float(bar_count),
    }
    active = (
        len(price_series) >= min_bars
        and sweep_bps >= config.wyckoff_min_sweep_bps
        and reclaim_ratio >= config.wyckoff_min_reclaim_ratio
    )
    setup_id = "wyckoff_spring"
    assert setup_id in SETUP_REGISTRY
    return HypothesisResult(
        hypothesis_id=HYPOTHESIS_WYCKOFF_SPRING,
        active=active,
        features=features,
        setup_id=setup_id,
    )


def evaluate_wyckoff_upthrust(
    price_series: list[tuple[float, float]],
    config: HypothesisConfig,
    min_bars: int,
) -> HypothesisResult:
    """Evaluate Wyckoff upthrust: sweep high then reclaim (decline) above threshold."""
    sweep_bps, reclaim_ratio, bar_count = _upthrust_metrics(price_series, config.wyckoff_min_bars)
    features: dict[str, float] = {
        "sweep_depth_bps": sweep_bps,
        "reclaim_ratio": reclaim_ratio,
        "bar_count": float(bar_count),
    }
    active = (
        len(price_series) >= min_bars
        and sweep_bps >= config.wyckoff_min_sweep_bps
        and reclaim_ratio >= config.wyckoff_min_reclaim_ratio
    )
    setup_id = "upthrust"
    assert setup_id in SETUP_REGISTRY
    return HypothesisResult(
        hypothesis_id=HYPOTHESIS_WYCKOFF_UPTHRUST,
        active=active,
        features=features,
        setup_id=setup_id,
    )
