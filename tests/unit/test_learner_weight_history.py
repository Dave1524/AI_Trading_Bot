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
from contracts import LearnerWeights, OrderIntent, TradeLog, TradeOutcome
from redis_layer.client import RedisClient
from redis_layer.keys import learner_health, trade_log
from redis_layer.operations import RedisOperations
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


def _write_trade_log(redis_ops, trade_id, outcome, filled, ts):
    log = TradeLog(
        market_id=f"m_{trade_id}",
        direction="YES",
        size=10.0,
        outcome=outcome,
        pnl_pct=0.01,
        timestamp_placed=ts,
        expected_cost_bps=50.0,
        realized_cost_bps=50.0,
        order_intent=OrderIntent.MAKER_LIMIT,
        filled=filled,
        timestamp_fill=ts,
    )
    redis_ops.hash_set(trade_log(trade_id), log.to_redis_hash())


def test_run_cycle_emits_resolved_trade_count_before_weight_update(fake_redis_server):
    """AGT-01: run_cycle writes a cumulative resolved_trade_count to learner:health
    on every cycle — even with far fewer than learning_update_interval (50) resolved
    trades, so no weight update fires and last_update_trade_count stays 0.

    Only filled, non-ABSTAIN trades count toward resolved_trade_count.
    """
    agent = _make_agent(fake_redis_server, storage_db=None)
    redis_ops = RedisOperations(agent.redis_client)
    now = time.time()

    # 7 resolved trades (filled, win/loss) — well under the 50-trade interval.
    for i in range(7):
        outcome = TradeOutcome.WIN if i % 2 == 0 else TradeOutcome.LOSS
        _write_trade_log(redis_ops, f"resolved_{i}", outcome, filled=True, ts=now - i)
    # Noise that must NOT count: one ABSTAIN and one unfilled trade.
    _write_trade_log(redis_ops, "abstain_0", TradeOutcome.ABSTAIN, filled=True, ts=now - 10)
    _write_trade_log(redis_ops, "unfilled_0", TradeOutcome.WIN, filled=False, ts=now - 11)

    agent.run_cycle()

    raw = redis_ops.string_get(learner_health())
    assert raw is not None
    health = json.loads(raw)
    assert health["resolved_trade_count"] == 7
    # No weight update at <50 resolved trades: the 50-trade boundary counter holds.
    assert int(health.get("last_update_trade_count", 0)) == 0
