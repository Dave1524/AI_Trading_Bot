"""Unit tests for strategist.context_builder."""

import json
import time
import pytest
import fakeredis

from config.schema import RedisConfig
from redis_layer.client import RedisClient
from redis_layer.keys import learner_weights_current, learner_health, system_regime_current
from redis_layer.operations import RedisOperations
from contracts import LearnerWeights
from strategist.context_builder import build_strategist_context
from storage.database import DatabaseManager
from storage import trade_repo, insert_trade
from contracts import TradeLog, TradeOutcome, OrderIntent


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


class TestBuildStrategistContext:
    def test_redis_state_included(self, redis_ops):
        weights = LearnerWeights(ta=0.9, narrative=0.1, learner=0.3)
        redis_ops.hash_set(learner_weights_current(), weights.to_redis_hash())
        redis_ops.string_set(learner_health(), json.dumps({"frozen": False}))
        redis_ops.string_set(system_regime_current(), json.dumps({"regime": "ranging"}))

        ctx = build_strategist_context(redis_ops)
        assert ctx["current_weights"]["ta"] == 0.9
        assert ctx["learner_health"]["frozen"] is False
        assert ctx["current_regime"]["regime"] == "ranging"

    def test_sqlite_enrichment(self, redis_ops, db):
        now = time.time()
        for i in range(5):
            log = TradeLog(
                market_id=f"m{i}", direction="YES", size=10.0,
                outcome=TradeOutcome.WIN, pnl_pct=0.01,
                timestamp_placed=now - i, expected_cost_bps=50.0,
                realized_cost_bps=50.0, order_intent=OrderIntent.MAKER_LIMIT, filled=True,
                setup_id="wyckoff_spring",
            )
            insert_trade(db, f"t{i}", log, volatility_regime="low")

        ctx = build_strategist_context(redis_ops, storage_db=db)
        assert ctx["total_trades"] == 5
        assert ctx["win_rate_7d"] == 1.0
        assert len(ctx["recent_trades"]) == 5
        assert len(ctx["by_setup"]) >= 1

    def test_handles_empty_redis(self, redis_ops):
        ctx = build_strategist_context(redis_ops)
        assert ctx["current_weights"] == {}
        assert ctx["learner_health"] == {}

    def test_handles_no_sqlite(self, redis_ops):
        ctx = build_strategist_context(redis_ops, storage_db=None)
        assert "total_trades" not in ctx
