"""Unit tests for SQLite trade-log aggregation/filter queries."""

import time

from contracts import ExitReasonCode, OrderIntent, TradeLog, TradeOutcome
from storage import trade_repo
from storage.database import DatabaseManager


def _insert_synthetic_trade(
    db: DatabaseManager,
    trade_id: str,
    market_id: str,
    market_slug: str | None,
    setup_id: str,
    exit_reason: ExitReasonCode,
    outcome: TradeOutcome,
    pnl_pct: float,
    ts: float,
) -> None:
    log = TradeLog(
        market_id=market_id,
        market_slug=market_slug,
        direction="YES",
        size=10.0,
        outcome=outcome,
        pnl_pct=pnl_pct,
        timestamp_placed=ts,
        expected_cost_bps=50.0,
        realized_cost_bps=50.0,
        order_intent=OrderIntent.MAKER_LIMIT,
        filled=True,
        timestamp_fill=ts + 5.0,
        setup_id=setup_id,
        exit_reason_code=exit_reason,
        gas_usd=0.01,
        llm_usd=0.0,
    )
    trade_repo.insert_trade(db, trade_id, log, simulated=True)


def _seed_trades(db: DatabaseManager) -> None:
    now = time.time()
    market_slugs = ["btc-1h", "eth-4h", "sol-1d"]
    setup_ids = ["wyckoff_spring", "upthrust", "bos_retest", "odds_lag"]
    exit_reasons = [
        ExitReasonCode.FILLED_TP,
        ExitReasonCode.FILLED_SL,
        ExitReasonCode.TIME_STOP,
        ExitReasonCode.INVALIDATION,
        ExitReasonCode.MANUAL,
    ]
    outcomes = [TradeOutcome.WIN, TradeOutcome.LOSS, TradeOutcome.WIN, TradeOutcome.LOSS]

    for i in range(20):
        _insert_synthetic_trade(
            db=db,
            trade_id=f"t{i}",
            market_id=f"market_{i % 3}",
            market_slug=market_slugs[i % 3],
            setup_id=setup_ids[i % 4],
            exit_reason=exit_reasons[i % 5],
            outcome=outcomes[i % 4],
            pnl_pct=0.01 if outcomes[i % 4] == TradeOutcome.WIN else -0.01,
            ts=now - (100 - i),
        )


def test_get_trades_by_market_returns_grouped_rows(tmp_path) -> None:
    db = DatabaseManager(str(tmp_path / "agg-market.db"))
    db.initialize()
    _seed_trades(db)

    rows = trade_repo.get_trades_by_market(db)

    assert len(rows) == 3
    assert sum(r["trade_count"] for r in rows) == 20


def test_get_trades_by_setup_returns_grouped_rows(tmp_path) -> None:
    db = DatabaseManager(str(tmp_path / "agg-setup.db"))
    db.initialize()
    _seed_trades(db)

    rows = trade_repo.get_trades_by_setup_summary(db)

    assert len(rows) == 4
    assert sum(r["trade_count"] for r in rows) == 20


def test_get_trades_by_exit_reason_returns_grouped_rows(tmp_path) -> None:
    db = DatabaseManager(str(tmp_path / "agg-exit.db"))
    db.initialize()
    _seed_trades(db)

    rows = trade_repo.get_trades_by_exit_reason(db)

    assert len(rows) == 5
    assert sum(r["count"] for r in rows) == 20


def test_get_trades_filtered_outcome_and_pagination(tmp_path) -> None:
    db = DatabaseManager(str(tmp_path / "agg-filter.db"))
    db.initialize()
    _seed_trades(db)

    win_rows, total_wins = trade_repo.get_trades_filtered(db, outcome="win", offset=0, limit=200)
    assert total_wins > 0
    assert all(r["outcome"] == "win" for r in win_rows)

    page_one, total = trade_repo.get_trades_filtered(db, offset=0, limit=5)
    page_two, total_again = trade_repo.get_trades_filtered(db, offset=5, limit=5)
    assert len(page_one) == 5
    assert len(page_two) == 5
    assert total == total_again
