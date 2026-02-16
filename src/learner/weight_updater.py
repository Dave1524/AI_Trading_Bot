"""SPEC-006: Bounded weight updates from trade outcomes."""

import logging
from typing import Any

from contracts import TradeLog, LearnerWeights, TradeOutcome
from contracts.learner_weights import WEIGHT_LEARNER

logger = logging.getLogger(__name__)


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
) -> tuple[LearnerWeights | None, int]:
    """Compute bounded weight update from trade logs.

    AC-04: Updates bounded by learning_max_weight_delta and learning_update_interval.
    AC-08: Hold-out validation — skip update if hold-out performance degrades.

    Returns (new_weights, new_last_update_trade_count) or (None, last_update_trade_count) if no update.
    """
    interval = getattr(config.learning, "learning_update_interval", 50)
    max_delta = getattr(config.learning, "learning_max_weight_delta", 0.05)
    hold_out = getattr(config.learning, "hold_out_fraction", 0.2)
    ta_def = getattr(config.learning, "ta_default", 1.0)
    nar_def = getattr(config.learning, "narrative_default", 0.0)
    ler_def = getattr(config.learning, "learner_default", 0.0)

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

    # Baseline: break-even ~53% for typical cost. Use 0.53 as rough baseline.
    baseline_wr = 0.53
    # Delta direction: if train_wr > baseline, increase learner; else decrease
    delta = max_delta if train_wr > baseline_wr else -max_delta

    # Hold-out check: skip if hold-out win rate would suggest opposite direction
    if train_wr > baseline_wr and holdout_wr < baseline_wr:
        logger.info(
            "Learner: hold-out win rate %.2f < baseline, skipping weight update",
            holdout_wr,
        )
        return (None, last_update_trade_count)
    if train_wr <= baseline_wr and holdout_wr > baseline_wr:
        logger.info(
            "Learner: train win rate %.2f <= baseline but hold-out %.2f > baseline, skipping",
            train_wr,
            holdout_wr,
        )
        return (None, last_update_trade_count)

    new_learner = max(0.0, min(1.0, current.learner + delta))
    new_weights = LearnerWeights(
        ta=current.ta,
        narrative=current.narrative,
        learner=new_learner,
    )
    return (new_weights, n)
