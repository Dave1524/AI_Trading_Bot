"""STRAT-005: Unit tests for success metrics (Phase 6 gate 2, gate 4)."""

import pytest
from contracts import (
    TradeLog,
    TradeOutcome,
    OrderIntent,
    WinRateMetric,
    CostPerTradeMetric,
    LearningImprovementMetric,
    ReliabilityMetric,
    DailyTradesMetric,
    ProfitabilityMetric,
)
from edge_model.break_even import p_break_even

from metrics.win_rate import compute_win_rate_metric, MIN_TRADES_WIN_RATE
from metrics.cost_per_trade import compute_cost_per_trade_metric, COST_PER_TRADE_TARGET_USD
from metrics.learning_improvement import (
    compute_learning_improvement_metric,
    MIN_TRADES_LEARNING,
    LEARNING_IMPROVEMENT_TARGET_PCT,
)
from metrics.reliability import compute_reliability_metric, RELIABILITY_MIN_TRADES
from metrics.daily_trades import compute_daily_trades_metric
from metrics.profitability import compute_profitability_metric


def _make_log(
    outcome: TradeOutcome,
    expected_cost_bps: float = 50.0,
    gas_usd: float = 0.0,
    llm_usd: float = 0.0,
    pnl_pct: float = 0.01,
    size: float = 1.0,
    ts: float = 1700000000.0,
) -> TradeLog:
    return TradeLog(
        market_id="m1",
        direction="YES",
        size=size,
        outcome=outcome,
        pnl_pct=pnl_pct if outcome == TradeOutcome.WIN else -0.01,
        timestamp_placed=ts,
        expected_cost_bps=expected_cost_bps,
        realized_cost_bps=expected_cost_bps,
        order_intent=OrderIntent.MAKER_LIMIT,
        filled=True,
        timestamp_fill=ts,
        gas_usd=gas_usd,
        llm_usd=llm_usd,
    )


class TestWinRateMetric:
    """AC-01: Win rate vs break-even; target_met only if 1000+ trades and win_rate > break_even."""

    def test_win_rate_target_met_when_above_break_even_and_1000_trades(self):
        payoff = 0.9
        cost_bps = 50.0
        break_even = p_break_even(cost_bps, payoff)
        # Need > break_even wins; e.g. 540 wins out of 1000 when break_even ~0.53
        n = MIN_TRADES_WIN_RATE
        wins = int(n * break_even) + 10
        logs = [
            _make_log(TradeOutcome.WIN, expected_cost_bps=cost_bps, ts=1700000000.0 + i)
            for i in range(wins)
        ] + [
            _make_log(TradeOutcome.LOSS, expected_cost_bps=cost_bps, ts=1700000000.0 + wins + i)
            for i in range(n - wins)
        ]
        m = compute_win_rate_metric(logs, 1700000000.0, 1700000000.0 + n, payoff)
        assert m.trades_count == n
        assert m.wins_count == wins
        assert m.win_rate_pct > m.break_even_rate_pct
        assert m.target_met is True

    def test_win_rate_target_not_met_until_1000_trades(self):
        payoff = 0.9
        logs = [
            _make_log(TradeOutcome.WIN, expected_cost_bps=50.0, ts=1700000000.0 + i)
            for i in range(600)
        ] + [
            _make_log(TradeOutcome.LOSS, expected_cost_bps=50.0, ts=1700000000.0 + 600 + i)
            for i in range(400)
        ]
        assert len(logs) == 1000
        m = compute_win_rate_metric(logs, 1700000000.0, 1700000000.0 + 1000, payoff)
        assert m.trades_count == 1000
        assert m.win_rate_pct == 60.0
        assert m.break_even_rate_pct == pytest.approx(53.16, rel=0.01)
        assert m.target_met is True

    def test_win_rate_target_not_met_when_below_break_even(self):
        payoff = 0.9
        cost_bps = 50.0
        n = MIN_TRADES_WIN_RATE
        wins = int(n * p_break_even(cost_bps, payoff)) - 20
        logs = [
            _make_log(TradeOutcome.WIN, expected_cost_bps=cost_bps, ts=1700000000.0 + i)
            for i in range(wins)
        ] + [
            _make_log(TradeOutcome.LOSS, expected_cost_bps=cost_bps, ts=1700000000.0 + wins + i)
            for i in range(n - wins)
        ]
        m = compute_win_rate_metric(logs, 1700000000.0, 1700000000.0 + n, payoff)
        assert m.trades_count == n
        assert m.win_rate_pct < m.break_even_rate_pct
        assert m.target_met is False

    def test_win_rate_empty_logs(self):
        m = compute_win_rate_metric([], 0.0, 1.0, 0.9)
        assert m.trades_count == 0
        assert m.target_met is False


class TestCostPerTradeMetric:
    """AC-03: Rolling 7d average < $0.005."""

    def test_cost_per_trade_target_met_when_under_threshold(self):
        # 10 trades, each gas_usd=0.002, llm_usd=0 -> avg 0.002
        logs = [
            _make_log(TradeOutcome.WIN, gas_usd=0.002, llm_usd=0.0, ts=1700000000.0 + i)
            for i in range(10)
        ]
        m = compute_cost_per_trade_metric(logs)
        assert m.rolling_7d_avg_usd == pytest.approx(0.002)
        assert m.gas_cost_usd == pytest.approx(0.02)
        assert m.llm_cost_usd == 0.0
        assert m.target_met is True

    def test_cost_per_trade_target_not_met_when_over_threshold(self):
        logs = [
            _make_log(TradeOutcome.WIN, gas_usd=0.006, llm_usd=0.0, ts=1700000000.0 + i)
            for i in range(5)
        ]
        m = compute_cost_per_trade_metric(logs)
        assert m.rolling_7d_avg_usd == 0.006
        assert m.target_met is False

    def test_cost_per_trade_boundary_exactly_0_005_not_met(self):
        logs = [
            _make_log(TradeOutcome.WIN, gas_usd=0.005, llm_usd=0.0, ts=1700000000.0 + i)
            for i in range(5)
        ]
        m = compute_cost_per_trade_metric(logs)
        assert m.rolling_7d_avg_usd == 0.005
        assert m.target_met is False  # spec: < $0.005

    def test_cost_per_trade_empty_logs(self):
        m = compute_cost_per_trade_metric([])
        assert m.rolling_7d_avg_usd == 0.0
        assert m.target_met is False


class TestLearningImprovementMetric:
    """AC-04: +2% win rate over baseline after 500+ trades."""

    def test_learning_improvement_target_met_when_delta_geq_2_percent(self):
        baseline_pct = 52.0
        # 54% current -> +2%
        n = MIN_TRADES_LEARNING
        wins = int(n * 0.54)
        logs = [
            _make_log(TradeOutcome.WIN, ts=1700000000.0 + i) for i in range(wins)
        ] + [
            _make_log(TradeOutcome.LOSS, ts=1700000000.0 + wins + i)
            for i in range(n - wins)
        ]
        m = compute_learning_improvement_metric(logs, baseline_pct)
        assert m.trades_count_since_baseline == n
        assert m.baseline_win_rate_pct == 52.0
        assert m.current_win_rate_pct == pytest.approx(54.0, rel=0.1)
        assert m.delta_pct >= LEARNING_IMPROVEMENT_TARGET_PCT
        assert m.target_met is True

    def test_learning_improvement_target_not_met_until_500_trades(self):
        logs = [_make_log(TradeOutcome.WIN, ts=1700000000.0 + i) for i in range(400)]
        m = compute_learning_improvement_metric(logs, 50.0)
        assert m.trades_count_since_baseline == 400
        assert m.target_met is False

    def test_learning_improvement_delta_below_2_percent(self):
        baseline_pct = 53.0
        n = MIN_TRADES_LEARNING
        wins = int(n * 0.54)  # 54% -> +1%
        logs = [
            _make_log(TradeOutcome.WIN, ts=1700000000.0 + i) for i in range(wins)
        ] + [
            _make_log(TradeOutcome.LOSS, ts=1700000000.0 + wins + i)
            for i in range(n - wins)
        ]
        m = compute_learning_improvement_metric(logs, baseline_pct)
        assert m.delta_pct == pytest.approx(1.0, rel=0.5)
        assert m.target_met is False


class TestReliabilityMetric:
    """AC-05: Pre-live gate — 0 unrecoverable errors in 100+ trades."""

    def test_reliability_gate_passed_when_zero_errors_and_100_trades(self):
        m = compute_reliability_metric(
            simulated_trades_count=100,
            unrecoverable_errors_count=0,
        )
        assert m.gate_passed is True

    def test_reliability_gate_failed_when_one_error(self):
        m = compute_reliability_metric(
            simulated_trades_count=100,
            unrecoverable_errors_count=1,
        )
        assert m.gate_passed is False

    def test_reliability_gate_failed_when_fewer_than_100_trades(self):
        m = compute_reliability_metric(
            simulated_trades_count=99,
            unrecoverable_errors_count=0,
        )
        assert m.gate_passed is False


class TestDailyTradesMetric:
    """FR-07: daily_trades_count vs cap."""

    def test_daily_trades_target_met_when_count_le_cap(self):
        m = compute_daily_trades_metric(daily_trades_count=30, daily_trade_cap=50)
        assert m.target_met is True

    def test_daily_trades_target_not_met_when_over_cap(self):
        m = compute_daily_trades_metric(daily_trades_count=51, daily_trade_cap=50)
        assert m.target_met is False


class TestProfitabilityMetric:
    """AC-02: Net P&L after costs > 0 in first 30 days."""

    def test_profitability_target_met_when_net_positive(self):
        logs = [
            _make_log(TradeOutcome.WIN, pnl_pct=0.02, size=1.0, gas_usd=0.001, llm_usd=0.0),
            _make_log(TradeOutcome.LOSS, pnl_pct=-0.01, size=1.0, gas_usd=0.001, llm_usd=0.0),
        ]
        m = compute_profitability_metric(logs, "first_30_days", notional_per_trade_usd=100.0)
        # PnL = 0.02*1*100 + (-0.01)*1*100 = 2 - 1 = 1; costs = 0.002; net = 1 - 0.002 > 0
        assert m.net_pnl_usd == pytest.approx(1.0)
        assert m.total_costs_usd == pytest.approx(0.002)
        assert m.target_met is True
