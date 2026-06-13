"""Route tests for GET /api/hl/scorecard (M2.1).

Monkeypatches fills.get_hl_db to a :memory: journal so the handler exercises the
real service against seeded rows. Mirrors test_dashboard_api_hyperliquid_reset_halt
client style.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from dashboard_api.main import app
from dashboard_api.services.hl import fills
from exits.trade_journal import ClosedTrade
from storage import hl_fills_repo, journal_repo
from storage.database import DatabaseManager


@pytest.fixture
def client() -> TestClient:
    return TestClient(app)


def _make_db(tmp_path) -> DatabaseManager:
    """File-backed DB (not :memory:) so the FastAPI threadpool worker thread sees
    the seeded rows — DatabaseManager uses thread-local connections, and a
    :memory: connection is private to the creating thread. Production uses a file
    DB so this matches the real path."""
    db = DatabaseManager(str(tmp_path / "hl_scorecard_test.db"))
    hl_fills_repo.initialize_journal(db)
    return db


def _seed_db(monkeypatch, db: DatabaseManager) -> None:
    monkeypatch.setattr(fills, "get_hl_db", lambda: db)


def _closed(trade_id: str, *, realized_R: float = 1.0, variant: str = "live") -> ClosedTrade:
    return ClosedTrade(
        trade_id=trade_id,
        symbol="BTC",
        side="LONG",
        entry_px=50_000.0,
        exit_px=51_000.0,
        entry_ts_ms=0,
        exit_ts_ms=1_000,
        time_in_trade_sec=100.0,
        capital_usd=10_000.0,
        risk_pct=0.01,
        r_unit=500.0,
        realized_R=realized_R,
        mae_R=-0.5,
        mfe_R=1.5,
        exit_reason="stop_hit",
        regime="TRENDING",
        setup_id="trend_continuation",
        variant=variant,
    )


def test_scorecard_returns_200_and_shape(client: TestClient, monkeypatch, tmp_path) -> None:
    db = _make_db(tmp_path)
    journal_repo.insert_journal_entry(db, _closed("w", realized_R=1.0))
    journal_repo.insert_journal_entry(db, _closed("l", realized_R=-1.0))
    db.commit()
    _seed_db(monkeypatch, db)

    resp = client.get("/api/hl/scorecard")
    assert resp.status_code == 200
    body = resp.json()
    assert body["variant"] == "live"
    assert body["total_trades"] == 2
    assert len(body["rows"]) == 1
    row = body["rows"][0]
    for key in (
        "setup_id", "regime", "avg_risk_pct", "avg_risk_usd", "win_rate",
        "avg_win_R", "avg_loss_R", "rr_ratio", "avg_mae_R", "avg_mfe_R",
        "count", "equity_R", "avg_realized_R", "sharpe", "sortino", "maxdd",
        "risk_score",
    ):
        assert key in row


def test_scorecard_db_none_is_empty_200(client: TestClient, monkeypatch) -> None:
    monkeypatch.setattr(fills, "get_hl_db", lambda: None)
    resp = client.get("/api/hl/scorecard")
    assert resp.status_code == 200
    assert resp.json() == {"rows": [], "total_trades": 0, "since_ts": None, "variant": "live"}


def test_scorecard_variant_all_includes_shadow(client: TestClient, monkeypatch, tmp_path) -> None:
    db = _make_db(tmp_path)
    journal_repo.insert_journal_entry(db, _closed("live1", variant="live"))
    journal_repo.insert_journal_entry(db, _closed("shadow1", variant="shadow_trail"))
    db.commit()
    _seed_db(monkeypatch, db)

    live = client.get("/api/hl/scorecard").json()
    assert live["total_trades"] == 1

    allv = client.get("/api/hl/scorecard?variant=all").json()
    assert allv["total_trades"] == 2
    assert allv["variant"] == "all"


def test_scorecard_negative_since_ts_rejected(client: TestClient, monkeypatch, tmp_path) -> None:
    _seed_db(monkeypatch, _make_db(tmp_path))
    resp = client.get("/api/hl/scorecard?since_ts=-5")
    assert resp.status_code == 422


def test_scorecard_invalid_variant_rejected(client: TestClient, monkeypatch, tmp_path) -> None:
    _seed_db(monkeypatch, _make_db(tmp_path))
    resp = client.get("/api/hl/scorecard?variant=bogus")
    assert resp.status_code == 422
