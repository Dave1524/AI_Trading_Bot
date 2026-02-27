"""Unit tests for RiskManagerAgent."""

import pytest

from agents import RiskManagerAgent
from config.loader import load_config
from redis_layer.keys import risk_portfolio, signal_ta, system_data_stale


class TestRiskManagerAgentInit:
    def test_initializes_with_config_and_redis(self, redis_client, default_config):
        agent = RiskManagerAgent(config=default_config, redis_client=redis_client)
        assert agent.name == "risk"

    def test_initialize_validates_risk_config(self, redis_client, default_config):
        agent = RiskManagerAgent(config=default_config, redis_client=redis_client)
        agent._initialize()
        assert agent._market_ids is not None


class TestRiskManagerAgentRunCycle:
    def test_stale_data_writes_veto(self, redis_ops, redis_client, default_config):
        redis_ops.string_set(system_data_stale(), "1")
        agent = RiskManagerAgent(config=default_config, redis_client=redis_client)
        agent._initialize()
        agent.redis_ops = redis_ops
        agent.run_cycle()
        data = redis_ops.hash_get(risk_portfolio())
        assert data["status"] == "veto"
        assert data["reason"] == "stale"

    def test_no_ta_signals_writes_approved_zero_size(self, redis_ops, redis_client, default_config):
        redis_ops.string_set(system_data_stale(), "0")
        agent = RiskManagerAgent(config=default_config, redis_client=redis_client)
        agent._market_ids = ["m1"]  # one market; no TA signal below -> approved zero size
        agent.redis_ops = redis_ops
        agent.run_cycle()
        data = redis_ops.hash_get(risk_portfolio())
        assert data["status"] == "approved"
        assert float(data["max_size_pct"]) == 0.0
