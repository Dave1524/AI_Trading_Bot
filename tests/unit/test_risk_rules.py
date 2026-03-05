"""Unit tests for risk rules: daily loss cap and drawdown circuit breaker (Phase 3 gate 5)."""

import pytest

from config.loader import load_config
from contracts import TradeLog
from contracts.enums import OrderIntent, TradeOutcome
from risk.evaluator import evaluate_risk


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


class TestDailyLossCap:
    """Risk enforces daily loss cap (3% -> veto)."""

    def test_daily_loss_at_cap_veto(self):
        config = load_config()
        config.executor.paper_mode = False  # loss blocks only apply in live mode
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
            config=config,
        )
        assert state.status == "veto"
        assert state.reason == "daily_cap"


class TestDrawdownCircuitBreaker:
    """Risk enforces drawdown circuit breaker (24h > 5% -> veto)."""

    def test_drawdown_above_breaker_veto(self):
        config = load_config()
        config.executor.paper_mode = False  # loss blocks only apply in live mode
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
            config=config,
        )
        assert state.status == "veto"
        assert state.reason == "drawdown_circuit_breaker"
