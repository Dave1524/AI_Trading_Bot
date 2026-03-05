"""Unit tests for risk evaluator (veto precedence, approved path)."""

import pytest

from config.loader import load_config
from contracts import TradeLog
from contracts.enums import OrderIntent, TradeOutcome
from risk.evaluator import evaluate_risk
from risk.exposure import OpenPosition


def _trade(market_id: str, outcome: TradeOutcome, pnl: float, ts: float) -> TradeLog:
    return TradeLog(
        market_id=market_id,
        direction="YES",
        size=10.0,
        outcome=outcome,
        pnl_pct=pnl,
        timestamp_placed=ts,
        expected_cost_bps=50.0,
        realized_cost_bps=50.0,
        order_intent=OrderIntent.MAKER_LIMIT,
        filled=True,
        timestamp_fill=ts,
    )


@pytest.fixture
def default_config():
    return load_config()


class TestVetoPrecedence:
    def test_drawdown_veto(self, default_config):
        default_config.executor.paper_mode = False  # loss blocks only apply in live mode
        logs_24h = [_trade("m1", TradeOutcome.LOSS, -0.06, 100.0)]
        state = evaluate_risk(
            trade_logs_24h=logs_24h,
            trade_logs_15min=[],
            proposed_size_pct=0.003,
            probability=0.6,
            available_liquidity_usd=50000.0,
            capital_usd=10000.0,
            open_positions=[],
            now_ts=200.0,
            config=default_config,
        )
        assert state.status == "veto"
        assert state.reason == "drawdown_circuit_breaker"

    def test_daily_loss_veto(self, default_config):
        default_config.executor.paper_mode = False  # loss blocks only apply in live mode
        logs_24h = [_trade("m1", TradeOutcome.LOSS, -0.03, 100.0)]
        state = evaluate_risk(
            trade_logs_24h=logs_24h,
            trade_logs_15min=[],
            proposed_size_pct=0.003,
            probability=0.6,
            available_liquidity_usd=50000.0,
            capital_usd=10000.0,
            open_positions=[],
            now_ts=200.0,
            config=default_config,
        )
        assert state.status == "veto"
        assert state.reason == "daily_cap"

    def test_consecutive_loss_veto(self, default_config):
        default_config.executor.paper_mode = False  # loss blocks only apply in live mode
        logs_15min = [_trade(f"m{i}", TradeOutcome.LOSS, -0.01, 100.0 + i) for i in range(5)]
        logs_15min.reverse()
        state = evaluate_risk(
            trade_logs_24h=[],
            trade_logs_15min=logs_15min,
            proposed_size_pct=0.003,
            probability=0.6,
            available_liquidity_usd=50000.0,
            capital_usd=10000.0,
            open_positions=[],
            now_ts=200.0,
            config=default_config,
        )
        assert state.status == "veto"
        assert state.reason == "cooldown"

    def test_exposure_veto(self, default_config):
        open_positions = [OpenPosition(size_pct=0.09, timestamp_placed=0.0, time_horizon_sec=1000)]
        state = evaluate_risk(
            trade_logs_24h=[],
            trade_logs_15min=[],
            proposed_size_pct=0.05,
            probability=0.6,
            available_liquidity_usd=50000.0,
            capital_usd=10000.0,
            open_positions=open_positions,
            now_ts=100.0,
            config=default_config,
        )
        assert state.status == "veto"
        assert state.reason == "exposure"


class TestPaperModeBypass:
    """In paper mode, loss-based blocks (drawdown, daily cap, cooldown) are skipped."""

    def test_paper_mode_bypasses_daily_cap(self, default_config):
        default_config.executor.paper_mode = True
        logs_24h = [_trade("m1", TradeOutcome.LOSS, -0.03, 100.0)]
        state = evaluate_risk(
            trade_logs_24h=logs_24h,
            trade_logs_15min=[],
            proposed_size_pct=0.003,
            probability=0.6,
            available_liquidity_usd=50000.0,
            capital_usd=10000.0,
            open_positions=[],
            now_ts=200.0,
            config=default_config,
        )
        assert state.status == "approved"
        assert state.reason == "ok"


class TestApprovedPath:
    def test_all_pass_returns_approved(self, default_config):
        state = evaluate_risk(
            trade_logs_24h=[],
            trade_logs_15min=[],
            proposed_size_pct=0.003,
            probability=0.6,
            available_liquidity_usd=50000.0,
            capital_usd=10000.0,
            open_positions=[],
            now_ts=200.0,
            config=default_config,
        )
        assert state.status == "approved"
        assert state.reason == "ok"
        assert state.max_size_pct > 0
