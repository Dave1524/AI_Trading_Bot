"""Unit tests for HL daily-analysis persistence (Redis snapshot + CSV time series)."""

from __future__ import annotations

import csv

from dashboard_api.models.hl_daily_analysis_models import (
    GroupPnl,
    HLDailyAnalysisResponse,
    HLDailyAnalysisSummary,
    RMultipleDistribution,
    StopBreakdown,
)
from dashboard_api.services.hl import daily_analysis, daily_analysis_store
from dashboard_api.services.hl.daily_analysis_store import CSV_FIELDS


def _analysis(date: str, *, net=12.5, trades=4) -> HLDailyAnalysisResponse:
    return HLDailyAnalysisResponse(
        date=date,
        timezone="Europe/Amsterdam",
        dayStartMs=1,
        dayEndMs=2,
        generatedAtMs=123,
        summary=HLDailyAnalysisSummary(
            netPnlUsd=net, grossPnlUsd=net + 2, totalFeesUsd=2.0, fundingUsd=0.0,
            trades=trades, wins=3, losses=1, winRate=0.75, source="estimated",
        ),
        rMultiple=RMultipleDistribution(count=4, avg=0.5, min=-1.0, max=2.0, median=0.5),
        sharpe=0.4,
        avgHoldSec=120.0,
        exitReasons={"target_hit": 3, "stop_hit": 1},
        stopBreakdown=StopBreakdown(entryStop=1, timeStop=0, trailStop=0, target=3,
                                    reversal=0, manual=0, other=0),
        bySetup=[GroupPnl(key="trend", trades=4, netPnlUsd=net, winRate=0.75)],
        bySymbol=[GroupPnl(key="BTC", trades=3, netPnlUsd=10.0, winRate=0.66),
                  GroupPnl(key="ETH", trades=1, netPnlUsd=2.5, winRate=1.0)],
    )


def test_to_csv_row_has_exact_field_set():
    row = daily_analysis_store.to_csv_row(_analysis("2026-06-12"))
    assert set(row) == set(CSV_FIELDS)
    assert row["date"] == "2026-06-12"
    assert row["net_pnl_usd"] == "12.5000"
    assert row["by_symbol"] == "BTC:10.00|ETH:2.50"


def test_upsert_creates_file_with_header(tmp_path):
    path = tmp_path / "nested" / "daily_analysis.csv"
    daily_analysis_store.upsert_csv_row(str(path), _analysis("2026-06-12"))

    with path.open() as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) == 1
    assert rows[0]["date"] == "2026-06-12"


def test_upsert_same_date_overwrites_not_appends(tmp_path):
    path = tmp_path / "daily_analysis.csv"
    daily_analysis_store.upsert_csv_row(str(path), _analysis("2026-06-12", net=1.0))
    daily_analysis_store.upsert_csv_row(str(path), _analysis("2026-06-12", net=9.0))

    with path.open() as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) == 1
    assert rows[0]["net_pnl_usd"] == "9.0000"


def test_upsert_different_dates_append_sorted(tmp_path):
    path = tmp_path / "daily_analysis.csv"
    daily_analysis_store.upsert_csv_row(str(path), _analysis("2026-06-13"))
    daily_analysis_store.upsert_csv_row(str(path), _analysis("2026-06-12"))

    with path.open() as handle:
        rows = list(csv.DictReader(handle))
    assert [r["date"] for r in rows] == ["2026-06-12", "2026-06-13"]


def test_write_redis_round_trips_via_read_snapshot(redis_ops):
    analysis = _analysis("2026-06-12", net=7.0)
    daily_analysis_store.write_redis(redis_ops, analysis)

    restored = daily_analysis.read_snapshot(redis_ops, "2026-06-12")
    assert restored is not None
    assert restored.summary.netPnlUsd == 7.0
    assert restored.bySymbol[0].key == "BTC"


def test_read_snapshot_absent_is_none(redis_ops):
    assert daily_analysis.read_snapshot(redis_ops, "2099-01-01") is None
