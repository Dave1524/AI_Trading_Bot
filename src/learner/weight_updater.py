"""SPEC-006: Bounded weight updates from trade outcomes."""

import logging
from typing import Any

from contracts import TradeLog, LearnerWeights, TradeOutcome
from contracts.learner_weights import WEIGHT_LEARNER

logger = logging.getLogger(__name__)

# Regime-specific baseline win rates (break-even adjusted for typical conditions)
REGIME_BASELINES: dict[str, float] = {
    "trending_up": 0.56,
    "trending_down": 0.56,
    "ranging": 0.52,
    "volatile": 0.50,
    "unknown": 0.53,
}

DEFAULT_BASELINE_WR = 0.53


def _win_rate(logs: list[TradeLog]) -> float:
    """Win rate among filled trades with outcome win/loss (exclude abstain)."""
    resolved = [t for t in logs if t.filled and t.outcome != TradeOutcome.ABSTAIN]
    if not resolved:
        return 0.0
    wins = sum(1 for t in resolved if t.outcome == TradeOutcome.WIN)
    return wins / len(resolved)


def compute_weight_update(
    current: LearnerWeights,
    logs: list[TradeLog],
    config: Any,
    last_update_trade_count: int,
    regime: str | None = None,
) -> tuple[LearnerWeights | None, int]:
    """Compute bounded weight update from trade logs.

    AC-04: Updates bounded by learning_max_weight_delta and learning_update_interval.
    AC-08: Hold-out validation — skip update if hold-out performance degrades.

    Args:
        regime: Current market regime. If provided, uses regime-specific baseline.

    Returns (new_weights, new_last_update_trade_count) or (None, last_update_trade_count) if no update.
    """
    interval = getattr(config.learning, "learning_update_interval", 50)
    max_delta = getattr(config.learning, "learning_max_weight_delta", 0.05)
    hold_out = getattr(config.learning, "hold_out_fraction", 0.2)

    resolved = [t for t in logs if t.filled and t.outcome != TradeOutcome.ABSTAIN]
    n = len(resolved)
    if n < interval:
        return (None, last_update_trade_count)

    # Interval gate: only consider if we have at least `interval` new trades since last update
    new_since_update = n - last_update_trade_count
    if new_since_update < interval:
        return (None, last_update_trade_count)

    # Hold-out: use 80% for optimization, 20% for validation
    split = int(n * (1.0 - hold_out))
    if split < 10:
        return (None, last_update_trade_count)
    train_logs = resolved[:split]
    holdout_logs = resolved[split:]

    train_wr = _win_rate(train_logs)
    holdout_wr = _win_rate(holdout_logs)

    # Regime-aware baseline
    baseline_wr = REGIME_BASELINES.get(regime, DEFAULT_BASELINE_WR) if regime else DEFAULT_BASELINE_WR

    # Delta direction: if train_wr > baseline, increase learner; else decrease
    delta = max_delta if train_wr > baseline_wr else -max_delta

    # Hold-out check: skip if hold-out win rate would suggest opposite direction
    if train_wr > baseline_wr and holdout_wr < baseline_wr:
        logger.info(
            "Learner: hold-out win rate %.2f < baseline %.2f, skipping weight update",
            holdout_wr, baseline_wr,
        )
        return (None, last_update_trade_count)
    if train_wr <= baseline_wr and holdout_wr > baseline_wr:
        logger.info(
            "Learner: train win rate %.2f <= baseline %.2f but hold-out %.2f > baseline, skipping",
            train_wr, baseline_wr, holdout_wr,
        )
        return (None, last_update_trade_count)

    new_learner = max(0.0, min(1.0, current.learner + delta))
    new_weights = LearnerWeights(
        ta=current.ta,
        narrative=current.narrative,
        learner=new_learner,
    )
    return (new_weights, n)


def compute_per_setup_weight_updates(
    current: LearnerWeights,
    logs: list[TradeLog],
    config: Any,
) -> dict[str, LearnerWeights]:
    """Compute per-setup learner weight vectors from resolved trade logs."""
    if not getattr(config.learning, "per_setup_weights_enabled", True):
        return {}

    interval = max(1, int(getattr(config.learning, "learning_update_interval", 50)))
    max_delta = float(getattr(config.learning, "learning_max_weight_delta", 0.05))
    hold_out = float(getattr(config.learning, "hold_out_fraction", 0.2))
    min_samples = max(5, interval // 5)

    resolved = [t for t in logs if t.filled and t.outcome != TradeOutcome.ABSTAIN]
    by_setup: dict[str, list[TradeLog]] = {}
    for trade in resolved:
        setup_id = getattr(trade, "setup_id", None) or "unknown"
        by_setup.setdefault(setup_id, []).append(trade)

    updates: dict[str, LearnerWeights] = {}
    for setup_id, setup_logs in by_setup.items():
        n = len(setup_logs)
        if n < min_samples:
            continue

        split = int(n * (1.0 - hold_out))
        if split < max(3, min_samples // 2):
            continue
        train_logs = setup_logs[:split]
        holdout_logs = setup_logs[split:]
        train_wr = _win_rate(train_logs)
        holdout_wr = _win_rate(holdout_logs)

        if train_wr > DEFAULT_BASELINE_WR and holdout_wr < DEFAULT_BASELINE_WR:
            continue
        if train_wr <= DEFAULT_BASELINE_WR and holdout_wr > DEFAULT_BASELINE_WR:
            continue

        delta = max_delta if train_wr > DEFAULT_BASELINE_WR else -max_delta
        new_learner = max(0.0, min(1.0, current.learner + delta))
        updates[setup_id] = LearnerWeights(
            ta=current.ta,
            narrative=current.narrative,
            learner=new_learner,
        )

    return updates
