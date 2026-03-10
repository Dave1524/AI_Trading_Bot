"""Unit tests for PR-P: pending trade log at paper entry + delete on settlement."""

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
from executor import PaperPosition, PaperPositionTracker
from redis_layer.client import RedisClient
from redis_layer.keys import paper_position, pipeline_active_market_ids, system_data_stale, trade_pending
from redis_layer.operations import RedisOperations

from agents.executor_agent import ExecutorAgent


def _make_redis_and_ops(server) -> tuple[RedisClient, RedisOperations]:
    client = RedisClient(MagicMock())
    client._client = fakeredis.FakeRedis(server=server, decode_responses=True)
    client._connected = True
    return client, RedisOperations(client)


def _write_risk_and_signal(ops: RedisOperations, market_id: str, max_size_pct: float = 0.003) -> None:
    rps = RiskPortfolioState(
        status="approved",
        reason="ok",
        max_size_pct=max_size_pct,
        timestamp=time.time(),
    )
    ops.hash_set("risk:portfolio", rps.to_redis_hash())
    signal = StrategySignal(
        market_state=MarketState.RANGE,
        setup_id="wyckoff_spring",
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


def test_pending_key_written_when_position_opened(fake_redis_server):
    config = load_config()
    # Let EV gate pass so we can observe pending-key behavior.
    config.playbook.min_edge_buffer_bps = 0.0
    config.executor.paper_mode = True
    client, ops = _make_redis_and_ops(fake_redis_server)

    ops.string_set(system_data_stale(), "0")
    ops.string_set(pipeline_active_market_ids(), '["mkt1"]')
    _write_risk_and_signal(ops, "mkt1", max_size_pct=0.003)

    mock_clob = MagicMock()
    from executor import PlaceResult
    mock_clob.place_order.return_value = PlaceResult(success=True)

    agent = ExecutorAgent(config, client, clob_adapter=mock_clob, storage_db=None)
    agent._initialize()
    agent.redis_ops = ops

    agent.run_cycle()

    pending_keys = ops.keys_scan("trade:pending:*", count=100, page_size=50)
    assert len(pending_keys) == 1
    assert "trade:pending:mkt1" in pending_keys
    h = ops.hash_get("trade:pending:mkt1")
    assert h["status"] == "open"
    assert h["direction"] in ("YES", "NO")
    assert h["market_id"] == "mkt1"


def test_pending_key_has_ttl(fake_redis_server):
    config = load_config()
    config.playbook.min_edge_buffer_bps = 0.0
    config.executor.paper_mode = True
    client, ops = _make_redis_and_ops(fake_redis_server)

    ops.string_set(system_data_stale(), "0")
    ops.string_set(pipeline_active_market_ids(), '["mkt1"]')
    _write_risk_and_signal(ops, "mkt1", max_size_pct=0.003)

    mock_clob = MagicMock()
    from executor import PlaceResult
    mock_clob.place_order.return_value = PlaceResult(success=True)

    agent = ExecutorAgent(config, client, clob_adapter=mock_clob, storage_db=None)
    agent._initialize()
    agent.redis_ops = ops

    agent.run_cycle()

    # Fakeredis supports ttl
    ttl = ops._r.ttl("trade:pending:mkt1")
    assert ttl > 0


def test_pending_key_deleted_after_settlement(fake_redis_server):
    config = load_config()
    config.executor.paper_mode = True
    client, ops = _make_redis_and_ops(fake_redis_server)

    now_ts = time.time()
    position = PaperPosition(
        trade_id=f"mkt1:{int(now_ts * 1000)}",
        market_id="mkt1",
        direction="YES",
        size=10.0,
        entry_odds=0.55,
        entry_time=now_ts - 400,
        time_horizon_sec=300,
        time_in_trade_exit_sec=120,
        price_below=0.45,
        price_above=0.75,
        expected_cost_bps=50.0,
        setup_id="wyckoff_spring",
        order_intent="MAKER_LIMIT",
        gas_usd=0.01,
    )
    tracker = PaperPositionTracker(ops)
    tracker.store(position)
    ops.hash_set(trade_pending("mkt1"), {
        "trade_id": position.trade_id,
        "market_id": "mkt1",
        "direction": "YES",
        "size": "10.0",
        "entry_odds": "0.55",
        "entry_time": str(position.entry_time),
        "setup_id": "wyckoff_spring",
        "order_intent": "MAKER_LIMIT",
        "status": "open",
    })
    ops.set_ttl(trade_pending("mkt1"), 900)
    ops.hash_set("market:mkt1:odds", {"mid": "0.58"})
    ops.string_set(pipeline_active_market_ids(), '["mkt1"]')

    agent = ExecutorAgent(config, client, storage_db=None)
    agent._initialize()
    agent.redis_ops = ops

    agent._settle_open_positions(now_ts)

    assert not ops.exists(trade_pending("mkt1"))
    log_keys = ops.keys_scan("trade:log:mkt1:*", count=100, page_size=50)
    assert len(log_keys) >= 1


def test_no_pending_key_written_when_size_zero(fake_redis_server):
    config = load_config()
    config.playbook.min_edge_buffer_bps = 0.0
    config.executor.paper_mode = True
    config.executor.paper_dev_min_ticket_usd = 0.0  # disable floor so size=0 → skip, no pending key
    client, ops = _make_redis_and_ops(fake_redis_server)

    ops.string_set(system_data_stale(), "0")
    ops.string_set(pipeline_active_market_ids(), '["mkt1"]')
    _write_risk_and_signal(ops, "mkt1", max_size_pct=0.0)

    mock_clob = MagicMock()
    from executor import PlaceResult
    mock_clob.place_order.return_value = PlaceResult(success=True)

    agent = ExecutorAgent(config, client, clob_adapter=mock_clob, storage_db=None)
    agent._initialize()
    agent.redis_ops = ops

    agent.run_cycle()

    pending_keys = ops.keys_scan("trade:pending:*", count=100, page_size=50)
    assert len(pending_keys) == 0
