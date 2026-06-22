"""Backtest journal bridge — ClosedTrade R accounting + variant isolation (test plan #4)."""

from __future__ import annotations

import pytest

from backtest.journal_bridge import build_closed_trade, record_backtest_trade
from domain.types import Side
from exits.trade_journal import ClosedTrade
from storage import hl_fills_repo, journal_repo
from storage.database import DatabaseManager


@pytest.fixture
def journal_db() -> DatabaseManager:
    db = DatabaseManager(":memory:")
    hl_fills_repo.initialize_journal(db)
    return db


def _long_trade() -> ClosedTrade:
    return build_closed_trade(
        trade_id="bt-1",
        symbol="BTC",
        side=Side.LONG,
        entry_px=50_000.0,
        exit_px=51_000.0,
        stop_px=49_000.0,
        entry_ts_ms=0,
        exit_ts_ms=60_000,
        capital_usd=10_000.0,
        risk_pct=0.005,
        mae_px=-200.0,
        mfe_px=1_500.0,
        exit_reason="target_hit",
        regime="RANGE",
        setup_id="hl_v_reversal",
    )


def test_long_r_accounting() -> None:
    trade = _long_trade()
    assert trade.r_unit == 1_000.0
    assert trade.realized_R == pytest.approx(1.0)
    assert trade.mae_R == pytest.approx(-0.2)
    assert trade.mfe_R == pytest.approx(1.5)
    assert trade.variant == "bt_yahoo"


def test_short_realized_r_is_side_adjusted() -> None:
    trade = build_closed_trade(
        trade_id="bt-2",
        symbol="ETH",
        side=Side.SHORT,
        entry_px=2_000.0,
        exit_px=1_900.0,
        stop_px=2_100.0,
        entry_ts_ms=0,
        exit_ts_ms=60_000,
        capital_usd=10_000.0,
        risk_pct=0.005,
        mae_px=-50.0,
        mfe_px=120.0,
        exit_reason="target_hit",
        regime="RANGE",
        setup_id="hl_mean_reversion",
    )
    assert trade.r_unit == 100.0
    assert trade.realized_R == pytest.approx(1.0)  # short won as price fell


def test_round_trip_through_scorecard(journal_db: DatabaseManager) -> None:
    record_backtest_trade(journal_db, _long_trade())

    rows = journal_repo.get_scorecard_rows(journal_db, variant="bt_yahoo")
    assert len(rows) == 1
    assert rows[0]["setup_id"] == "hl_v_reversal"
    assert rows[0]["regime"] == "RANGE"
    assert rows[0]["count"] == 1


def test_backtest_rows_do_not_pollute_live(journal_db: DatabaseManager) -> None:
    record_backtest_trade(journal_db, _long_trade())
    journal_repo.insert_journal_entry(
        journal_db,
        ClosedTrade(
            trade_id="live-1",
            symbol="BTC",
            side="LONG",
            entry_px=50_000.0,
            exit_px=49_500.0,
            entry_ts_ms=0,
            exit_ts_ms=10,
            time_in_trade_sec=1.0,
            capital_usd=10_000.0,
            risk_pct=0.01,
            r_unit=500.0,
            realized_R=-1.0,
            mae_R=-1.0,
            mfe_R=0.0,
            exit_reason="stop_hit",
            regime="TRENDING",
            setup_id="hl_trend_continuation",
            variant="live",
        ),
    )
    journal_db.commit()

    live_rows = journal_repo.get_scorecard_rows(journal_db, variant="live")
    bt_rows = journal_repo.get_scorecard_rows(journal_db, variant="bt_yahoo")
    assert [r["setup_id"] for r in live_rows] == ["hl_trend_continuation"]
    assert [r["setup_id"] for r in bt_rows] == ["hl_v_reversal"]


def test_idempotent_on_trade_id_variant(journal_db: DatabaseManager) -> None:
    record_backtest_trade(journal_db, _long_trade())
    record_backtest_trade(journal_db, _long_trade())  # same (trade_id, variant)
    rows = journal_repo.get_scorecard_rows(journal_db, variant="bt_yahoo")
    assert rows[0]["count"] == 1
