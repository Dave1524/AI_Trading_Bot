"""Unit tests for executor trade log builder and Redis write (AC-05)."""

import pytest
from contracts import TradeLog, OrderIntent, TradeOutcome
from redis_layer.keys import trade_log as trade_log_key

from executor.trade_log_writer import build_trade_log, write_trade_log_to_redis


class TestBuildTradeLog:
    """Build TradeLog with all SPEC-000 §5.1 fields."""

    def test_build_produces_trade_log(self):
        log = build_trade_log(
            market_id="m1",
            direction="YES",
            size=0.003,
            outcome=TradeOutcome.WIN,
            pnl_pct=0.01,
            timestamp_placed=1700000000.0,
            expected_cost_bps=50.0,
            realized_cost_bps=45.0,
            order_intent=OrderIntent.MAKER_LIMIT,
            filled=True,
            timestamp_fill=1700000005.0,
        )
        assert isinstance(log, TradeLog)
        assert log.market_id == "m1"
        assert log.direction == "YES"
        assert log.outcome == TradeOutcome.WIN
        assert log.expected_cost_bps == 50.0
        assert log.realized_cost_bps == 45.0
        assert log.filled is True
        assert log.timestamp_fill == 1700000005.0

    def test_build_with_market_slug(self):
        """PR D: build_trade_log accepts market_slug."""
        log = build_trade_log(
            market_id="cond_123",
            direction="YES",
            size=0.003,
            outcome=TradeOutcome.WIN,
            pnl_pct=0.01,
            timestamp_placed=1700000000.0,
            expected_cost_bps=50.0,
            realized_cost_bps=45.0,
            order_intent=OrderIntent.MAKER_LIMIT,
            filled=True,
            timestamp_fill=1700000005.0,
            market_slug="btc-updown-5m",
        )
        assert log.market_slug == "btc-updown-5m"

    def test_round_trip_to_redis_hash(self):
        log = build_trade_log(
            market_id="m2",
            direction="NO",
            size=0.002,
            outcome=TradeOutcome.LOSS,
            pnl_pct=-0.01,
            timestamp_placed=1700000010.0,
            expected_cost_bps=60.0,
            realized_cost_bps=60.0,
            order_intent=OrderIntent.TAKER_MARKET,
            filled=True,
            timestamp_fill=None,
        )
        data = log.to_redis_hash()
        restored = TradeLog.from_redis_hash(data)
        assert restored.market_id == log.market_id
        assert restored.direction == log.direction
        assert restored.outcome == log.outcome
        assert restored.expected_cost_bps == log.expected_cost_bps
        assert restored.realized_cost_bps == log.realized_cost_bps
        assert restored.filled == log.filled
        assert restored.timestamp_fill is None


class TestWriteTradeLogToRedis:
    """Writer writes to trade:log:{trade_id}."""

    def test_writes_hash_to_redis(self, redis_ops):
        log = build_trade_log(
            market_id="m1",
            direction="YES",
            size=0.003,
            outcome=TradeOutcome.WIN,
            pnl_pct=0.01,
            timestamp_placed=1700000000.0,
            expected_cost_bps=50.0,
            realized_cost_bps=50.0,
            order_intent=OrderIntent.MAKER_LIMIT,
            filled=True,
            timestamp_fill=1700000005.0,
        )
        write_trade_log_to_redis(redis_ops, "trade-1", log)
        key = trade_log_key("trade-1")
        data = redis_ops.hash_get(key)
        assert data["market_id"] == "m1"
        assert data["outcome"] == TradeOutcome.WIN.value
        assert float(data["expected_cost_bps"]) == 50.0
        assert data["filled"] == "1"
