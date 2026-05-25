"""Integration tests for trade-log aggregation endpoints."""

import time
from unittest.mock import patch

from fastapi.testclient import TestClient

from contracts import ExitReasonCode, OrderIntent, TradeLog, TradeOutcome
from dashboard_api.main import app
from storage import trade_repo
from storage.database import DatabaseManager


def _insert_trade(
    db: DatabaseManager,
    trade_id: str,
    market_id: str,
    market_slug: str | None,
    setup_id: str,
    exit_reason: ExitReasonCode,
    outcome: TradeOutcome,
) -> None:
    ts = time.time()
    log = TradeLog(
        market_id=market_id,
        market_slug=market_slug,
        direction="YES",
        size=10.0,
        outcome=outcome,
        pnl_pct=0.02 if outcome == TradeOutcome.WIN else -0.02,
        timestamp_placed=ts,
        expected_cost_bps=50.0,
        realized_cost_bps=50.0,
        order_intent=OrderIntent.MAKER_LIMIT,
        filled=True,
        timestamp_fill=ts + 1.0,
        setup_id=setup_id,
        exit_reason_code=exit_reason,
        gas_usd=0.01,
        llm_usd=0.0,
    )
    trade_repo.insert_trade(db, trade_id, log, simulated=True)


def test_trade_log_aggregation_endpoints(tmp_path) -> None:
    db = DatabaseManager(str(tmp_path / "trade-log-api.db"))
    db.initialize()

    for i in range(20):
        _insert_trade(
            db=db,
            trade_id=f"api_t{i}",
            market_id=f"market_{i % 3}",
            market_slug=f"slug_{i % 3}",
            setup_id=["wyckoff_spring", "upthrust", "bos_retest", "odds_lag"][i % 4],
            exit_reason=[
                ExitReasonCode.FILLED_TP,
                ExitReasonCode.FILLED_SL,
                ExitReasonCode.TIME_STOP,
                ExitReasonCode.INVALIDATION,
                ExitReasonCode.MANUAL,
            ][i % 5],
            outcome=TradeOutcome.WIN if i % 2 == 0 else TradeOutcome.LOSS,
        )

    with patch("dashboard_api.routes.trade_log._get_storage_db", return_value=db):
        client = TestClient(app)

        r = client.get("/api/trade-log/markets")
        assert r.status_code == 200
        assert isinstance(r.json(), list)

        r = client.get("/api/trade-log/setups")
        assert r.status_code == 200
        assert isinstance(r.json(), list)

        r = client.get("/api/trade-log/exit-reasons")
        assert r.status_code == 200
        payload = r.json()
        assert isinstance(payload, dict)
        assert isinstance(payload["exit_reasons"], list)

        r = client.get("/api/trade-log?limit=10&offset=0")
        assert r.status_code == 200
        data = r.json()
        assert len(data["items"]) <= 10
        assert data["limit"] == 10
        assert data["offset"] == 0

        r = client.get("/api/trade-log?outcome=win")
        assert r.status_code == 200
        items = r.json()["items"]
        assert all(item["outcome"] == "win" for item in items)

        # Trade-log list should include _meta for monitoring
        r = client.get("/api/trade-log?limit=5")
        assert r.status_code == 200
        assert "_meta" in r.json()
        assert r.json()["_meta"]["source"] == "sqlite"
        assert r.json()["_meta"]["count"] == 20

        # Diagnostics endpoint returns pipeline status
        r = client.get("/api/trade-log/diagnostics")
        assert r.status_code == 200
        diag = r.json()
        assert "redis_key_count" in diag
        assert "sqlite_total" in diag
        assert "last_response" in diag
        assert diag["sqlite_total"] == 20
        assert diag["last_response"]["source"] == "sqlite"
        assert diag["last_response"]["count"] == 20
