"""Unit tests for learner weight history SQLite write + API (PR K).

AC-K-03: GET /api/learner/weights/history returns weights as dict, not JSON string.
AC-K-04: MetaLearnerAgent writes a row to learner_weight_history after each weight update.
"""

import json
import time
from unittest.mock import patch

import fakeredis
import pytest

from config.schema import RedisConfig
from contracts import LearnerWeights
from redis_layer.client import RedisClient
from storage.database import DatabaseManager


@pytest.fixture
def mem_db():
    db = DatabaseManager(":memory:")
    db.initialize()
    return db


def _make_agent(fake_redis_server, storage_db=None):
    from agents.learner_agent import MetaLearnerAgent
    from config.loader import load_config

    config = load_config()
    rc = RedisClient(RedisConfig())
    rc._client = fakeredis.FakeRedis(server=fake_redis_server, decode_responses=True)
    rc._connected = True
    return MetaLearnerAgent(config, rc, storage_db=storage_db)


def test_append_history_writes_to_sqlite(mem_db, fake_redis_server):
    agent = _make_agent(fake_redis_server, storage_db=mem_db)
    weights = LearnerWeights(ta=1.1, narrative=0.05, learner=0.1)

    agent._append_history(weights, trigger="test_trigger")

    rows = mem_db.execute(
        "SELECT * FROM learner_weight_history ORDER BY ts DESC LIMIT 5"
    ).fetchall()
    assert len(rows) == 1
    row = dict(rows[0])
    assert row["trigger"] == "test_trigger"
    parsed = json.loads(row["weights_json"])
    assert float(parsed["ta"]) == pytest.approx(1.1)
    assert float(parsed["narrative"]) == pytest.approx(0.05)


def test_append_history_default_trigger(mem_db, fake_redis_server):
    agent = _make_agent(fake_redis_server, storage_db=mem_db)
    weights = LearnerWeights(ta=1.0, narrative=0.0, learner=0.0)

    agent._append_history(weights)

    rows = mem_db.execute("SELECT trigger FROM learner_weight_history").fetchall()
    assert rows[0][0] == "weight_update"


def test_append_history_no_sqlite_does_not_fail(fake_redis_server):
    """_append_history with storage_db=None should not raise."""
    agent = _make_agent(fake_redis_server, storage_db=None)
    weights = LearnerWeights(ta=1.0, narrative=0.0, learner=0.0)
    agent._append_history(weights, trigger="no_db")  # Must not raise


def test_learner_weights_history_api_returns_dict(tmp_path):
    """GET /api/learner/weights/history returns weights as dict (not JSON string).

    Uses a file-based DB because FastAPI runs sync handlers in a thread pool,
    so ':memory:' would create a fresh empty connection per thread.
    """
    db_path = str(tmp_path / "weights_test.db")
    file_db = DatabaseManager(db_path)
    file_db.initialize()
    ts = time.time()
    file_db.execute(
        "INSERT INTO learner_weight_history (ts, weights_json, trigger) VALUES (?, ?, ?)",
        (ts, json.dumps({"ta": "1.1", "narrative": "0.05", "learner": "0.1"}), "weight_update"),
    )
    file_db.commit()

    from dashboard_api.routes.learner import router
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    app = FastAPI()
    app.include_router(router, prefix="/api")

    def _open_db():
        return DatabaseManager(db_path)

    with patch("dashboard_api.routes.learner._open_weight_history_db", side_effect=_open_db):
        resp = TestClient(app).get("/api/learner/weights/history")

    assert resp.status_code == 200
    data = resp.json()
    assert data["count"] == 1
    snap = data["history"][0]
    assert isinstance(snap["weights"], dict), "weights must be a dict, not a JSON string"
    assert float(snap["weights"]["ta"]) == pytest.approx(1.1)
    assert snap["trigger"] == "weight_update"


def test_learner_weights_history_api_empty(tmp_path):
    """GET /api/learner/weights/history returns empty list gracefully."""
    db_path = str(tmp_path / "weights_empty.db")
    file_db = DatabaseManager(db_path)
    file_db.initialize()

    from dashboard_api.routes.learner import router
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    app = FastAPI()
    app.include_router(router, prefix="/api")

    def _open_db():
        return DatabaseManager(db_path)

    with patch("dashboard_api.routes.learner._open_weight_history_db", side_effect=_open_db):
        resp = TestClient(app).get("/api/learner/weights/history")

    assert resp.status_code == 200
    data = resp.json()
    assert data["count"] == 0
    assert data["history"] == []
