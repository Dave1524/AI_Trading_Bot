"""STRAT-005: Integration tests for metrics pipeline — trade log + config -> all metrics."""

import time

import pytest
from contracts import TradeLog, TradeOutcome, OrderIntent

from metrics import compute_all_metrics, AllMetrics
from redis_layer.keys import trade_log as trade_log_key, learner_health
from risk.trade_log_reader import get_trade_logs_since


def _make_log(
    outcome: TradeOutcome,
    ts: float,
    gas_usd: float = 0.002,
    llm_usd: float = 0.0,
    expected_cost_bps: float = 50.0,
) -> TradeLog:
    return TradeLog(
        market_id="m1",
        direction="YES",
        size=1.0,
        outcome=outcome,
        pnl_pct=0.01 if outcome == TradeOutcome.WIN else -0.01,
        timestamp_placed=ts,
        expected_cost_bps=expected_cost_bps,
        realized_cost_bps=expected_cost_bps,
        order_intent=OrderIntent.MAKER_LIMIT,
        filled=True,
        timestamp_fill=ts,
        gas_usd=gas_usd,
        llm_usd=llm_usd,
    )


class TestMetricsPipeline:
    """Pipeline: trade log + config -> all metric entities populated."""

    def test_compute_all_metrics_populates_all_entities(self, redis_ops, default_config):
        """Seed Redis with trade logs and learner health; run compute_all_metrics; assert all populated."""
        now = time.time()
        # 20 trades in last 7d (for cost), 20 in 24h (for daily), 20 in 30d
        for i in range(20):
            log = _make_log(
                TradeOutcome.WIN if i % 2 == 0 else TradeOutcome.LOSS,
                ts=now - (20 - i) * 3600,
            )
            redis_ops.hash_set(
                trade_log_key(f"trade-{i}"),
                log.to_redis_hash(),
            )
        # Learner health with baseline
        import json
        redis_ops.string_set(
            learner_health(),
            json.dumps({"baseline_win_rate": 0.53, "frozen": False}),
        )

        all_m = compute_all_metrics(
            redis_ops,
            default_config,
            now,
            unrecoverable_errors_count=0,
        )

        assert isinstance(all_m, AllMetrics)
        assert all_m.win_rate.trades_count == 20
        assert all_m.win_rate.period_start <= all_m.win_rate.period_end
        assert all_m.profitability.period == "first_30_days"
        assert all_m.cost_per_trade.rolling_7d_avg_usd >= 0
        assert all_m.learning_improvement.baseline_win_rate_pct == 53.0
        assert all_m.reliability.simulated_trades_count == 20
        assert all_m.daily_trades.daily_trade_cap == default_config.playbook.daily_trade_cap

    def test_compute_all_metrics_empty_logs_returns_safe_defaults(self, redis_ops, default_config):
        """No trade logs -> all metrics have safe defaults, no exception."""
        now = time.time()
        all_m = compute_all_metrics(
            redis_ops,
            default_config,
            now,
            learner_health_dict={"baseline_win_rate": 0.53},
        )
        assert all_m.win_rate.trades_count == 0
        assert all_m.win_rate.target_met is False
        assert all_m.cost_per_trade.target_met is False
        assert all_m.reliability.gate_passed is False
