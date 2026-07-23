"""Unit tests for the HL end-of-day trade-analysis service.

Money + per-group PnL come from the Redis trade_log (performance accounting, with
its SQLite fills handle monkeypatched off); the R-multiple / hold / exit-reason
block comes from an injected in-memory hl_trade_journal. The two sources are
exercised independently so each block's provenance is unambiguous.
"""

from __future__ import annotations

from datetime import date as Date
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from dashboard_api.services.hl import daily_analysis, daily_analysis_store
from dashboard_api.services.hl.scorecard_service import sharpe
from exits.trade_journal import ClosedTrade
from storage import hl_fills_repo, journal_repo
from storage.database import DatabaseManager

DAY = Date(2026, 6, 12)


def _ams_ms(hour: int, minute: int = 0) -> int:
    return int(
        datetime(2026, 6, 12, hour, minute, tzinfo=ZoneInfo("Europe/Amsterdam")).timestamp() * 1000
    )


@pytest.fixture
def journal_db() -> DatabaseManager:
    db = DatabaseManager(":memory:")
    hl_fills_repo.initialize_journal(db)
    return db


@pytest.fixture(autouse=True)
def _money_is_redis_only(monkeypatch):
    """Force the performance accounting onto the Redis-only path (no fills DB)."""
    monkeypatch.setattr("dashboard_api.services.hl.performance.get_hl_db", lambda: None)


def _seed_closed_trade(ops, trade_id, *, symbol="BTC", setup="hl_trend_continuation",
                       fill_px=65_000.0, exit_px=65_100.0, fee="1.0"):
    ts = _ams_ms(9)
    ops.hash_set(
        f"hl:trade_log:{trade_id}",
        {
            "trade_id": trade_id,
            "symbol": symbol,
            "side": "LONG",
            "size": "0.1",
            "fill_px": str(fill_px),
            "filled_ts": str(ts / 1000.0),
            "exit_ts": str(ts + 60_000),
            "exit_px": str(exit_px),
            "exit_reason": "target_hit",
            "setup_id": setup,
            "fee_usd": fee,
        },
    )


def _journal(trade_id, *, symbol="BTC", setup="hl_trend_continuation", realized_R=1.0,
             net_realized_R=None, exit_reason="target_hit", hold=120.0, exit_hour=10,
             variant="live") -> ClosedTrade:
    exit_ts = _ams_ms(exit_hour)
    return ClosedTrade(
        trade_id=trade_id, symbol=symbol, side="LONG", entry_px=50_000.0, exit_px=51_000.0,
        entry_ts_ms=exit_ts - 120_000, exit_ts_ms=exit_ts, time_in_trade_sec=hold,
        capital_usd=10_000.0, risk_pct=0.01, r_unit=500.0, realized_R=realized_R,
        net_realized_R=net_realized_R,
        mae_R=-0.5, mfe_R=1.5, exit_reason=exit_reason, regime="TRENDING",
        setup_id=setup, variant=variant,
    )


# --- money summary + per-group PnL (Redis trade_log source) -------------------


def test_money_summary_from_redis(redis_ops):
    _seed_closed_trade(redis_ops, "win", exit_px=65_100.0)   # gross +10, fee 1 -> net +9
    _seed_closed_trade(redis_ops, "loss", exit_px=64_900.0)  # gross -10, fee 1 -> net -11

    out = daily_analysis.compute_daily_analysis(redis_ops, None, DAY)

    assert out.date == "2026-06-12"
    assert out.timezone == "Europe/Amsterdam"
    assert out.summary.trades == 2
    assert out.summary.wins == 1
    assert out.summary.losses == 1
    assert out.summary.winRate == pytest.approx(0.5)
    assert out.summary.grossPnlUsd == pytest.approx(0.0)
    assert out.summary.totalFeesUsd == pytest.approx(2.0)
    assert out.summary.netPnlUsd == pytest.approx(-2.0)


def test_pnl_grouped_by_symbol_and_setup(redis_ops):
    _seed_closed_trade(redis_ops, "btc1", symbol="BTC", setup="trend", exit_px=65_100.0)
    _seed_closed_trade(redis_ops, "eth1", symbol="ETH", setup="mr", exit_px=64_900.0)

    out = daily_analysis.compute_daily_analysis(redis_ops, None, DAY)

    by_symbol = {g.key: g for g in out.bySymbol}
    assert set(by_symbol) == {"BTC", "ETH"}
    assert by_symbol["BTC"].netPnlUsd == pytest.approx(9.0)
    assert by_symbol["ETH"].netPnlUsd == pytest.approx(-11.0)
    # best net PnL first
    assert [g.key for g in out.bySymbol] == ["BTC", "ETH"]
    assert {g.key for g in out.bySetup} == {"trend", "mr"}


# --- R-multiple / hold / exit-reason block (journal source) -------------------


def test_r_block_from_live_journal(redis_ops, journal_db):
    journal_repo.insert_journal_entry(journal_db, _journal("t1", realized_R=1.0, exit_reason="target_hit", hold=100.0, exit_hour=10))
    journal_repo.insert_journal_entry(journal_db, _journal("t2", realized_R=2.0, exit_reason="stop_hit", hold=200.0, exit_hour=11))
    journal_repo.insert_journal_entry(journal_db, _journal("t3", realized_R=-1.0, exit_reason="time_stop", hold=60.0, exit_hour=12))
    journal_repo.insert_journal_entry(journal_db, _journal("shadow", realized_R=9.0, variant="shadow_trail"))
    journal_repo.insert_journal_entry(journal_db, _journal("nextday", realized_R=9.0, exit_hour=1))  # 01:00 same day -> still inside
    journal_db.commit()

    out = daily_analysis.compute_daily_analysis(redis_ops, journal_db, DAY)

    assert out.rMultiple.count == 4  # 3 explicit + the 01:00 row; shadow excluded
    series = [9.0, 1.0, 2.0, -1.0]  # exit order: 01:00, 10:00, 11:00, 12:00
    assert out.rMultiple.min == pytest.approx(-1.0)
    assert out.rMultiple.max == pytest.approx(9.0)
    assert out.sharpe == pytest.approx(sharpe(series))
    assert out.exitReasons["time_stop"] == 1
    assert out.stopBreakdown.entryStop == 1   # stop_hit
    assert out.stopBreakdown.timeStop == 1    # time_stop
    assert out.stopBreakdown.target == 2      # two target_hit rows


def test_stop_breakdown_classifies_all_reasons(redis_ops, journal_db):
    reasons = ["stop_hit", "time_stop", "ratchet_stop", "breakeven_stop", "target_hit",
               "reversal_signal", "manual_close", "flatten", "some_new_reason"]
    for i, reason in enumerate(reasons):
        journal_repo.insert_journal_entry(journal_db, _journal(f"t{i}", exit_reason=reason, exit_hour=9 + (i % 12)))
    journal_db.commit()

    sb = daily_analysis.compute_daily_analysis(redis_ops, journal_db, DAY).stopBreakdown

    assert sb.entryStop == 1
    assert sb.timeStop == 1
    assert sb.trailStop == 2   # ratchet + breakeven
    assert sb.target == 1
    assert sb.reversal == 1
    assert sb.manual == 2      # manual_close + flatten
    assert sb.other == 1       # some_new_reason


# --- net-of-fee R block (A4) --------------------------------------------------


def test_net_r_block_from_journal(redis_ops, journal_db):
    """rMultipleNet / sharpeNet / feeDragR built from net_realized_R rows only."""
    journal_repo.insert_journal_entry(
        journal_db, _journal("t1", realized_R=1.0, net_realized_R=0.8, exit_hour=10)
    )
    journal_repo.insert_journal_entry(
        journal_db, _journal("t2", realized_R=2.0, net_realized_R=1.6, exit_hour=11)
    )
    journal_db.commit()

    out = daily_analysis.compute_daily_analysis(redis_ops, journal_db, DAY)

    assert out.rMultipleNet is not None
    assert out.rMultipleNet.count == 2
    assert out.rMultipleNet.avg == pytest.approx(1.2)  # (0.8 + 1.6) / 2
    assert out.sharpeNet == pytest.approx(sharpe([0.8, 1.6]))
    # fee drag = mean(gross) − mean(net) = 1.5 − 1.2 = 0.3
    assert out.feeDragR == pytest.approx(0.3)


def test_net_r_block_skips_null_net_rows(redis_ops, journal_db):
    """A row without net_realized_R is excluded from the net block (paired only)."""
    journal_repo.insert_journal_entry(
        journal_db, _journal("net", realized_R=1.0, net_realized_R=0.8, exit_hour=10)
    )
    journal_repo.insert_journal_entry(
        journal_db, _journal("nonet", realized_R=2.0, net_realized_R=None, exit_hour=11)
    )
    journal_db.commit()

    out = daily_analysis.compute_daily_analysis(redis_ops, journal_db, DAY)

    assert out.rMultiple.count == 2  # gross spans both
    assert out.rMultipleNet is not None
    assert out.rMultipleNet.count == 1  # net only the one paired row
    assert out.rMultipleNet.avg == pytest.approx(0.8)
    assert out.sharpeNet is None  # <2 net rows → n/a, not 0.0
    assert out.feeDragR == pytest.approx(0.2)  # 1.0 − 0.8


def test_net_r_block_all_null_is_none(redis_ops, journal_db):
    """Pre-backfill day (no net rows) → net block is None, never a false 0.0."""
    journal_repo.insert_journal_entry(
        journal_db, _journal("g1", realized_R=1.0, net_realized_R=None, exit_hour=10)
    )
    journal_repo.insert_journal_entry(
        journal_db, _journal("g2", realized_R=2.0, net_realized_R=None, exit_hour=11)
    )
    journal_db.commit()

    out = daily_analysis.compute_daily_analysis(redis_ops, journal_db, DAY)

    assert out.rMultiple.count == 2  # gross still computes
    assert out.rMultipleNet is None
    assert out.sharpeNet is None
    assert out.feeDragR is None


# --- safety: quiet day / missing sources --------------------------------------


def test_quiet_day_is_all_zero_no_crash(redis_ops, journal_db):
    out = daily_analysis.compute_daily_analysis(redis_ops, journal_db, DAY)
    assert out.summary.trades == 0
    assert out.rMultiple.count == 0
    assert out.sharpe == 0.0
    assert out.avgHoldSec == 0.0
    assert out.exitReasons == {}
    assert out.bySymbol == []
    assert out.bySetup == []
    assert out.stopBreakdown.other == 0


def test_journal_db_none_keeps_money_drops_r_block(redis_ops):
    _seed_closed_trade(redis_ops, "win", exit_px=65_100.0)
    out = daily_analysis.compute_daily_analysis(redis_ops, None, DAY)
    assert out.summary.trades == 1
    assert out.rMultiple.count == 0
    assert out.avgHoldSec == 0.0


def test_ops_none_is_safe(journal_db):
    out = daily_analysis.compute_daily_analysis(None, journal_db, DAY)
    assert out.summary.trades == 0
    assert out.bySymbol == []


# --- get_daily_analysis: stored snapshot vs live recompute --------------------


def test_returns_stored_snapshot_without_recompute(redis_ops, journal_db):
    # A stored snapshot with a sentinel trade count must win over live data.
    seeded = daily_analysis.compute_daily_analysis(redis_ops, journal_db, DAY)
    bumped = seeded.model_copy(update={"summary": seeded.summary.model_copy(update={"trades": 99})})
    daily_analysis_store.write_redis(redis_ops, bumped)

    # Live data now differs (a real trade), but the stored snapshot is authoritative.
    _seed_closed_trade(redis_ops, "live_after", exit_px=65_100.0)
    out = daily_analysis.get_daily_analysis(redis_ops, journal_db, "2026-06-12")

    assert out.summary.trades == 99


def test_falls_back_to_live_when_no_snapshot(redis_ops, journal_db):
    _seed_closed_trade(redis_ops, "win", exit_px=65_100.0)
    out = daily_analysis.get_daily_analysis(redis_ops, journal_db, "2026-06-12")
    assert out.summary.trades == 1


def test_default_date_is_amsterdam_today(redis_ops, journal_db):
    from dashboard_api.services.hl.performance import parse_date

    out = daily_analysis.get_daily_analysis(redis_ops, journal_db, None)
    assert out.date == parse_date(None).isoformat()
