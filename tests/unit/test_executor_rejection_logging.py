"""Unit tests for ExecutorAgent rejection-rate logging (AC-H-03)."""

import logging
import time
from unittest.mock import MagicMock, patch

import fakeredis
import pytest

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
from redis_layer.keys import (
    learner_weights_current,
    market_odds,
    pipeline_active_market_ids,
    risk_portfolio,
    signal_ta,
    system_data_stale,
)
from redis_layer.operations import RedisOperations

from agents.executor_agent import ExecutorAgent


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_executor(server) -> tuple[ExecutorAgent, RedisOperations]:
    config = load_config()
    redis_cfg = MagicMock()
    client = RedisClient(redis_cfg)
    client._client = fakeredis.FakeRedis(server=server, decode_responses=True)
    client._connected = True
    agent = ExecutorAgent(config, client)
    agent._initialize()
    return agent, agent.redis_ops


def _write_ready_state(ops: RedisOperations, market_id: str, ev_bps: float) -> None:
    """Populate Redis so executor can proceed to the consumption rule check."""
    # Data not stale
    ops.string_set(system_data_stale(), "0")

    # Risk portfolio: approved
    rps = RiskPortfolioState(
        status="approved",
        reason="ok",
        max_size_pct=0.003,
        timestamp=time.time(),
    )
    ops.hash_set(risk_portfolio(), rps.to_redis_hash())

    # Active market
    import json
    ops.string_set(pipeline_active_market_ids(), json.dumps([market_id]))

    # TA signal with given ev_after_costs_bps
    signal = StrategySignal(
        market_state=MarketState.RANGE,
        setup_id="test_setup",
        direction="YES",
        probability=0.65,
        confidence=0.75,
        expected_edge_bps=200.0,
        expected_cost_bps=50.0,
        ev_after_costs_bps=ev_bps,
        expected_fill_prob=0.90,
        time_horizon_sec=300,
        invalidations=InvalidationRules(
            price_below=0.45,
            price_above=0.85,
            time_expiry_sec=600,
        ),
        order_intent=OrderIntent.MAKER_LIMIT,
        tags=[],
    )
    ops.hash_set(signal_ta(market_id), signal.to_redis_hash())

    # Learner weights (cold start)
    lw = LearnerWeights(ta=1.0, narrative=0.0, learner=0.0)
    ops.hash_set(learner_weights_current(), lw.to_redis_hash())


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

class TestRejectionLogging:
    """AC-H-03: consumption-rule rejection emits structured log with required fields."""

    def test_rejection_emits_structured_log(self, caplog):
        """When ev_after_costs_bps is below buffer, a warning with event=signal_rejected is logged."""
        server = fakeredis.FakeServer()
        agent, ops = _make_executor(server)

        # ev_after_costs_bps = 1.0 bps; buffer from config defaults is > 1 bps → rejection
        _write_ready_state(ops, "mkt_test", ev_bps=1.0)

        with caplog.at_level(logging.WARNING, logger="agents.executor_agent"):
            agent.run_cycle()

        rejection_records = [
            r for r in caplog.records
            if "signal_rejected" in r.getMessage()
        ]
        assert len(rejection_records) >= 1
        msg = rejection_records[0].getMessage()
        assert "market_id=" in msg
        assert "reason=" in msg
        assert "cycle_total=" in msg

    def test_rejection_increments_counter(self, caplog):
        """Each rejection increments _rejection_counts and cycle_total increases."""
        server = fakeredis.FakeServer()
        agent, ops = _make_executor(server)

        _write_ready_state(ops, "mkt_a", ev_bps=1.0)
        _write_ready_state(ops, "mkt_b", ev_bps=1.0)

        # Add second market
        import json
        ops.string_set(pipeline_active_market_ids(), json.dumps(["mkt_a", "mkt_b"]))

        with caplog.at_level(logging.WARNING, logger="agents.executor_agent"):
            agent.run_cycle()

        # After processing both markets: total rejections should be 2
        assert sum(agent._rejection_counts.values()) == 2

    def test_rejection_reason_field(self, caplog):
        """Rejection log must contain 'reason=ev_below_buffer'."""
        server = fakeredis.FakeServer()
        agent, ops = _make_executor(server)

        _write_ready_state(ops, "mkt_test", ev_bps=1.0)

        with caplog.at_level(logging.WARNING, logger="agents.executor_agent"):
            agent.run_cycle()

        rejection_records = [
            r for r in caplog.records
            if "signal_rejected" in r.getMessage()
        ]
        assert rejection_records, "No rejection log records found"
        assert "ev_below_buffer" in rejection_records[0].getMessage()

    def test_acceptance_emits_info_log(self, caplog):
        """When a signal passes all checks, event=signal_accepted is logged."""
        server = fakeredis.FakeServer()
        agent, ops = _make_executor(server)

        # ev large enough to pass buffer; default min_edge_buffer_bps is 5 bps
        _write_ready_state(ops, "mkt_test", ev_bps=1000.0)

        with caplog.at_level(logging.INFO, logger="agents.executor_agent"):
            agent.run_cycle()

        accepted_records = [
            r for r in caplog.records
            if "signal_accepted" in r.getMessage()
        ]
        assert len(accepted_records) >= 1
        assert "market_id=" in accepted_records[0].getMessage()
