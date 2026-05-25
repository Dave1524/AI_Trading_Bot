"""Regression test: /api/trade-log/exit-reasons response shape.

Frontend `exitReasonsResponseSchema` expects an object wrapper `{exit_reasons: [...]}`,
but the route returned a bare list — Zod parse fails and the AgentObservabilityView
exit-reasons chart shows "Failed to load exit reasons".
"""

from __future__ import annotations

import os
import sys
from unittest.mock import patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "src"))

from contracts import ExitReasonCode
from storage.database import DatabaseManager
from storage.trade_repo import insert_trade
from tests.unit._helpers.trade_log_factories import make_trade_log


@pytest.fixture
def db_path(tmp_path):
    path = str(tmp_path / "exit_reasons_route.db")
    mgr = DatabaseManager(path)
    mgr.initialize()
    mgr.close()
    return path


def _client(db_path: str) -> TestClient:
    from dashboard_api.routes import trade_log as route_mod

    app = FastAPI()
    app.include_router(route_mod.router, prefix="/api")

    def _open() -> DatabaseManager:
        return DatabaseManager(db_path)

    return TestClient(app), _open


def test_fix_exit_reasons_returns_object_wrapper_when_empty(db_path):
    """Empty DB still returns `{exit_reasons: []}` (object), not a bare `[]`."""
    client, opener = _client(db_path)
    with patch("dashboard_api.routes.trade_log._get_storage_db", side_effect=opener):
        resp = client.get("/api/trade-log/exit-reasons")

    assert resp.status_code == 200
    payload = resp.json()
    assert isinstance(payload, dict), (
        f"expected object wrapper, got {type(payload).__name__}: {payload!r}"
    )
    assert "exit_reasons" in payload
    assert payload["exit_reasons"] == []


def test_fix_exit_reasons_returns_object_wrapper_with_rows(db_path):
    """Populated DB returns `{exit_reasons: [row, ...]}` matching frontend schema."""
    file_db = DatabaseManager(db_path)
    file_db.initialize()
    insert_trade(file_db, "tr_001", make_trade_log(exit_reason_code=ExitReasonCode.FILLED_SL))
    insert_trade(file_db, "tr_002", make_trade_log(exit_reason_code=ExitReasonCode.FILLED_SL))
    insert_trade(file_db, "tr_003", make_trade_log(exit_reason_code=ExitReasonCode.FILLED_TP))
    file_db.commit()
    file_db.close()

    client, opener = _client(db_path)
    with patch("dashboard_api.routes.trade_log._get_storage_db", side_effect=opener):
        resp = client.get("/api/trade-log/exit-reasons")

    assert resp.status_code == 200
    payload = resp.json()
    assert isinstance(payload, dict)
    rows = payload["exit_reasons"]
    assert isinstance(rows, list) and len(rows) == 2
    codes = {row["exit_reason_code"] for row in rows}
    assert codes == {"filled_sl", "filled_tp"}
