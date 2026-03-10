"""Unit tests for PR-R: paper+dev min-ticket floor sizing."""

import logging
import time
from unittest.mock import MagicMock

import fakeredis

from config.loader import load_config
from contracts import (
    InvalidationRules,
    LearnerWeights,
    MarketState,
    OrderIntent,
    RiskPortfolioState,
    StrategySignal,
)
from redis_layer.client import RedisClient
from redis_layer.keys import pipeline_active_market_ids, system_data_stale
from redis_layer.operations import RedisOperations

from agents.executor_agent import ExecutorAgent


def _make_redis_and_ops(server) -> tuple[RedisClient, RedisOperations]:
    client = RedisClient(MagicMock())
    client._client = fakeredis.FakeRedis(server=server, decode_responses=True)
    client._connected = True
    return client, RedisOperations(client)


def _write_signal(ops: RedisOperations, market_id: str, ev_after_costs_bps: float = 50.0) -> None:
    signal = StrategySignal(
        market_state=MarketState.RANGE,
        setup_id="wyckoff_spring",
        direction="YES",
        probability=0.55,
        confidence=0.65,
        expected_edge_bps=100.0,
        expected_cost_bps=50.0,
        ev_after_costs_bps=ev_after_costs_bps,
        expected_fill_prob=0.9,
        time_horizon_sec=300,
        invalidations=InvalidationRules(),
        order_intent=OrderIntent.MAKER_LIMIT,
        tags=[],
    )
    ops.hash_set(f"signal:ta:{market_id}", signal.to_redis_hash())
    lw = LearnerWeights(ta=1.0, narrative=0.0, learner=0.0)
    ops.hash_set("learner:weights:current", lw.to_redis_hash())


def test_floor_applied_when_approved_size_zero(fake_redis_server, caplog):
    caplog.set_level(logging.INFO)
    config = load_config()
    # Allow EV gate to pass so we can exercise min-ticket floor behavior.
    config.playbook.min_edge_buffer_bps = 0.0
    config.executor.paper_mode = True
    config.executor.paper_dev_min_ticket_usd = 1.0
    client, ops = _make_redis_and_ops(fake_redis_server)

    ops.string_set(system_data_stale(), "0")
    ops.string_set(pipeline_active_market_ids(), '["mkt1"]')
    ops.hash_set("risk:portfolio", RiskPortfolioState(
        status="approved", reason="ok", max_size_pct=0.0, timestamp=time.time(),
    ).to_redis_hash())
    _write_signal(ops, "mkt1", ev_after_costs_bps=50.0)

    from executor import PlaceResult
    mock_clob = MagicMock()
    mock_clob.place_order.return_value = PlaceResult(success=True)

    agent = ExecutorAgent(config, client, clob_adapter=mock_clob, storage_db=None)
    agent._initialize()
    agent.redis_ops = ops
    agent.run_cycle()

    assert "event=min_ticket_floor_applied" in caplog.text
    keys = ops.keys_scan("paper:position:*", count=100, page_size=50)
    assert len(keys) == 1
    h = ops.hash_get(keys[0])
    assert float(h["size"]) == 1.0


def test_floor_not_applied_on_veto(fake_redis_server, caplog):
    caplog.set_level(logging.INFO)
    config = load_config()
    config.playbook.min_edge_buffer_bps = 0.0
    config.executor.paper_mode = True
    config.executor.paper_dev_min_ticket_usd = 1.0
    client, ops = _make_redis_and_ops(fake_redis_server)

    ops.string_set(system_data_stale(), "0")
    ops.string_set(pipeline_active_market_ids(), '["mkt1"]')
    ops.hash_set("risk:portfolio", RiskPortfolioState(
        status="veto", reason="daily_cap", max_size_pct=0.0, timestamp=time.time(),
    ).to_redis_hash())
    _write_signal(ops, "mkt1")

    mock_clob = MagicMock()
    from executor import PlaceResult
    mock_clob.place_order.return_value = PlaceResult(success=True)

    agent = ExecutorAgent(config, client, clob_adapter=mock_clob, storage_db=None)
    agent._initialize()
    agent.redis_ops = ops
    agent.run_cycle()

    assert "event=min_ticket_floor_applied" not in caplog.text
    keys = ops.keys_scan("paper:position:*", count=100, page_size=50)
    assert len(keys) == 0


def test_floor_not_applied_in_live_mode(fake_redis_server, caplog):
    caplog.set_level(logging.INFO)
    config = load_config()
    config.playbook.min_edge_buffer_bps = 0.0
    config.executor.paper_mode = False
    config.executor.paper_dev_min_ticket_usd = 1.0
    client, ops = _make_redis_and_ops(fake_redis_server)

    ops.string_set(system_data_stale(), "0")
    ops.string_set(pipeline_active_market_ids(), '["mkt1"]')
    ops.hash_set("risk:portfolio", RiskPortfolioState(
        status="approved", reason="ok", max_size_pct=0.0, timestamp=time.time(),
    ).to_redis_hash())
    _write_signal(ops, "mkt1")

    from executor import PlaceResult
    mock_clob = MagicMock()
    mock_clob.place_order.return_value = PlaceResult(success=True)

    agent = ExecutorAgent(config, client, clob_adapter=mock_clob, storage_db=None)
    agent._initialize()
    agent.redis_ops = ops
    agent.run_cycle()

    assert "event=min_ticket_floor_applied" not in caplog.text


def test_floor_not_applied_when_disabled(fake_redis_server, caplog):
    caplog.set_level(logging.INFO)
    config = load_config()
    config.playbook.min_edge_buffer_bps = 0.0
    config.executor.paper_mode = True
    config.executor.paper_dev_min_ticket_usd = 0.0
    client, ops = _make_redis_and_ops(fake_redis_server)

    ops.string_set(system_data_stale(), "0")
    ops.string_set(pipeline_active_market_ids(), '["mkt1"]')
    ops.hash_set("risk:portfolio", RiskPortfolioState(
        status="approved", reason="ok", max_size_pct=0.0, timestamp=time.time(),
    ).to_redis_hash())
    _write_signal(ops, "mkt1")

    mock_clob = MagicMock()
    from executor import PlaceResult
    mock_clob.place_order.return_value = PlaceResult(success=True)

    agent = ExecutorAgent(config, client, clob_adapter=mock_clob, storage_db=None)
    agent._initialize()
    agent.redis_ops = ops
    agent.run_cycle()

    assert "event=size_zero_skip" in caplog.text
    keys = ops.keys_scan("paper:position:*", count=100, page_size=50)
    assert len(keys) == 0


def test_ev_rule_still_rejects_even_with_floor(fake_redis_server, caplog):
    caplog.set_level(logging.INFO)
    config = load_config()
    # Here we explicitly want EV rule to reject.
    config.playbook.min_edge_buffer_bps = 5.0
    config.executor.paper_mode = True
    config.executor.paper_dev_min_ticket_usd = 1.0
    client, ops = _make_redis_and_ops(fake_redis_server)

    ops.string_set(system_data_stale(), "0")
    ops.string_set(pipeline_active_market_ids(), '["mkt1"]')
    ops.hash_set("risk:portfolio", RiskPortfolioState(
        status="approved", reason="ok", max_size_pct=0.003, timestamp=time.time(),
    ).to_redis_hash())
    _write_signal(ops, "mkt1", ev_after_costs_bps=2.0)

    mock_clob = MagicMock()
    from executor import PlaceResult
    mock_clob.place_order.return_value = PlaceResult(success=True)

    agent = ExecutorAgent(config, client, clob_adapter=mock_clob, storage_db=None)
    agent._initialize()
    agent.redis_ops = ops
    agent.run_cycle()

    assert "event=signal_rejected" in caplog.text and "ev_below_buffer" in caplog.text
    keys = ops.keys_scan("paper:position:*", count=100, page_size=50)
    assert len(keys) == 0


def test_floor_size_is_exact_usd_amount(fake_redis_server):
    config = load_config()
    config.playbook.min_edge_buffer_bps = 0.0
    config.executor.paper_mode = True
    config.executor.paper_dev_min_ticket_usd = 2.5
    config.executor.paper_capital_usd = 1000.0
    client, ops = _make_redis_and_ops(fake_redis_server)

    ops.string_set(system_data_stale(), "0")
    ops.string_set(pipeline_active_market_ids(), '["mkt1"]')
    ops.hash_set("risk:portfolio", RiskPortfolioState(
        status="approved", reason="ok", max_size_pct=0.0, timestamp=time.time(),
    ).to_redis_hash())
    _write_signal(ops, "mkt1", ev_after_costs_bps=50.0)

    from executor import PlaceResult
    mock_clob = MagicMock()
    mock_clob.place_order.return_value = PlaceResult(success=True)

    agent = ExecutorAgent(config, client, clob_adapter=mock_clob, storage_db=None)
    agent._initialize()
    agent.redis_ops = ops
    agent.run_cycle()

    keys = ops.keys_scan("paper:position:*", count=100, page_size=50)
    assert len(keys) == 1
    h = ops.hash_get(keys[0])
    assert float(h["size"]) == 2.5
