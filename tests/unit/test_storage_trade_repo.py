"""Unit tests for storage.trade_repo."""

import time
import pytest

from contracts import TradeLog, TradeOutcome, OrderIntent, ExitReasonCode
from storage.database import DatabaseManager
from storage import trade_repo


@pytest.fixture
def db(tmp_path):
    """Create an in-memory-like temp SQLite database."""
    db_path = str(tmp_path / "test.db")
    manager = DatabaseManager(db_path)
    manager.initialize()
    return manager


@pytest.fixture
def sample_log():
    return TradeLog(
        market_id="market_abc",
        direction="YES",
        size=10.0,
        outcome=TradeOutcome.WIN,
        pnl_pct=0.02,
        timestamp_placed=1700000000.0,
        expected_cost_bps=50.0,
        realized_cost_bps=45.0,
        order_intent=OrderIntent.MAKER_LIMIT,
        filled=True,
        timestamp_fill=1700000005.0,
        setup_id="wyckoff_spring",
        exit_reason_code=ExitReasonCode.FILLED_TP,
        gas_usd=0.01,
        llm_usd=0.0,
    )


class TestInsertTrade:
    def test_insert_and_retrieve(self, db, sample_log):
        trade_repo.insert_trade(db, "t1", sample_log, volatility_regime="low")
        trades = trade_repo.get_trades_since(db, 1699000000.0)
        assert len(trades) == 1
        assert trades[0]["trade_id"] == "t1"
        assert trades[0]["market_id"] == "market_abc"
        assert trades[0]["volatility_regime"] == "low"

    def test_insert_duplicate_ignored(self, db, sample_log):
        trade_repo.insert_trade(db, "t1", sample_log)
        trade_repo.insert_trade(db, "t1", sample_log)  # Should not raise
        assert trade_repo.get_trade_count(db) == 1

    def test_btc_fields(self, db, sample_log):
        trade_repo.insert_trade(
            db, "t1", sample_log,
            btc_price_entry=50000.0,
            btc_price_exit=50100.0,
            atr_pct=0.5,
        )
        trades = trade_repo.get_trades_since(db, 0)
        assert trades[0]["btc_price_entry"] == 50000.0
        assert trades[0]["btc_price_exit"] == 50100.0
        assert trades[0]["atr_pct"] == 0.5


class TestWinRate:
    def test_basic_win_rate(self, db):
        now = time.time()
        for i in range(10):
            outcome = TradeOutcome.WIN if i < 6 else TradeOutcome.LOSS
            log = TradeLog(
                market_id=f"m{i}", direction="YES", size=10.0,
                outcome=outcome, pnl_pct=0.01 if outcome == TradeOutcome.WIN else -0.01,
                timestamp_placed=now - (10 - i), expected_cost_bps=50.0,
                realized_cost_bps=50.0, order_intent=OrderIntent.MAKER_LIMIT, filled=True,
            )
            trade_repo.insert_trade(db, f"t{i}", log)

        wr = trade_repo.get_win_rate(db)
        assert wr == pytest.approx(0.6)

    def test_win_rate_by_regime(self, db):
        now = time.time()
        for i in range(4):
            outcome = TradeOutcome.WIN if i < 3 else TradeOutcome.LOSS
            log = TradeLog(
                market_id=f"m{i}", direction="YES", size=10.0,
                outcome=outcome, pnl_pct=0.01,
                timestamp_placed=now, expected_cost_bps=50.0,
                realized_cost_bps=50.0, order_intent=OrderIntent.MAKER_LIMIT, filled=True,
            )
            trade_repo.insert_trade(db, f"t{i}", log, volatility_regime="low")

        wr = trade_repo.get_win_rate(db, regime="low")
        assert wr == pytest.approx(0.75)

    def test_empty_returns_zero(self, db):
        assert trade_repo.get_win_rate(db) == 0.0


class TestPerformanceQueries:
    def test_performance_by_hour(self, db):
        now = time.time()
        log = TradeLog(
            market_id="m1", direction="YES", size=10.0,
            outcome=TradeOutcome.WIN, pnl_pct=0.01,
            timestamp_placed=now, expected_cost_bps=50.0,
            realized_cost_bps=50.0, order_intent=OrderIntent.MAKER_LIMIT, filled=True,
        )
        trade_repo.insert_trade(db, "t1", log)
        result = trade_repo.get_performance_by_hour(db)
        assert len(result) >= 1

    def test_performance_by_regime(self, db):
        now = time.time()
        log = TradeLog(
            market_id="m1", direction="YES", size=10.0,
            outcome=TradeOutcome.WIN, pnl_pct=0.01,
            timestamp_placed=now, expected_cost_bps=50.0,
            realized_cost_bps=50.0, order_intent=OrderIntent.MAKER_LIMIT, filled=True,
        )
        trade_repo.insert_trade(db, "t1", log, volatility_regime="medium")
        result = trade_repo.get_performance_by_regime(db)
        assert len(result) == 1
        assert result[0]["volatility_regime"] == "medium"

    def test_performance_by_setup(self, db):
        now = time.time()
        log = TradeLog(
            market_id="m1", direction="YES", size=10.0,
            outcome=TradeOutcome.WIN, pnl_pct=0.01,
            timestamp_placed=now, expected_cost_bps=50.0,
            realized_cost_bps=50.0, order_intent=OrderIntent.MAKER_LIMIT, filled=True,
            setup_id="wyckoff_spring",
        )
        trade_repo.insert_trade(db, "t1", log)
        result = trade_repo.get_performance_by_setup(db)
        assert len(result) == 1
        assert result[0]["setup_id"] == "wyckoff_spring"
