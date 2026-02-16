"""STRAT-005 FR-04, AC-04: Learning improvement +2% win rate over baseline after 500+ trades."""

from contracts import TradeLog, LearningImprovementMetric

MIN_TRADES_LEARNING = 500
LEARNING_IMPROVEMENT_TARGET_PCT = 2.0


def compute_learning_improvement_metric(
    logs: list[TradeLog],
    baseline_win_rate_pct: float,
) -> LearningImprovementMetric:
    """Current win rate over logs vs baseline; target_met only if delta >= 2% and 500+ trades.
    Baseline comes from learner:health (fixed at last calibration)."""
    n = len(logs)
    if n < MIN_TRADES_LEARNING:
        return LearningImprovementMetric(
            baseline_win_rate_pct=baseline_win_rate_pct,
            current_win_rate_pct=0.0,
            delta_pct=0.0,
            trades_count_since_baseline=n,
            target_met=False,
        )
    wins = sum(1 for t in logs if t.outcome.value == "win")
    current_pct = (wins / n) * 100.0
    delta_pct = current_pct - baseline_win_rate_pct
    target_met = delta_pct >= LEARNING_IMPROVEMENT_TARGET_PCT
    return LearningImprovementMetric(
        baseline_win_rate_pct=baseline_win_rate_pct,
        current_win_rate_pct=current_pct,
        delta_pct=delta_pct,
        trades_count_since_baseline=n,
        target_met=target_met,
    )
