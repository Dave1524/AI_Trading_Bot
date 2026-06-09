"""Unit tests for hl_trade_journal SQLite persistence (hl-exit-01 brief)."""

from __future__ import annotations

import pytest

from exits.trade_journal import ClosedTrade
from storage import hl_fills_repo, journal_repo
from storage.database import DatabaseManager

_EXPECTED_COLUMNS = {
    "id", "trade_id", "symbol", "side", "entry_px", "exit_px", "entry_ts_ms",
    "exit_ts_ms", "time_in_trade_sec", "capital_usd", "risk_pct", "r_unit",
    "realized_R", "mae_R", "mfe_R", "exit_reason", "regime", "setup_id", "created_at",
}


@pytest.fixture
def journal_db() -> DatabaseManager:
    db = DatabaseManager(":memory:")
    hl_fills_repo.initialize_journal(db)
    return db


def _closed(
    trade_id: str,
    *,
    setup_id: str | None = "trend_continuation",
    regime: str | None = "TRENDING",
    realized_R: float = 1.0,
    mae_R: float = -0.5,
    mfe_R: float = 1.5,
    exit_ts_ms: int = 1_000,
) -> ClosedTrade:
    return ClosedTrade(
        trade_id=trade_id,
        symbol="BTC",
        side="LONG",
        entry_px=50_000.0,
        exit_px=51_000.0,
        entry_ts_ms=0,
        exit_ts_ms=exit_ts_ms,
        time_in_trade_sec=5.0,
        capital_usd=10_000.0,
        risk_pct=0.01,
        r_unit=500.0,
        realized_R=realized_R,
        mae_R=mae_R,
        mfe_R=mfe_R,
        exit_reason="reversal_signal",
        regime=regime,
        setup_id=setup_id,
    )


# --- table init ---------------------------------------------------------------


def test_initialize_creates_table(journal_db: DatabaseManager) -> None:
    cursor = journal_db.execute("PRAGMA table_info(hl_trade_journal)")
    cols = {row[1] for row in cursor.fetchall()}
    assert _EXPECTED_COLUMNS <= cols


def test_initialize_idempotent() -> None:
    db = DatabaseManager(":memory:")
    hl_fills_repo.initialize_journal(db)
    hl_fills_repo.initialize_journal(db)  # must not raise


def test_combined_initialize_creates_journal_table() -> None:
    """hl_fills_repo.initialize() now also provisions the journal table."""
    db = DatabaseManager(":memory:")
    hl_fills_repo.initialize(db)
    cursor = db.execute("PRAGMA table_info(hl_trade_journal)")
    assert {row[1] for row in cursor.fetchall()}


# --- insert / get -------------------------------------------------------------


def test_insert_and_get(journal_db: DatabaseManager) -> None:
    journal_repo.insert_journal_entry(journal_db, _closed("t1"))
    journal_db.commit()

    rows = journal_repo.get_journal_entries(journal_db)
    assert len(rows) == 1
    row = rows[0]
    assert row["trade_id"] == "t1"
    assert row["symbol"] == "BTC"
    assert row["side"] == "LONG"
    assert row["realized_R"] == pytest.approx(1.0)
    assert row["mae_R"] == pytest.approx(-0.5)
    assert row["mfe_R"] == pytest.approx(1.5)
    assert row["setup_id"] == "trend_continuation"
    assert row["regime"] == "TRENDING"


def test_insert_idempotent(journal_db: DatabaseManager) -> None:
    journal_repo.insert_journal_entry(journal_db, _closed("dup"))
    journal_repo.insert_journal_entry(journal_db, _closed("dup", realized_R=9.9))
    journal_db.commit()
    rows = journal_repo.get_journal_entries(journal_db)
    assert len(rows) == 1
    assert rows[0]["realized_R"] == pytest.approx(1.0)  # first write wins


# --- expectancy: setup --------------------------------------------------------


def test_expectancy_by_setup_empty(journal_db: DatabaseManager) -> None:
    assert journal_repo.get_expectancy_by_setup(journal_db) == []


def test_expectancy_by_setup_win_rate(journal_db: DatabaseManager) -> None:
    journal_repo.insert_journal_entry(journal_db, _closed("w1", realized_R=1.0))
    journal_repo.insert_journal_entry(journal_db, _closed("w2", realized_R=2.0))
    journal_repo.insert_journal_entry(journal_db, _closed("l1", realized_R=-1.0))
    journal_db.commit()

    rows = journal_repo.get_expectancy_by_setup(journal_db)
    row = next(r for r in rows if r["setup_id"] == "trend_continuation")
    assert row["count"] == 3
    assert row["win_rate"] == pytest.approx(2 / 3)


def test_expectancy_by_setup_avg_R(journal_db: DatabaseManager) -> None:
    for i, r in enumerate((1.0, 2.0, 3.0)):
        journal_repo.insert_journal_entry(journal_db, _closed(f"t{i}", realized_R=r))
    journal_db.commit()

    rows = journal_repo.get_expectancy_by_setup(journal_db)
    assert rows[0]["avg_realized_R"] == pytest.approx(2.0)


# --- expectancy: regime -------------------------------------------------------


def test_expectancy_by_regime_groups(journal_db: DatabaseManager) -> None:
    journal_repo.insert_journal_entry(journal_db, _closed("a", regime="TRENDING"))
    journal_repo.insert_journal_entry(journal_db, _closed("b", regime="RANGE"))
    journal_db.commit()

    rows = journal_repo.get_expectancy_by_regime(journal_db)
    assert {r["regime"] for r in rows} == {"TRENDING", "RANGE"}


# --- since_ts filter ----------------------------------------------------------


def test_since_ts_filter(journal_db: DatabaseManager) -> None:
    journal_repo.insert_journal_entry(journal_db, _closed("old", exit_ts_ms=1_000))
    journal_repo.insert_journal_entry(journal_db, _closed("new", exit_ts_ms=10_000))
    journal_db.commit()

    rows = journal_repo.get_journal_entries(journal_db, since_ts=5_000)
    assert [r["trade_id"] for r in rows] == ["new"]

    exp = journal_repo.get_expectancy_by_setup(journal_db, since_ts=5_000)
    assert exp[0]["count"] == 1


# --- NULL regime --------------------------------------------------------------


def test_regime_none_stored_as_null(journal_db: DatabaseManager) -> None:
    journal_repo.insert_journal_entry(journal_db, _closed("t1", regime=None))
    journal_db.commit()
    rows = journal_repo.get_journal_entries(journal_db)
    assert rows[0]["regime"] is None
