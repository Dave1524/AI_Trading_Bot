"""Integration tests for GET /api/strategist/decisions (PR K).

AC-K-06: GET /api/strategist/decisions returns decision history rows with ts, action, reason.
"""

from unittest.mock import patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from storage.database import DatabaseManager
from storage.strategist_repo import insert_strategist_decision


@pytest.fixture
def tmp_db(tmp_path):
    db_path = str(tmp_path / "test.db")
    db = DatabaseManager(db_path)
    db.initialize()
    return db


def _make_app(db):
    from dashboard_api.routes.strategist import router
    app = FastAPI()
    app.include_router(router)
    return app


def test_strategist_decisions_returns_seeded_rows(tmp_db):
    insert_strategist_decision(
        tmp_db,
        model="gpt-4",
        prompt_tokens=100,
        completion_tokens=50,
        cost_usd=0.01,
        prompt_summary="first summary",
        response_raw='{"decisions": []}',
        decisions=[{"action": "hold", "reason": "no edge"}],
        review_type="regular",
    )
    insert_strategist_decision(
        tmp_db,
        model="gpt-4-turbo",
        prompt_tokens=80,
        completion_tokens=40,
        cost_usd=0.008,
        prompt_summary="second summary",
        response_raw='{"decisions": []}',
        decisions=[{"action": "adjust", "reason": "risk too high"}],
        review_type="urgent",
    )

    app = _make_app(tmp_db)
    with patch("dashboard_api.routes.strategist._open_decisions_db", return_value=tmp_db):
        resp = TestClient(app).get("/api/strategist/decisions")

    assert resp.status_code == 200
    data = resp.json()
    assert data["count"] == 2

    rows = data["decisions"]
    models = {r["model"] for r in rows}
    assert "gpt-4" in models
    assert "gpt-4-turbo" in models

    # decisions must be parsed list, not a string
    for r in rows:
        assert isinstance(r["decisions"], list), "decisions must be a parsed list"
        assert "ts" in r or "timestamp" in r


def test_strategist_decisions_empty_db(tmp_db):
    app = _make_app(tmp_db)
    with patch("dashboard_api.routes.strategist._open_decisions_db", return_value=tmp_db):
        resp = TestClient(app).get("/api/strategist/decisions")

    assert resp.status_code == 200
    data = resp.json()
    assert data["count"] == 0
    assert data["decisions"] == []


def test_strategist_decisions_limit_param(tmp_db):
    for i in range(5):
        insert_strategist_decision(
            tmp_db,
            model="gpt-4",
            prompt_tokens=10 * i,
            completion_tokens=5 * i,
            cost_usd=0.001 * i,
            prompt_summary=f"summary {i}",
            response_raw="{}",
            decisions=[{"action": f"action_{i}"}],
            review_type="regular",
        )

    app = _make_app(tmp_db)
    with patch("dashboard_api.routes.strategist._open_decisions_db", return_value=tmp_db):
        resp = TestClient(app).get("/api/strategist/decisions?limit=3")

    assert resp.status_code == 200
    assert resp.json()["count"] == 3


def test_strategist_decisions_db_unavailable():
    """Falls back gracefully when DB is unavailable."""
    from dashboard_api.routes.strategist import router
    app = FastAPI()
    app.include_router(router)

    with patch("dashboard_api.routes.strategist._open_decisions_db", return_value=None):
        resp = TestClient(app).get("/api/strategist/decisions")

    assert resp.status_code == 200
    assert resp.json() == {"decisions": [], "count": 0}
