"""STRAT-005: Single entry point to compute all success metrics."""

import json
from dataclasses import dataclass
from typing import Any

from redis_layer.keys import learner_health
from redis_layer.operations import RedisOperations
from risk.trade_log_reader import get_trade_logs_since

from contracts import (
    CostPerTradeMetric,
    DailyTradesMetric,
    LearningImprovementMetric,
    ProfitabilityMetric,
    ReliabilityMetric,
    WinRateMetric,
)
from metrics.cost_per_trade import compute_cost_per_trade_metric
from metrics.daily_trades import compute_daily_trades_metric
from metrics.learning_improvement import compute_learning_improvement_metric
from metrics.profitability import compute_profitability_metric
from metrics.reliability import compute_reliability_metric
from metrics.win_rate import compute_win_rate_metric

# Windows in seconds
SEC_PER_DAY = 24 * 3600
ROLLING_7_DAYS_SEC = 7 * SEC_PER_DAY
FIRST_30_DAYS_SEC = 30 * SEC_PER_DAY


@dataclass
class AllMetrics:
    """All STRAT-005 success metrics for dashboard or export."""

    win_rate: WinRateMetric
    profitability: ProfitabilityMetric
    cost_per_trade: CostPerTradeMetric
    learning_improvement: LearningImprovementMetric
    reliability: ReliabilityMetric
    daily_trades: DailyTradesMetric


def _get_learner_health(redis_ops: RedisOperations) -> dict[str, Any]:
    """Read learner:health JSON; return dict with baseline_win_rate."""
    try:
        raw = redis_ops.string_get(learner_health())  # key from redis_layer.keys
        if raw:
            return json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        pass
    return {"baseline_win_rate": 0.53}


def compute_all_metrics(
    redis_ops: RedisOperations,
    config: Any,
    period_end_ts: float,
    *,
    learner_health_dict: dict[str, Any] | None = None,
    unrecoverable_errors_count: int = 0,
    notional_per_trade_usd: float = 1.0,
) -> AllMetrics:
    """Compute all success metrics from trade log and config.

    Caller may pass learner_health_dict (from learner:health); otherwise read from Redis.
    unrecoverable_errors_count is from run (e.g. 0 when test_reliability passes).
    """
    if learner_health_dict is None:
        learner_health_dict = _get_learner_health(redis_ops)
    baseline_win_rate = float(learner_health_dict.get("baseline_win_rate", 0.53))
    payoff_fraction = getattr(config.cost_model, "payoff_fraction", 0.9)
    daily_trade_cap = getattr(config.playbook, "daily_trade_cap", 50)

    # Logs: fetch enough for 30d (profitability), 7d (cost), and full window for win rate / learning
    since_30d = period_end_ts - FIRST_30_DAYS_SEC
    since_7d = period_end_ts - ROLLING_7_DAYS_SEC
    since_24h = period_end_ts - SEC_PER_DAY

    logs_30d = get_trade_logs_since(redis_ops, since_30d, max_keys=2000)
    logs_7d = [t for t in logs_30d if t.timestamp_placed >= since_7d]
    logs_24h = [t for t in logs_30d if t.timestamp_placed >= since_24h]

    # Period for win rate: use last 30d window (or full if fewer trades)
    period_start = min((t.timestamp_placed for t in logs_30d), default=period_end_ts)
    win_rate = compute_win_rate_metric(
        logs_30d, period_start, period_end_ts, payoff_fraction
    )
    profitability = compute_profitability_metric(
        logs_30d, "first_30_days", notional_per_trade_usd
    )
    cost_per_trade = compute_cost_per_trade_metric(logs_7d)
    learning_improvement = compute_learning_improvement_metric(
        logs_30d, baseline_win_rate * 100.0
    )
    reliability = compute_reliability_metric(
        simulated_trades_count=len(logs_30d),
        unrecoverable_errors_count=unrecoverable_errors_count,
    )
    daily_trades = compute_daily_trades_metric(
        daily_trades_count=len(logs_24h),
        daily_trade_cap=daily_trade_cap,
    )

    return AllMetrics(
        win_rate=win_rate,
        profitability=profitability,
        cost_per_trade=cost_per_trade,
        learning_improvement=learning_improvement,
        reliability=reliability,
        daily_trades=daily_trades,
    )
