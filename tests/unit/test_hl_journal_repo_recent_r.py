"""Unit tests for journal_repo.get_recent_realized_r (hl-kelly-sizing-estimator brief)."""

from __future__ import annotations

import pytest

from exits.trade_journal import ClosedTrade
from storage import hl_fills_repo, journal_repo
from storage.database import DatabaseManager


@pytest.fixture
def journal_db() -> DatabaseManager:
    db = DatabaseManager(":memory:")
    hl_fills_repo.initialize_journal(db)
    return db


def _closed(
    trade_id: str,
    *,
    setup_id: str = "trend_continuation",
    realized_R: float = 1.0,
    exit_ts_ms: int = 1_000,
    exit_reason: str = "stop_hit",
    time_in_trade_sec: float = 100.0,
    variant: str = "live",
) -> ClosedTrade:
    return ClosedTrade(
        trade_id=trade_id,
        symbol="BTC",
        side="LONG",
        entry_px=50_000.0,
        exit_px=51_000.0,
        entry_ts_ms=0,
        exit_ts_ms=exit_ts_ms,
        time_in_trade_sec=time_in_trade_sec,
        capital_usd=10_000.0,
        risk_pct=0.01,
        r_unit=500.0,
        realized_R=realized_R,
        mae_R=-0.5,
        mfe_R=1.5,
        exit_reason=exit_reason,
        regime="TRENDING",
        setup_id=setup_id,
        variant=variant,
    )


def test_filters_by_setup_id(journal_db: DatabaseManager) -> None:
    journal_repo.insert_journal_entry(
        journal_db, _closed("a", setup_id="trend_continuation", realized_R=1.0)
    )
    journal_repo.insert_journal_entry(
        journal_db, _closed("b", setup_id="range_reversion", realized_R=2.0)
    )
    journal_db.commit()

    series = journal_repo.get_recent_realized_r(journal_db, "trend_continuation", 10)
    assert series == [1.0]


def test_excludes_non_live_variant(journal_db: DatabaseManager) -> None:
    journal_repo.insert_journal_entry(
        journal_db, _closed("live1", realized_R=1.0, variant="live")
    )
    journal_repo.insert_journal_entry(
        journal_db, _closed("shadow1", realized_R=9.0, variant="shadow_trail")
    )
    journal_db.commit()

    series = journal_repo.get_recent_realized_r(journal_db, "trend_continuation", 10)
    assert series == [1.0]


def test_excludes_short_reversal_churn(journal_db: DatabaseManager) -> None:
    journal_repo.insert_journal_entry(
        journal_db,
        _closed("churn", realized_R=0.0, exit_reason="reversal_signal", time_in_trade_sec=2.0),
    )
    journal_repo.insert_journal_entry(
        journal_db,
        _closed("real", realized_R=1.0, exit_reason="reversal_signal", time_in_trade_sec=100.0),
    )
    journal_db.commit()

    series = journal_repo.get_recent_realized_r(journal_db, "trend_continuation", 10)
    assert series == [1.0]


def test_orders_most_recent_first_and_respects_limit(journal_db: DatabaseManager) -> None:
    journal_repo.insert_journal_entry(journal_db, _closed("a", realized_R=1.0, exit_ts_ms=1_000))
    journal_repo.insert_journal_entry(journal_db, _closed("b", realized_R=2.0, exit_ts_ms=2_000))
    journal_repo.insert_journal_entry(journal_db, _closed("c", realized_R=3.0, exit_ts_ms=3_000))
    journal_db.commit()

    series = journal_repo.get_recent_realized_r(journal_db, "trend_continuation", 2)
    assert series == [3.0, 2.0]


def test_empty_when_no_rows(journal_db: DatabaseManager) -> None:
    assert journal_repo.get_recent_realized_r(journal_db, "trend_continuation", 10) == []
