"""Unit tests for PR-N: cycle summaries, WARNING logs for empty/skip, RUN_TRACE_ID, stale key TTL."""

import importlib.util
import json
import os
import sys
from unittest.mock import MagicMock

import fakeredis
import pytest

from config.loader import load_config
from config.schema import GlobalConfig
from contracts import (
    InvalidationRules,
    LearnerWeights,
    MarketState,
    OrderIntent,
    RiskPortfolioState,
    StrategySignal,
)
from redis_layer.client import RedisClient
from redis_layer.keys import (
    executor_decisions,
    pipeline_active_market_ids,
    risk_portfolio,
    signal_ta,
    system_data_stale,
)
from redis_layer.operations import RedisOperations

from agents.executor_agent import ExecutorAgent
from agents.risk_agent import RiskManagerAgent
from agents.ta_agent import TechnicalAnalystAgent
from data_pipeline.pipeline_agent import PipelineAgent


def _load_run_agent_module():
    repo_root = os.path.join(os.path.dirname(__file__), "..", "..")
    path = os.path.join(repo_root, "scripts", "run_agent.py")
    spec = importlib.util.spec_from_file_location("run_agent", path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.path.insert(0, repo_root)
    spec.loader.exec_module(mod)
    return mod


def test_run_trace_id_generated_and_propagated():
    mod = _load_run_agent_module()
    if "RUN_TRACE_ID" in os.environ:
        del os.environ["RUN_TRACE_ID"]
    rtid = mod._ensure_run_trace_id()
    assert rtid.startswith("run_")
    assert len(rtid) == 12
    assert os.environ.get("RUN_TRACE_ID") == rtid


def test_ta_warns_when_no_markets_in_config_and_redis_empty(caplog, redis_client, default_config):
    default_config.data_pipeline.market_ids = []
    redis_ops = RedisOperations(redis_client)
    agent = TechnicalAnalystAgent(config=default_config, redis_client=redis_client)
    agent._initialize()
    agent.redis_ops = redis_ops
    with caplog.at_level("WARNING"):
        agent.run_cycle()
    assert any("event=no_markets" in rec.message and rec.levelname == "WARNING" for rec in caplog.records)
    assert any("agent=ta" in rec.message for rec in caplog.records)


def test_risk_warns_when_no_markets(caplog, redis_client, default_config):
    default_config.data_pipeline.market_ids = []
    redis_ops = RedisOperations(redis_client)
    redis_ops.string_set(system_data_stale(), "0")
    agent = RiskManagerAgent(config=default_config, redis_client=redis_client)
    agent._initialize()
    agent.redis_ops = redis_ops
    with caplog.at_level("WARNING"):
        agent.run_cycle()
    assert any("event=no_markets" in rec.message and rec.levelname == "WARNING" for rec in caplog.records)
    assert any("agent=risk" in rec.message for rec in caplog.records)


def test_executor_warns_size_zero(caplog, fake_redis_server):
    config = load_config()
    # For this test we want to exercise the size_zero path, not the EV buffer gate.
    config.playbook.min_edge_buffer_bps = 0.0
    config.executor.paper_dev_min_ticket_usd = 0.0  # disable floor so size=0 → size_zero_skip warning
    client = RedisClient(MagicMock())
    client._client = fakeredis.FakeRedis(server=fake_redis_server, decode_responses=True)
    client._connected = True
    ops = RedisOperations(client)
    ops.string_set(system_data_stale(), "0")
    ops.string_set(pipeline_active_market_ids(), json.dumps(["mkt1"]))
    rps = RiskPortfolioState(
        status="approved",
        reason="ok",
        max_size_pct=0.0,
        timestamp=0.0,
    )
    ops.hash_set(risk_portfolio(), rps.to_redis_hash())
    signal = StrategySignal(
        market_state=MarketState.RANGE,
        setup_id="test",
        direction="YES",
        probability=0.55,
        confidence=0.65,
        expected_edge_bps=100.0,
        expected_cost_bps=50.0,
        ev_after_costs_bps=50.0,
        expected_fill_prob=0.9,
        time_horizon_sec=300,
        invalidations=InvalidationRules(price_below=0.4, price_above=0.8, time_expiry_sec=600),
        order_intent=OrderIntent.MAKER_LIMIT,
        tags=[],
    )
    ops.hash_set(signal_ta("mkt1"), signal.to_redis_hash())
    lw = LearnerWeights(ta=1.0, narrative=0.0, learner=0.0)
    ops.hash_set("learner:weights:current", lw.to_redis_hash())
    agent = ExecutorAgent(config, client)
    agent._initialize()
    agent.redis_ops = ops
    with caplog.at_level("WARNING"):
        agent.run_cycle()
    assert any("event=size_zero_skip" in rec.message and rec.levelname == "WARNING" for rec in caplog.records)
    assert any("market_id=mkt1" in rec.message or "mkt1" in rec.message for rec in caplog.records)
    # Decision stream should record a skip_market event with reason=size_zero
    entries = ops.stream_range(executor_decisions())
    assert any(
        fields.get("market_id") == "mkt1"
        and fields.get("decision") == "skip_market"
        and fields.get("reason") == "size_zero"
        for _id, fields in entries
    )


def test_executor_warns_signal_abstain(caplog, fake_redis_server):
    config = load_config()
    client = RedisClient(MagicMock())
    client._client = fakeredis.FakeRedis(server=fake_redis_server, decode_responses=True)
    client._connected = True
    ops = RedisOperations(client)
    ops.string_set(system_data_stale(), "0")
    ops.string_set(pipeline_active_market_ids(), json.dumps(["mkt1"]))
    rps = RiskPortfolioState(
        status="approved",
        reason="ok",
        max_size_pct=0.003,
        timestamp=0.0,
    )
    ops.hash_set(risk_portfolio(), rps.to_redis_hash())
    signal = StrategySignal(
        market_state=MarketState.RANGE,
        setup_id="test",
        direction="YES",
        probability=0.50,
        confidence=0.40,
        expected_edge_bps=100.0,
        expected_cost_bps=50.0,
        ev_after_costs_bps=50.0,
        expected_fill_prob=0.9,
        time_horizon_sec=300,
        invalidations=InvalidationRules(price_below=0.4, price_above=0.8, time_expiry_sec=600),
        order_intent=OrderIntent.MAKER_LIMIT,
        tags=[],
    )
    ops.hash_set(signal_ta("mkt1"), signal.to_redis_hash())
    lw = LearnerWeights(ta=1.0, narrative=0.0, learner=0.0)
    ops.hash_set("learner:weights:current", lw.to_redis_hash())
    agent = ExecutorAgent(config, client)
    agent._initialize()
    agent.redis_ops = ops
    with caplog.at_level("WARNING"):
        agent.run_cycle()
    assert any("event=signal_abstain" in rec.message and rec.levelname == "WARNING" for rec in caplog.records)
    assert any("mkt1" in rec.message for rec in caplog.records)
    # Decision stream should record a skip_market event with reason=signal_abstain
    entries = ops.stream_range(executor_decisions())
    assert any(
        fields.get("market_id") == "mkt1"
        and fields.get("decision") == "skip_market"
        and fields.get("reason") == "signal_abstain"
        for _id, fields in entries
    )


def test_executor_cycle_summary_logged(caplog, fake_redis_server):
    config = load_config()
    client = RedisClient(MagicMock())
    client._client = fakeredis.FakeRedis(server=fake_redis_server, decode_responses=True)
    client._connected = True
    ops = RedisOperations(client)
    ops.string_set(system_data_stale(), "0")
    ops.string_set(pipeline_active_market_ids(), json.dumps(["mkt1"]))
    rps = RiskPortfolioState(
        status="approved",
        reason="ok",
        max_size_pct=0.0,
        timestamp=0.0,
    )
    ops.hash_set(risk_portfolio(), rps.to_redis_hash())
    agent = ExecutorAgent(config, client)
    agent._initialize()
    agent.redis_ops = ops
    with caplog.at_level("INFO"):
        agent.run_cycle()
    assert any("event=executor_cycle_complete" in rec.message for rec in caplog.records)


def test_pipeline_stale_key_has_ttl(redis_client, default_config):
    agent = PipelineAgent(config=default_config, redis_client=redis_client)
    agent._initialize()
    agent.redis_ops.string_set(system_data_stale(), "0")
    agent._run_pipeline_publish([], 0.0, False)
    ttl = agent.redis_ops._r.ttl(system_data_stale())
    assert ttl > 0


def test_ta_cycle_summary_logged(caplog, redis_client, default_config):
    default_config.data_pipeline.market_ids = []
    redis_ops = RedisOperations(redis_client)
    redis_ops.string_set(pipeline_active_market_ids(), json.dumps(["m1"]))
    redis_ops.string_set(system_data_stale(), "0")
    agent = TechnicalAnalystAgent(config=default_config, redis_client=redis_client)
    agent._initialize()
    agent.redis_ops = redis_ops
    with caplog.at_level("INFO"):
        agent.run_cycle()
    assert any("event=ta_cycle_complete" in rec.message for rec in caplog.records)


def test_risk_cycle_summary_logged(caplog, redis_client, default_config):
    default_config.data_pipeline.market_ids = []
    redis_ops = RedisOperations(redis_client)
    redis_ops.string_set(system_data_stale(), "0")
    agent = RiskManagerAgent(config=default_config, redis_client=redis_client)
    agent._initialize()
    agent.redis_ops = redis_ops
    with caplog.at_level("INFO"):
        agent.run_cycle()
    assert any("event=risk_cycle_complete" in rec.message for rec in caplog.records)
