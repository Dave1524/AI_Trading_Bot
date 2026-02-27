"""Unit tests for strategist.param_applier."""

import json
import pytest
import fakeredis

from config.schema import RedisConfig
from redis_layer.client import RedisClient
from redis_layer.keys import strategist_overrides
from redis_layer.operations import RedisOperations
from strategist.param_applier import apply_decisions
from strategist.decision_parser import StrategistDecision
from storage.database import DatabaseManager


@pytest.fixture
def redis_ops():
    server = fakeredis.FakeServer()
    config = RedisConfig()
    client = RedisClient(config)
    client._client = fakeredis.FakeRedis(server=server, decode_responses=True)
    client._connected = True
    return RedisOperations(client)


@pytest.fixture
def db(tmp_path):
    manager = DatabaseManager(str(tmp_path / "test.db"))
    manager.initialize()
    return manager


class TestApplyDecisions:
    def test_applies_to_redis(self, redis_ops):
        decisions = [
            StrategistDecision("risk.min_confidence_threshold", "0.58", "0.62", "test"),
        ]
        count = apply_decisions(decisions, redis_ops)
        assert count == 1

        raw = redis_ops.string_get(strategist_overrides())
        data = json.loads(raw)
        assert data["risk.min_confidence_threshold"] == "0.62"

    def test_merges_with_existing(self, redis_ops):
        redis_ops.string_set(strategist_overrides(), json.dumps({"x.y": "1"}))
        decisions = [StrategistDecision("a.b", "0", "2", "test")]
        apply_decisions(decisions, redis_ops)

        raw = redis_ops.string_get(strategist_overrides())
        data = json.loads(raw)
        assert data["x.y"] == "1"
        assert data["a.b"] == "2"

    def test_empty_decisions(self, redis_ops):
        count = apply_decisions([], redis_ops)
        assert count == 0

    def test_sqlite_audit_trail(self, redis_ops, db):
        decisions = [StrategistDecision("risk.max_position_pct", "0.003", "0.004", "test reason")]
        apply_decisions(decisions, redis_ops, storage_db=db)

        from storage.strategist_repo import get_parameter_history
        history = get_parameter_history(db)
        assert len(history) == 1
        assert history[0]["parameter_path"] == "risk.max_position_pct"
        assert history[0]["source"] == "strategist"
        assert history[0]["reason"] == "test reason"
