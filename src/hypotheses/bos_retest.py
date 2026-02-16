"""Break-of-structure + retest hypothesis (STRAT-001 FR-03)."""

from contracts import HypothesisResult, HYPOTHESIS_BOS_RETEST, SETUP_REGISTRY
from config.schema import HypothesisConfig


def _break_and_retest(
    price_series: list[tuple[float, float]], min_bars: int
) -> tuple[float, float, int, float]:
    """
    Detect break of prior high/low and retest. Oldest first.
    Returns (break_magnitude_bps, retest_ratio, bar_count, break_direction).
    break_direction: 1.0 = break up (bullish/YES), 0.0 = break down (bearish/NO).
    """
    if len(price_series) < min_bars:
        return 0.0, 0.0, 0, 0.5
    n = min(min_bars * 3, len(price_series))
    window = price_series[-n:]
    prices = [p[1] for p in window]
    half = len(prices) // 2
    first_high = max(prices[:half])
    first_low = min(prices[:half])
    second_high = max(prices[half:])
    second_low = min(prices[half:])
    break_up = second_high - first_high
    break_down = first_low - second_low
    if break_up > 0 and break_up >= break_down and first_high > 0:
        break_magnitude_bps = break_up / first_high * 10_000.0
        high_idx = half + max(range(len(prices[half:])), key=lambda i: prices[half:][i])
        after_high = prices[high_idx:] if high_idx < len(prices) else [second_high]
        retest_low = min(after_high) if after_high else second_high
        retrace = (second_high - retest_low) / (break_up or 1e-9)
        retest_ratio = min(1.0, max(0.0, retrace))
        return break_magnitude_bps, retest_ratio, n, 1.0  # break up -> YES
    if break_down > 0 and first_low > 0:
        break_magnitude_bps = break_down / first_low * 10_000.0
        low_idx = half + min(range(len(prices[half:])), key=lambda i: prices[half:][i])
        after_low = prices[low_idx:] if low_idx < len(prices) else [second_low]
        retest_high = max(after_low) if after_low else second_low
        retrace = (retest_high - second_low) / (break_down or 1e-9)
        retest_ratio = min(1.0, max(0.0, retrace))
        return break_magnitude_bps, retest_ratio, n, 0.0  # break down -> NO
    return 0.0, 0.0, n, 0.5


def evaluate_bos_retest(
    price_series: list[tuple[float, float]],
    config: HypothesisConfig,
    min_bars: int,
) -> HypothesisResult:
    """Evaluate BOS+retest: break of structure with retest above threshold."""
    break_bps, retest_ratio, bar_count, break_direction = _break_and_retest(price_series, config.bos_min_bars)
    features: dict[str, float] = {
        "break_magnitude_bps": break_bps,
        "retest_ratio": retest_ratio,
        "bar_count": float(bar_count),
        "break_direction": break_direction,  # 1.0 = up/YES, 0.0 = down/NO (for playbook)
    }
    active = (
        len(price_series) >= min_bars
        and break_bps >= config.bos_min_break_bps
        and retest_ratio >= config.bos_min_retest_ratio
    )
    setup_id = "bos_retest"
    assert setup_id in SETUP_REGISTRY
    return HypothesisResult(
        hypothesis_id=HYPOTHESIS_BOS_RETEST,
        active=active,
        features=features,
        setup_id=setup_id,
    )
