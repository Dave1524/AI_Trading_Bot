"""Integration test for StrategistAgent with mocked OpenRouter."""

import json
import time
import pytest
import fakeredis

from config.schema import GlobalConfig, RedisConfig
from redis_layer.client import RedisClient
from redis_layer.keys import strategist_overrides, learner_weights_current, learner_health
from redis_layer.operations import RedisOperations
from contracts import LearnerWeights
from agents.strategist_agent import StrategistAgent
from storage.database import DatabaseManager
from storage import trade_repo, insert_trade
from contracts import TradeLog, TradeOutcome, OrderIntent


class MockOpenRouter:
    """Mock OpenRouter matching the real complete() contract.

    Real signature (src/openrouter/wrapper.py): complete(task_type, messages, ...)
    -> (content, cost_usd, from_fallback).
    """

    def __init__(self, response_text: str = "[]", *, from_fallback: bool = False):
        self._response_text = response_text
        self._from_fallback = from_fallback
        self.calls = []

    def complete(self, task_type, messages, **kwargs):
        self.calls.append({"task_type": task_type, "messages": messages, "kwargs": kwargs})
        if self._from_fallback:
            return None, 0.0, True
        return self._response_text, 0.001, False


@pytest.fixture
def db(tmp_path):
    manager = DatabaseManager(str(tmp_path / "test.db"))
    manager.initialize()
    return manager


@pytest.fixture
def redis_client():
    server = fakeredis.FakeServer()
    config = RedisConfig()
    client = RedisClient(config)
    client._client = fakeredis.FakeRedis(server=server, decode_responses=True)
    client._connected = True
    return client


@pytest.fixture
def redis_ops(redis_client):
    return RedisOperations(redis_client)


class TestStrategistAgent:
    def test_no_openrouter_skips(self, redis_client, redis_ops):
        config = GlobalConfig()
        agent = StrategistAgent(config, redis_client)
        agent._initialize()
        agent.run_cycle()  # Should not raise

    def test_applies_valid_decisions(self, redis_client, redis_ops, db):
        config = GlobalConfig()
        response = json.dumps([{
            "parameter_path": "risk.min_confidence_threshold",
            "old_value": "0.58",
            "new_value": "0.62",
            "reason": "Increasing selectivity"
        }])
        mock_or = MockOpenRouter(response)

        agent = StrategistAgent(config, redis_client, storage_db=db, openrouter_wrapper=mock_or)
        agent._initialize()
        agent._last_major_review = time.time()  # Prevent major review
        agent.run_cycle()

        # Check Redis overrides
        raw = redis_ops.string_get(strategist_overrides())
        assert raw is not None
        data = json.loads(raw)
        assert data["risk.min_confidence_threshold"] == "0.62"

        # Check SQLite audit
        from storage.strategist_repo import get_recent_decisions
        decisions = get_recent_decisions(db)
        assert len(decisions) == 1
        assert decisions[0]["review_type"] == "regular"

    def test_blocks_immutable_params(self, redis_client, redis_ops):
        config = GlobalConfig()
        response = json.dumps([{
            "parameter_path": "executor.paper_mode",
            "old_value": "true",
            "new_value": "false",
            "reason": "Go live!"
        }])
        mock_or = MockOpenRouter(response)

        agent = StrategistAgent(config, redis_client, openrouter_wrapper=mock_or)
        agent._initialize()
        agent.run_cycle()

        # Should NOT have overrides
        raw = redis_ops.string_get(strategist_overrides())
        if raw:
            data = json.loads(raw)
            assert "executor.paper_mode" not in data

    def test_empty_response(self, redis_client, redis_ops):
        config = GlobalConfig()
        mock_or = MockOpenRouter("[]")

        agent = StrategistAgent(config, redis_client, openrouter_wrapper=mock_or)
        agent._initialize()
        agent.run_cycle()

        # No overrides written
        raw = redis_ops.string_get(strategist_overrides())
        assert raw is None or json.loads(raw) == {}

    def test_major_review_triggered(self, redis_client, redis_ops):
        config = GlobalConfig()
        mock_or = MockOpenRouter("[]")

        agent = StrategistAgent(config, redis_client, openrouter_wrapper=mock_or)
        agent._initialize()
        agent._last_major_review = 0.0  # Force major review

        agent.run_cycle()

        # Should have called with major review task type
        assert len(mock_or.calls) == 1
        assert mock_or.calls[0]["task_type"] == "strategy_major_review"
