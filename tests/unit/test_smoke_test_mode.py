"""Unit tests for PR-O SMOKE_TEST=1 mode in ExecutorAgent."""

import os
import sqlite3
import time
from pathlib import Path
from unittest.mock import MagicMock

import fakeredis

from config.loader import load_config
from contracts import (
    ExitReasonCode,
    LearnerWeights,
    MarketState,
    OrderIntent,
    RiskPortfolioState,
    StrategySignal,
    TradeOutcome,
    InvalidationRules,
)
from redis_layer.client import RedisClient
from redis_layer.operations import RedisOperations

from agents.executor_agent import ExecutorAgent


def _make_redis_and_ops(server) -> tuple[RedisClient, RedisOperations]:
    client = RedisClient(MagicMock())
    client._client = fakeredis.FakeRedis(server=server, decode_responses=True)
    client._connected = True
    return client, RedisOperations(client)


def _write_minimal_risk_and_signal(ops: RedisOperations, market_id: str) -> None:
    """Populate minimal risk:portfolio and TA signal so run_cycle can execute without placing real trades."""
    rps = RiskPortfolioState(
        status="approved",
        reason="ok",
        max_size_pct=0.0,
        timestamp=time.time(),
    )
    ops.hash_set("risk:portfolio", rps.to_redis_hash())
    signal = StrategySignal(
        market_state=MarketState.RANGE,
        setup_id="test_setup",
        direction="YES",
        probability=0.55,
        confidence=0.70,
        expected_edge_bps=100.0,
        expected_cost_bps=50.0,
        ev_after_costs_bps=50.0,
        expected_fill_prob=0.9,
        time_horizon_sec=300,
        invalidations=InvalidationRules(),
        order_intent=OrderIntent.MAKER_LIMIT,
        tags=[],
    )
    ops.hash_set(f"signal:ta:{market_id}", signal.to_redis_hash())
    lw = LearnerWeights(ta=1.0, narrative=0.0, learner=0.0)
    ops.hash_set("learner:weights:current", lw.to_redis_hash())


def test_smoke_writes_redis_entry(fake_redis_server, monkeypatch):
    monkeypatch.setenv("SMOKE_TEST", "1")
    config = load_config()
    client, ops = _make_redis_and_ops(fake_redis_server)

    agent = ExecutorAgent(config, client, storage_db=None)
    agent._initialize()
    agent.redis_ops = ops

    keys = ops.keys_scan("trade:log:smoke_test_market:*", count=10_000, page_size=500)
    assert len(keys) == 1
    h = ops.hash_get(keys[0])
    assert h["market_id"] == "smoke_test_market"
    assert h["direction"] == "YES"
    assert h["is_smoke_test"] == "true"
    assert h["outcome"] in ("win", TradeOutcome.WIN.value)
    assert h.get("setup_id") == "smoke_test"


def test_smoke_writes_sqlite_when_storage_enabled(tmp_path, fake_redis_server, monkeypatch):
    monkeypatch.setenv("SMOKE_TEST", "1")
    config = load_config()
    db_path = tmp_path / "smoke.db"
    # Ensure storage is enabled and points at our temp DB
    config.storage.enabled = True
    config.storage.sqlite_path = str(db_path)

    client, ops = _make_redis_and_ops(fake_redis_server)

    from storage.database import DatabaseManager

    storage_db = DatabaseManager(str(db_path))
    storage_db.initialize()

    agent = ExecutorAgent(config, client, storage_db=storage_db)
    agent._initialize()
    agent.redis_ops = ops

    conn = sqlite3.connect(db_path)
    try:
        cur = conn.execute("SELECT COUNT(*) FROM trades WHERE setup_id='smoke_test' AND simulated=1")
        (count,) = cur.fetchone()
        assert count == 1
    finally:
        conn.close()


def test_smoke_does_not_run_in_normal_mode(fake_redis_server, monkeypatch):
    monkeypatch.delenv("SMOKE_TEST", raising=False)
    config = load_config()
    client, ops = _make_redis_and_ops(fake_redis_server)

    agent = ExecutorAgent(config, client, storage_db=None)
    agent._initialize()
    agent.redis_ops = ops

    keys = ops.keys_scan("trade:log:smoke_test_market:*", count=10_000, page_size=500)
    assert keys == []


def test_smoke_does_not_affect_run_cycle(fake_redis_server, monkeypatch):
    monkeypatch.setenv("SMOKE_TEST", "1")
    config = load_config()
    client, ops = _make_redis_and_ops(fake_redis_server)

    from redis_layer.keys import pipeline_active_market_ids, system_data_stale

    ops.string_set(system_data_stale(), "0")
    ops.string_set(pipeline_active_market_ids(), '["mkt1"]')
    _write_minimal_risk_and_signal(ops, "mkt1")

    agent = ExecutorAgent(config, client, storage_db=None)
    agent._initialize()
    agent.redis_ops = ops

    # One smoke entry from _initialize
    initial_keys = ops.keys_scan("trade:log:smoke_test_market:*", count=10_000, page_size=500)
    assert len(initial_keys) == 1

    # run_cycle should not create additional smoke entries
    agent.run_cycle()
    keys_after = ops.keys_scan("trade:log:smoke_test_market:*", count=10_000, page_size=500)
    assert len(keys_after) == 1

