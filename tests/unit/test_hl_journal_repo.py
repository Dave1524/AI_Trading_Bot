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
    net_realized_R: float | None = None,
    mae_R: float = -0.5,
    mfe_R: float = 1.5,
    exit_ts_ms: int = 1_000,
    exit_reason: str = "reversal_signal",
    time_in_trade_sec: float = 5.0,
    variant: str = "live",
    capital_usd: float = 10_000.0,
    risk_pct: float = 0.01,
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
        capital_usd=capital_usd,
        risk_pct=risk_pct,
        r_unit=500.0,
        realized_R=realized_R,
        net_realized_R=net_realized_R,
        mae_R=mae_R,
        mfe_R=mfe_R,
        exit_reason=exit_reason,
        regime=regime,
        setup_id=setup_id,
        variant=variant,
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


# --- churn exclusion from attribution (min_hold_sec) --------------------------


def test_expectancy_by_setup_excludes_short_reversal_churn(journal_db: DatabaseManager) -> None:
    """Sub-floor reversal_signal closes are dropped; the one real reversal survives."""
    for i in range(3):
        journal_repo.insert_journal_entry(
            journal_db, _closed(f"churn{i}", realized_R=0.0, time_in_trade_sec=2.0)
        )
    journal_repo.insert_journal_entry(
        journal_db, _closed("real", realized_R=1.0, time_in_trade_sec=100.0)
    )
    journal_db.commit()

    rows = journal_repo.get_expectancy_by_setup(journal_db, min_hold_sec=30.0)
    row = next(r for r in rows if r["setup_id"] == "trend_continuation")
    assert row["count"] == 1
    assert row["avg_realized_R"] == pytest.approx(1.0)


def test_expectancy_keeps_reversal_at_or_above_floor(journal_db: DatabaseManager) -> None:
    journal_repo.insert_journal_entry(journal_db, _closed("long", time_in_trade_sec=931.0))
    journal_db.commit()
    rows = journal_repo.get_expectancy_by_setup(journal_db, min_hold_sec=30.0)
    assert rows[0]["count"] == 1


def test_expectancy_churn_filter_spares_nonreversal_exits(journal_db: DatabaseManager) -> None:
    """Only reversal_signal is churn — a 2 s stop_hit is genuine and kept."""
    journal_repo.insert_journal_entry(
        journal_db, _closed("stop", exit_reason="stop_hit", time_in_trade_sec=2.0)
    )
    journal_db.commit()
    rows = journal_repo.get_expectancy_by_setup(journal_db, min_hold_sec=30.0)
    assert rows[0]["count"] == 1


def test_expectancy_default_counts_churn(journal_db: DatabaseManager) -> None:
    """Backward compat: without min_hold_sec, sub-floor reversals are still counted."""
    journal_repo.insert_journal_entry(journal_db, _closed("c", time_in_trade_sec=1.0))
    journal_db.commit()
    rows = journal_repo.get_expectancy_by_setup(journal_db)
    assert rows[0]["count"] == 1


def test_expectancy_by_regime_excludes_churn(journal_db: DatabaseManager) -> None:
    for i in range(3):
        journal_repo.insert_journal_entry(
            journal_db, _closed(f"churn{i}", regime="RANGE", time_in_trade_sec=2.0)
        )
    journal_repo.insert_journal_entry(
        journal_db, _closed("real", regime="RANGE", time_in_trade_sec=100.0)
    )
    journal_db.commit()
    rows = journal_repo.get_expectancy_by_regime(journal_db, min_hold_sec=30.0)
    range_row = next(r for r in rows if r["regime"] == "RANGE")
    assert range_row["count"] == 1


def test_churn_filter_composes_with_since_ts(journal_db: DatabaseManager) -> None:
    journal_repo.insert_journal_entry(
        journal_db, _closed("old", exit_ts_ms=1_000, time_in_trade_sec=2.0)
    )
    journal_repo.insert_journal_entry(
        journal_db, _closed("newchurn", exit_ts_ms=10_000, time_in_trade_sec=2.0)
    )
    journal_repo.insert_journal_entry(
        journal_db, _closed("newreal", exit_ts_ms=10_000, time_in_trade_sec=100.0)
    )
    journal_db.commit()
    rows = journal_repo.get_expectancy_by_setup(journal_db, since_ts=5_000, min_hold_sec=30.0)
    assert rows[0]["count"] == 1  # only newreal: old excluded by since_ts, newchurn by min_hold


# --- clear_all_hl_journal (paper-reset parity with hl_fills) -------------------


def test_clear_all_hl_journal(journal_db: DatabaseManager) -> None:
    journal_repo.insert_journal_entry(journal_db, _closed("a"))
    journal_repo.insert_journal_entry(journal_db, _closed("b"))
    journal_db.commit()
    n = journal_repo.clear_all_hl_journal(journal_db)
    assert n == 2
    assert journal_repo.get_journal_entries(journal_db) == []


def test_clear_all_hl_journal_empty(journal_db: DatabaseManager) -> None:
    assert journal_repo.clear_all_hl_journal(journal_db) == 0


# --- expectancy: regime win_rate (M2.1) ---------------------------------------


def test_expectancy_by_regime_includes_win_rate(journal_db: DatabaseManager) -> None:
    journal_repo.insert_journal_entry(journal_db, _closed("w", regime="RANGE", realized_R=1.0))
    journal_repo.insert_journal_entry(journal_db, _closed("l", regime="RANGE", realized_R=-1.0))
    journal_db.commit()
    rows = journal_repo.get_expectancy_by_regime(journal_db)
    row = next(r for r in rows if r["regime"] == "RANGE")
    assert row["win_rate"] == pytest.approx(0.5)


# --- scorecard rows: GROUP BY (setup_id, regime) (M2.1) -----------------------


def test_scorecard_rows_group_by_setup_and_regime(journal_db: DatabaseManager) -> None:
    """A setup traded in two regimes yields two scorecard rows."""
    journal_repo.insert_journal_entry(
        journal_db, _closed("a", setup_id="trend_continuation", regime="TRENDING")
    )
    journal_repo.insert_journal_entry(
        journal_db, _closed("b", setup_id="trend_continuation", regime="RANGE")
    )
    journal_db.commit()
    rows = journal_repo.get_scorecard_rows(journal_db)
    keys = {(r["setup_id"], r["regime"]) for r in rows}
    assert keys == {("trend_continuation", "TRENDING"), ("trend_continuation", "RANGE")}


def test_scorecard_rows_win_rate_and_equity(journal_db: DatabaseManager) -> None:
    journal_repo.insert_journal_entry(journal_db, _closed("w1", realized_R=1.0))
    journal_repo.insert_journal_entry(journal_db, _closed("w2", realized_R=2.0))
    journal_repo.insert_journal_entry(journal_db, _closed("l1", realized_R=-1.0))
    journal_db.commit()
    rows = journal_repo.get_scorecard_rows(journal_db)
    row = rows[0]
    assert row["count"] == 3
    assert row["win_rate"] == pytest.approx(2 / 3)
    assert row["equity_R"] == pytest.approx(2.0)  # 1 + 2 - 1
    assert row["avg_realized_R"] == pytest.approx(2 / 3)


def test_scorecard_rows_avg_win_loss_R_partition(journal_db: DatabaseManager) -> None:
    """avg_win_R averages only winners; avg_loss_R only losers."""
    journal_repo.insert_journal_entry(journal_db, _closed("w", realized_R=1.0))
    journal_repo.insert_journal_entry(journal_db, _closed("l", realized_R=-0.5))
    journal_db.commit()
    rows = journal_repo.get_scorecard_rows(journal_db)
    row = rows[0]
    assert row["avg_win_R"] == pytest.approx(1.0)
    assert row["avg_loss_R"] == pytest.approx(-0.5)


def test_scorecard_rows_avg_loss_R_zero_when_no_losers(journal_db: DatabaseManager) -> None:
    journal_repo.insert_journal_entry(journal_db, _closed("w1", realized_R=1.0))
    journal_repo.insert_journal_entry(journal_db, _closed("w2", realized_R=2.0))
    journal_db.commit()
    rows = journal_repo.get_scorecard_rows(journal_db)
    row = rows[0]
    assert row["avg_win_R"] == pytest.approx(1.5)
    # No losers -> avg_loss_R must be 0.0 (NULL coalesced), never crash a downstream divide.
    assert row["avg_loss_R"] == pytest.approx(0.0)


def test_scorecard_rows_risk_pillar(journal_db: DatabaseManager) -> None:
    """avg_risk_pct = AVG(risk_pct); avg_risk_usd = AVG(capital_usd * risk_pct)."""
    journal_repo.insert_journal_entry(
        journal_db, _closed("a", capital_usd=10_000.0, risk_pct=0.01)
    )
    journal_repo.insert_journal_entry(
        journal_db, _closed("b", capital_usd=20_000.0, risk_pct=0.02)
    )
    journal_db.commit()
    rows = journal_repo.get_scorecard_rows(journal_db)
    row = rows[0]
    assert row["avg_risk_pct"] == pytest.approx(0.015)
    # (10000*0.01 + 20000*0.02) / 2 = (100 + 400) / 2 = 250
    assert row["avg_risk_usd"] == pytest.approx(250.0)


def test_scorecard_rows_excursion_stats(journal_db: DatabaseManager) -> None:
    journal_repo.insert_journal_entry(journal_db, _closed("a", mae_R=-0.5, mfe_R=1.5))
    journal_repo.insert_journal_entry(journal_db, _closed("b", mae_R=-0.3, mfe_R=0.5))
    journal_db.commit()
    rows = journal_repo.get_scorecard_rows(journal_db)
    row = rows[0]
    assert row["avg_mae_R"] == pytest.approx(-0.4)
    assert row["avg_mfe_R"] == pytest.approx(1.0)


def test_scorecard_rows_variant_filter_excludes_shadow(journal_db: DatabaseManager) -> None:
    """variant='live' counts only the live arm; shadow_trail rows are excluded."""
    journal_repo.insert_journal_entry(journal_db, _closed("live1", variant="live"))
    journal_repo.insert_journal_entry(journal_db, _closed("live2", variant="live"))
    journal_repo.insert_journal_entry(journal_db, _closed("shadow1", variant="shadow_trail"))
    journal_db.commit()
    rows = journal_repo.get_scorecard_rows(journal_db, variant="live")
    assert sum(r["count"] for r in rows) == 2


def test_scorecard_rows_variant_none_includes_all(journal_db: DatabaseManager) -> None:
    journal_repo.insert_journal_entry(journal_db, _closed("live1", variant="live"))
    journal_repo.insert_journal_entry(journal_db, _closed("shadow1", variant="shadow_trail"))
    journal_db.commit()
    rows = journal_repo.get_scorecard_rows(journal_db, variant=None)
    assert sum(r["count"] for r in rows) == 2


def test_scorecard_rows_excludes_short_reversal_churn(journal_db: DatabaseManager) -> None:
    for i in range(3):
        journal_repo.insert_journal_entry(
            journal_db, _closed(f"churn{i}", realized_R=0.0, time_in_trade_sec=2.0)
        )
    journal_repo.insert_journal_entry(
        journal_db, _closed("real", realized_R=1.0, time_in_trade_sec=100.0)
    )
    journal_db.commit()
    rows = journal_repo.get_scorecard_rows(journal_db, min_hold_sec=30.0)
    assert sum(r["count"] for r in rows) == 1


def test_scorecard_rows_empty(journal_db: DatabaseManager) -> None:
    assert journal_repo.get_scorecard_rows(journal_db) == []


# --- scorecard rows: net-of-fee AVG (A4 — None-preserving) --------------------


def test_scorecard_rows_avg_net_realized_R_all_net(journal_db: DatabaseManager) -> None:
    """avg_net_realized_R = AVG(net_realized_R) over rows that carry a net value."""
    journal_repo.insert_journal_entry(journal_db, _closed("a", realized_R=1.0, net_realized_R=0.8))
    journal_repo.insert_journal_entry(journal_db, _closed("b", realized_R=2.0, net_realized_R=1.6))
    journal_db.commit()
    rows = journal_repo.get_scorecard_rows(journal_db)
    row = rows[0]
    assert row["avg_realized_R"] == pytest.approx(1.5)  # gross unchanged
    assert row["avg_net_realized_R"] == pytest.approx(1.2)


def test_scorecard_rows_avg_net_realized_R_mixed_skips_null(journal_db: DatabaseManager) -> None:
    """AVG(net_realized_R) skips NULL rows (SQL AVG semantics) — net is live-only."""
    journal_repo.insert_journal_entry(journal_db, _closed("net", realized_R=1.0, net_realized_R=0.8))
    journal_repo.insert_journal_entry(journal_db, _closed("nonet", realized_R=1.0, net_realized_R=None))
    journal_db.commit()
    rows = journal_repo.get_scorecard_rows(journal_db)
    row = rows[0]
    assert row["count"] == 2  # count spans all rows
    assert row["avg_net_realized_R"] == pytest.approx(0.8)  # only the one net row


def test_scorecard_rows_avg_net_realized_R_all_null_is_none(journal_db: DatabaseManager) -> None:
    """A group with zero net rows returns None (never coalesced to 0.0)."""
    journal_repo.insert_journal_entry(journal_db, _closed("a", realized_R=1.0, net_realized_R=None))
    journal_repo.insert_journal_entry(journal_db, _closed("b", realized_R=2.0, net_realized_R=None))
    journal_db.commit()
    rows = journal_repo.get_scorecard_rows(journal_db)
    assert rows[0]["avg_net_realized_R"] is None


# --- ordered R series per (setup_id, regime) (M2.1) ---------------------------


def test_trade_series_ordered_by_exit_ts(journal_db: DatabaseManager) -> None:
    journal_repo.insert_journal_entry(
        journal_db, _closed("c", realized_R=3.0, exit_ts_ms=3_000)
    )
    journal_repo.insert_journal_entry(
        journal_db, _closed("a", realized_R=1.0, exit_ts_ms=1_000)
    )
    journal_repo.insert_journal_entry(
        journal_db, _closed("b", realized_R=2.0, exit_ts_ms=2_000)
    )
    journal_db.commit()
    series = journal_repo.get_trade_series_by_setup_regime(journal_db)
    assert series[("trend_continuation", "TRENDING")] == [1.0, 2.0, 3.0]


def test_trade_series_splits_by_regime(journal_db: DatabaseManager) -> None:
    journal_repo.insert_journal_entry(
        journal_db, _closed("t", regime="TRENDING", realized_R=1.0)
    )
    journal_repo.insert_journal_entry(
        journal_db, _closed("r", regime="RANGE", realized_R=-1.0)
    )
    journal_db.commit()
    series = journal_repo.get_trade_series_by_setup_regime(journal_db)
    assert series[("trend_continuation", "TRENDING")] == [1.0]
    assert series[("trend_continuation", "RANGE")] == [-1.0]


def test_trade_series_variant_filter(journal_db: DatabaseManager) -> None:
    journal_repo.insert_journal_entry(journal_db, _closed("live1", variant="live"))
    journal_repo.insert_journal_entry(journal_db, _closed("shadow1", variant="shadow_trail"))
    journal_db.commit()
    series = journal_repo.get_trade_series_by_setup_regime(journal_db, variant="live")
    assert sum(len(v) for v in series.values()) == 1


def test_trade_series_null_regime_buckets_as_none(journal_db: DatabaseManager) -> None:
    journal_repo.insert_journal_entry(journal_db, _closed("t", regime=None, realized_R=1.0))
    journal_db.commit()
    series = journal_repo.get_trade_series_by_setup_regime(journal_db)
    assert series[("trend_continuation", None)] == [1.0]


# --- get_journal_rows_in_window (end-of-day analysis source) -------------------


def test_rows_in_window_filters_by_exit_and_variant(journal_db: DatabaseManager) -> None:
    journal_repo.insert_journal_entry(journal_db, _closed("before", exit_ts_ms=500))
    journal_repo.insert_journal_entry(journal_db, _closed("inside", exit_ts_ms=1_500))
    journal_repo.insert_journal_entry(journal_db, _closed("at_end", exit_ts_ms=2_000))
    journal_repo.insert_journal_entry(journal_db, _closed("shadow", exit_ts_ms=1_600, variant="shadow_trail"))
    journal_db.commit()

    rows = journal_repo.get_journal_rows_in_window(journal_db, 1_000, 2_000)

    # [start, end): 'inside' only — 'before' is < start, 'at_end' is == end, 'shadow' is filtered.
    assert [r["trade_id"] for r in rows] == ["inside"]


def test_rows_in_window_orders_oldest_exit_first(journal_db: DatabaseManager) -> None:
    journal_repo.insert_journal_entry(journal_db, _closed("c", exit_ts_ms=1_300))
    journal_repo.insert_journal_entry(journal_db, _closed("a", exit_ts_ms=1_100))
    journal_repo.insert_journal_entry(journal_db, _closed("b", exit_ts_ms=1_200))
    journal_db.commit()
    rows = journal_repo.get_journal_rows_in_window(journal_db, 1_000, 2_000)
    assert [r["trade_id"] for r in rows] == ["a", "b", "c"]


def test_rows_in_window_variant_none_spans_arms(journal_db: DatabaseManager) -> None:
    journal_repo.insert_journal_entry(journal_db, _closed("live1", exit_ts_ms=1_100, variant="live"))
    journal_repo.insert_journal_entry(journal_db, _closed("sh1", exit_ts_ms=1_200, variant="shadow_trail"))
    journal_db.commit()
    rows = journal_repo.get_journal_rows_in_window(journal_db, 1_000, 2_000, variant=None)
    assert len(rows) == 2
