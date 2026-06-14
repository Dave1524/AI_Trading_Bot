"""Route tests for GET /api/hl/daily-analysis.

Money flows from a fakeredis trade_log (performance fills handle patched off); the
R-block flows from a file-backed journal DB (the FastAPI threadpool worker runs in
another thread, and DatabaseManager connections are thread-local — :memory: would
be invisible there, exactly as in test_hl_scorecard_route).
"""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

from dashboard_api.deps import get_redis_ops
from dashboard_api.main import app
from dashboard_api.services.hl import daily_analysis, daily_analysis_store, fills, performance
from exits.trade_journal import ClosedTrade
from storage import hl_fills_repo, journal_repo
from storage.database import DatabaseManager


@pytest.fixture(autouse=True)
def _clear_overrides():
    yield
    app.dependency_overrides.clear()


@pytest.fixture(autouse=True)
def _money_is_redis_only(monkeypatch):
    monkeypatch.setattr(performance, "get_hl_db", lambda: None)


def _ams_ms(hour: int) -> int:
    return int(datetime(2026, 6, 12, hour, tzinfo=ZoneInfo("Europe/Amsterdam")).timestamp() * 1000)


def _make_db(tmp_path) -> DatabaseManager:
    db = DatabaseManager(str(tmp_path / "hl_daily_analysis_test.db"))
    hl_fills_repo.initialize_journal(db)
    return db


def _seed_redis_trade(ops, trade_id, *, symbol="BTC", exit_px=65_100.0):
    ts = _ams_ms(9)
    ops.hash_set(
        f"hl:trade_log:{trade_id}",
        {
            "trade_id": trade_id, "symbol": symbol, "side": "LONG", "size": "0.1",
            "fill_px": "65000", "filled_ts": str(ts / 1000.0),
            "exit_ts": str(ts + 60_000), "exit_px": str(exit_px),
            "exit_reason": "target_hit", "setup_id": "trend", "fee_usd": "1.0",
        },
    )


def _journal(trade_id, *, realized_R=1.0, exit_reason="stop_hit") -> ClosedTrade:
    exit_ts = _ams_ms(10)
    return ClosedTrade(
        trade_id=trade_id, symbol="BTC", side="LONG", entry_px=50_000.0, exit_px=51_000.0,
        entry_ts_ms=exit_ts - 120_000, exit_ts_ms=exit_ts, time_in_trade_sec=120.0,
        capital_usd=10_000.0, risk_pct=0.01, r_unit=500.0, realized_R=realized_R,
        mae_R=-0.5, mfe_R=1.5, exit_reason=exit_reason, regime="TRENDING",
        setup_id="trend", variant="live",
    )


def test_daily_analysis_live_compute_200(redis_ops, monkeypatch, tmp_path):
    db = _make_db(tmp_path)
    journal_repo.insert_journal_entry(db, _journal("j1", realized_R=2.0))
    db.commit()
    monkeypatch.setattr(fills, "get_hl_db", lambda: db)
    app.dependency_overrides[get_redis_ops] = lambda: redis_ops
    _seed_redis_trade(redis_ops, "win", exit_px=65_100.0)

    resp = TestClient(app).get("/api/hl/daily-analysis?date=2026-06-12")

    assert resp.status_code == 200
    body = resp.json()
    assert body["date"] == "2026-06-12"
    assert body["timezone"] == "Europe/Amsterdam"
    assert body["summary"]["trades"] == 1
    assert body["rMultiple"]["count"] == 1
    assert body["rMultiple"]["avg"] == pytest.approx(2.0)
    assert body["stopBreakdown"]["entryStop"] == 1
    for key in ("summary", "rMultiple", "sharpe", "avgHoldSec", "exitReasons",
                "stopBreakdown", "bySetup", "bySymbol", "generatedAtMs"):
        assert key in body


def test_daily_analysis_prefers_stored_snapshot(redis_ops, monkeypatch, tmp_path):
    db = _make_db(tmp_path)
    monkeypatch.setattr(fills, "get_hl_db", lambda: db)
    app.dependency_overrides[get_redis_ops] = lambda: redis_ops

    snapshot = daily_analysis.compute_daily_analysis(redis_ops, db, performance.parse_date("2026-06-12"))
    bumped = snapshot.model_copy(
        update={"summary": snapshot.summary.model_copy(update={"trades": 77})}
    )
    daily_analysis_store.write_redis(redis_ops, bumped)
    _seed_redis_trade(redis_ops, "live_after")  # live data differs from the snapshot

    body = TestClient(app).get("/api/hl/daily-analysis?date=2026-06-12").json()
    assert body["summary"]["trades"] == 77


def test_daily_analysis_db_none_is_zero_200(redis_ops, monkeypatch):
    monkeypatch.setattr(fills, "get_hl_db", lambda: None)
    app.dependency_overrides[get_redis_ops] = lambda: redis_ops

    resp = TestClient(app).get("/api/hl/daily-analysis?date=2026-06-12")
    assert resp.status_code == 200
    body = resp.json()
    assert body["summary"]["trades"] == 0
    assert body["rMultiple"]["count"] == 0
    assert body["bySymbol"] == []


def test_daily_analysis_invalid_date_rejected(redis_ops, monkeypatch, tmp_path):
    monkeypatch.setattr(fills, "get_hl_db", lambda: _make_db(tmp_path))
    app.dependency_overrides[get_redis_ops] = lambda: redis_ops
    resp = TestClient(app).get("/api/hl/daily-analysis?date=2026-13-99-bad")
    assert resp.status_code == 422
