"""ExecutorAgent trading.venues — Polymarket-only dispatch via VenueExecutionRouter."""

import copy
from unittest.mock import MagicMock

import pytest

from agents.executor_agent import ExecutorAgent
from contracts import RiskPortfolioState


def test_hl_only_skips_polymarket_risk_path(default_config, redis_client):
    cfg = copy.deepcopy(default_config)
    cfg.trading.venues = ["hyperliquid"]
    agent = ExecutorAgent(cfg, redis_client)
    agent._initialize()
    agent.run_cycle()


def test_polymarket_only_lifecycle_blocked_no_hl(default_config, redis_client):
    cfg = copy.deepcopy(default_config)
    cfg.trading.venues = ["polymarket"]
    agent = ExecutorAgent(cfg, redis_client)
    agent._initialize()
    agent._check_lifecycle = MagicMock(return_value=False)  # type: ignore[method-assign]
    agent.run_cycle()


def test_polymarket_place_uses_router(default_config, redis_client):
    cfg = copy.deepcopy(default_config)
    cfg.trading.venues = ["polymarket"]
    from redis_layer.keys import risk_portfolio
    from redis_layer.operations import RedisOperations

    ro = RedisOperations(redis_client)
    state = RiskPortfolioState(
        status="approved",
        max_size_pct=0.01,
        reason="ok",
        timestamp=1.0,
    )
    ro.hash_set(risk_portfolio(), state.to_redis_hash())

    agent = ExecutorAgent(cfg, redis_client)
    agent._initialize()
    assert agent._venue_router is not None
    submit = MagicMock(wraps=agent._venue_router.submit)
    agent._venue_router.submit = submit  # type: ignore[method-assign]

    agent._place_with_retry("m1", "YES", 5.0, "MAKER_LIMIT")
    assert submit.called
    args = submit.call_args[0][0]
    assert args.venue == "polymarket"
    assert args.symbol == "m1"
