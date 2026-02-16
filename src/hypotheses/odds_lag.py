"""Odds-lag hypothesis: short-horizon move conditional on spot move + book imbalance (STRAT-001 FR-01)."""

from contracts import HypothesisResult, HYPOTHESIS_ODDS_LAG, SETUP_REGISTRY
from config.schema import HypothesisConfig


def _recent_move_bps(price_series: list[tuple[float, float]], n_bars: int = 5) -> float:
    """Return price move over last n_bars in bps. Positive = price up. Oldest first."""
    if len(price_series) < 2 or n_bars < 1:
        return 0.0
    n = min(n_bars + 1, len(price_series))
    start_price = price_series[-n][1]
    end_price = price_series[-1][1]
    if start_price <= 0:
        return 0.0
    return (end_price - start_price) / start_price * 10_000.0


def evaluate_odds_lag(
    mid_price: float,
    imbalance: float,
    price_series: list[tuple[float, float]],
    config: HypothesisConfig,
    min_bars: int,
) -> HypothesisResult:
    """Evaluate odds-lag hypothesis: active when recent move and imbalance in range (deterministic)."""
    move_bps = _recent_move_bps(price_series, n_bars=5)
    features: dict[str, float] = {
        "recent_move_bps": move_bps,
        "book_imbalance": imbalance,
    }
    # Active when sufficient move and imbalance not extreme (avoid thin side)
    active = (
        len(price_series) >= min_bars
        and abs(move_bps) >= config.odds_lag_min_move_bps
        and config.odds_lag_imbalance_min <= imbalance <= config.odds_lag_imbalance_max
    )
    setup_id = "odds_lag"
    assert setup_id in SETUP_REGISTRY
    return HypothesisResult(
        hypothesis_id=HYPOTHESIS_ODDS_LAG,
        active=active,
        features=features,
        setup_id=setup_id,
    )
