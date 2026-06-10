import json
import sqlite3
import time

import fakeredis
import pytest

from config.schema import RedisConfig
from contracts import LearnerWeights, OrderIntent, TradeLog, TradeOutcome
from redis_layer.client import RedisClient
from redis_layer.keys import (
    learner_weights_current,
    learner_weights_current_regime,
    learner_weights_history,
    system_regime_current,
    trade_log,
)
from redis_layer.operations import RedisOperations
from storage.database import DatabaseManager


def _make_agent(fake_redis_server, storage_db=None):
    from agents.learner_agent import MetaLearnerAgent
    from config.loader import load_config

    config = load_config()
    rc = RedisClient(RedisConfig())
    rc._client = fakeredis.FakeRedis(server=fake_redis_server, decode_responses=True)
    rc._connected = True
    return MetaLearnerAgent(config, rc, storage_db=storage_db)


def _write_trade_log(redis_ops, trade_id: str, outcome: TradeOutcome, ts: float) -> None:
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
        filled=True,
        timestamp_fill=ts,
    )
    redis_ops.hash_set(trade_log(trade_id), log.to_redis_hash())


def test_learner_weight_history_migration_is_idempotent(tmp_path):
    db_path = str(tmp_path / "legacy.db")
    conn = sqlite3.connect(db_path)
    conn.execute(
        """CREATE TABLE learner_weight_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ts REAL NOT NULL,
            weights_json TEXT NOT NULL,
            trigger TEXT NOT NULL DEFAULT 'weight_update'
        )"""
    )
    conn.commit()
    conn.close()

    db = DatabaseManager(db_path)
    db.initialize()
    db.initialize()

    columns = {row["name"] for row in db.execute("PRAGMA table_info(learner_weight_history)")}
    assert {
        "update_id",
        "regime",
        "previous_weights_json",
        "window_first_trade_id",
        "window_last_trade_id",
        "window_first_ts",
        "window_last_ts",
        "trade_count",
        "train_count",
        "holdout_count",
        "train_win_rate",
        "holdout_win_rate",
        "baseline_win_rate",
    }.issubset(columns)


def test_run_cycle_writes_weight_provenance_to_sqlite_and_redis(fake_redis_server, tmp_path):
    db = DatabaseManager(str(tmp_path / "learner.db"))
    db.initialize()
    agent = _make_agent(fake_redis_server, storage_db=db)
    redis_ops = RedisOperations(agent.redis_client)
    agent._initialize()
    redis_ops.string_set(system_regime_current(), json.dumps({"regime": "ranging"}))

    base_ts = time.time() - 120
    for i in range(60):
        _write_trade_log(redis_ops, f"prov_{i:02d}", TradeOutcome.WIN, base_ts + i)

    previous = redis_ops.hash_get(learner_weights_current_regime("ranging"))
    agent.run_cycle()

    row = dict(
        db.execute(
            "SELECT * FROM learner_weight_history ORDER BY id DESC LIMIT 1"
        ).fetchone()
    )
    assert row["update_id"]
    assert row["trigger"] == "weight_update"
    assert row["regime"] == "ranging"
    assert json.loads(row["previous_weights_json"]) == previous
    assert float(json.loads(row["weights_json"])["learner"]) > float(previous["learner"])
    assert row["trade_count"] == 60
    assert row["train_count"] == 48
    assert row["holdout_count"] == 12
    assert row["window_first_trade_id"] == "prov_00"
    assert row["window_last_trade_id"] == "prov_59"
    assert row["window_first_ts"] == pytest.approx(base_ts)
    assert row["window_last_ts"] == pytest.approx(base_ts + 59)
    assert row["train_win_rate"] == pytest.approx(1.0)
    assert row["holdout_win_rate"] == pytest.approx(1.0)
    assert row["baseline_win_rate"] == pytest.approx(0.52)

    redis_entry = json.loads(redis_ops.list_range(learner_weights_history(), -1, -1)[0])
    assert redis_entry["update_id"] == row["update_id"]
    assert redis_entry["new_weights_json"] == row["weights_json"]
    assert redis_entry["weights_json"] == row["weights_json"]
    assert redis_entry["previous_weights_json"] == row["previous_weights_json"]
    assert redis_entry["window_first_trade_id"] == "prov_00"


def test_dashboard_weight_history_keeps_existing_response_shape(tmp_path):
    db_path = str(tmp_path / "weights_test.db")
    db = DatabaseManager(db_path)
    db.initialize()
    db.execute(
        """INSERT INTO learner_weight_history (
            ts, weights_json, trigger, update_id, regime, previous_weights_json,
            trade_count, train_count, holdout_count, train_win_rate,
            holdout_win_rate, baseline_win_rate
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            123.0,
            json.dumps({"ta": "1.0", "narrative": "0.0", "learner": "0.05"}),
            "weight_update",
            "upd_test",
            "ranging",
            json.dumps({"ta": "1.0", "narrative": "0.0", "learner": "0.0"}),
            60,
            48,
            12,
            1.0,
            1.0,
            0.52,
        ),
    )
    db.commit()

    from dashboard_api.routes.learner import router
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from unittest.mock import patch

    app = FastAPI()
    app.include_router(router, prefix="/api")

    with patch(
        "dashboard_api.routes.learner._open_weight_history_db",
        return_value=DatabaseManager(db_path),
    ):
        resp = TestClient(app).get("/api/learner/weights/history")

    assert resp.status_code == 200
    data = resp.json()
    assert data["count"] == 1
    assert data["history"][0] == {
        "ts": 123.0,
        "weights": {"ta": 1.0, "narrative": 0.0, "learner": 0.05},
        "trigger": "weight_update",
    }


def test_rollback_by_update_id_restores_previous_weights_and_mirrors(
    fake_redis_server, tmp_path
):
    from scripts.rollback_learner_weights import rollback_learner_weights

    db = DatabaseManager(str(tmp_path / "learner.db"))
    db.initialize()
    server = fakeredis.FakeRedis(server=fake_redis_server, decode_responses=True)
    rc = RedisClient(RedisConfig())
    rc._client = server
    rc._connected = True
    redis_ops = RedisOperations(rc)

    previous = LearnerWeights(ta=1.0, narrative=0.0, learner=0.0).to_redis_hash()
    new = LearnerWeights(ta=1.0, narrative=0.0, learner=0.05).to_redis_hash()
    redis_ops.hash_set(learner_weights_current_regime("ranging"), new)
    redis_ops.hash_set(learner_weights_current(), new)
    db.execute(
        """INSERT INTO learner_weight_history (
            ts, weights_json, trigger, update_id, regime, previous_weights_json
        ) VALUES (?, ?, ?, ?, ?, ?)""",
        (
            time.time(),
            json.dumps(new),
            "weight_update",
            "upd_rollback",
            "ranging",
            json.dumps(previous),
        ),
    )
    db.commit()

    restored = rollback_learner_weights(
        redis_ops=redis_ops,
        storage_db=db,
        update_id="upd_rollback",
    )

    assert restored["trigger"] == "rollback"
    assert restored["rollback_target_update_id"] == "upd_rollback"
    assert redis_ops.hash_get(learner_weights_current_regime("ranging")) == previous
    assert redis_ops.hash_get(learner_weights_current()) == previous
    history_entry = json.loads(redis_ops.list_range(learner_weights_history(), -1, -1)[0])
    assert history_entry["trigger"] == "rollback"
    assert history_entry["new_weights_json"] == json.dumps(previous)


def test_parse_legacy_redis_history_entry_for_revert_compatibility():
    from learner.provenance import weights_from_history_entry

    raw = json.dumps({"ta": "1.0", "narrative": "0.0", "learner": "0.25"})

    weights = weights_from_history_entry(raw)

    assert weights == {"ta": "1.0", "narrative": "0.0", "learner": "0.25"}
