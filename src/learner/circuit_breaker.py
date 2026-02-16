"""SPEC-006: Circuit breaker on learning divergence — freeze, revert weights."""

import logging
from typing import Any

from contracts import TradeLog, LearnerWeights, TradeOutcome

logger = logging.getLogger(__name__)


def _win_rate(logs: list[TradeLog]) -> float:
    resolved = [t for t in logs if t.filled and t.outcome != TradeOutcome.ABSTAIN]
    if not resolved:
        return 0.0
    return sum(1 for t in resolved if t.outcome == TradeOutcome.WIN) / len(resolved)


def circuit_breaker_triggered(
    current_wr: float,
    baseline_wr: float,
    config: Any,
) -> bool:
    """Return True if win rate drop exceeds threshold (AC-06)."""
    drop_pct = getattr(config.learning, "circuit_breaker_win_rate_drop_pct", 0.10)
    return baseline_wr - current_wr >= drop_pct


def should_revert(
    recent_logs: list[TradeLog],
    baseline_win_rate: float,
    config: Any,
) -> bool:
    """Check if circuit breaker should trigger: recent win rate drop >= threshold."""
    if len(recent_logs) < 20:
        return False
    wr = _win_rate(recent_logs)
    return circuit_breaker_triggered(wr, baseline_win_rate, config)
