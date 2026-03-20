"""Integration test: verify dual-write (trade appears in both Redis and SQLite)."""

import time
import pytest
import fakeredis

from config.schema import GlobalConfig
from contracts import (
    TradeOutcome, OrderIntent, StrategySignal, MarketState,
    InvalidationRules, RiskPortfolioState, LearnerWeights,
)
from redis_layer.client import RedisClient
from redis_layer.keys import (
    signal_ta, risk_portfolio, learner_weights_current,
    system_data_stale, pipeline_active_market_ids, market_odds,
)
from redis_layer.operations import RedisOperations
from agents.executor_agent import ExecutorAgent
from executor import PaperClobAdapter
from storage.database import DatabaseManager
from storage import trade_repo


@pytest.fixture
def db(tmp_path):
    db_path = str(tmp_path / "test.db")
    manager = DatabaseManager(db_path)
    manager.initialize()
    return manager


@pytest.fixture
def fake_redis_server():
    return fakeredis.FakeServer()


@pytest.fixture
def redis_client(fake_redis_server):
    from config.schema import RedisConfig
    config = RedisConfig()
    client = RedisClient(config)
    client._client = fakeredis.FakeRedis(server=fake_redis_server, decode_responses=True)
    client._connected = True
    return client


@pytest.fixture
def redis_ops(redis_client):
    return RedisOperations(redis_client)


def _setup_redis_state(redis_ops, market_id="test_market"):
    """Populate Redis with valid state so executor processes the market."""
    # Not stale
    redis_ops.string_set(system_data_stale(), "0")

    # Risk approved
    risk = RiskPortfolioState(status="approved", max_size_pct=0.003, reason="ok", timestamp=time.time())
    redis_ops.hash_set(risk_portfolio(), risk.to_redis_hash())

    # Learner weights
    weights = LearnerWeights(ta=1.0, narrative=0.0, learner=0.0)
    redis_ops.hash_set(learner_weights_current(), weights.to_redis_hash())

    # TA signal
    signal = StrategySignal(
        market_state=MarketState.RANGE,
        setup_id="wyckoff_spring",
        direction="YES",
        probability=0.65,
        confidence=0.70,
        expected_edge_bps=300.0,
        expected_cost_bps=50.0,
        ev_after_costs_bps=250.0,
        expected_fill_prob=0.85,
        time_horizon_sec=300,
        invalidations=InvalidationRules(price_below=0.45, price_above=0.75, time_expiry_sec=600),
        order_intent=OrderIntent.MAKER_LIMIT,
        tags=["wyckoff_spring"],
    )
    redis_ops.hash_set(signal_ta(market_id), signal.to_redis_hash())

    # Active markets
    import json
    redis_ops.string_set(pipeline_active_market_ids(), json.dumps([market_id]))

    # Market odds for paper settlement
    redis_ops.hash_set(market_odds(market_id), {
        "best_bid": "0.66", "best_ask": "0.68",
        "mid": "0.67", "timestamp": str(time.time()),
    })


class TestDualWrite:
    def test_trade_appears_in_both_redis_and_sqlite(self, redis_client, redis_ops, db):
        config = GlobalConfig()
        market_id = "test_market"
        _setup_redis_state(redis_ops, market_id)

        agent = ExecutorAgent(config, redis_client, storage_db=db)
        agent._clob_adapter = PaperClobAdapter()
        agent._market_ids = [market_id]
        agent._initialize()

        agent.run_cycle()   # entry cycle
        agent.run_cycle()   # settlement cycle (writes to Redis + SQLite)

        # Verify Redis has the trade
        redis_keys = redis_ops.keys_scan("trade:log:*", count=100)
        assert len(redis_keys) >= 1

        # Verify SQLite has the trade
        count = trade_repo.get_trade_count(db)
        assert count >= 1

        # Verify data matches
        trades = trade_repo.get_trades_since(db, 0)
        assert trades[0]["market_id"] == market_id
        assert trades[0]["direction"] == "YES"
        assert trades[0]["setup_id"] == "wyckoff_spring"

    def test_sqlite_failure_does_not_block_redis_write(self, redis_client, redis_ops, tmp_path):
        """SQLite failure must not prevent Redis write."""
        config = GlobalConfig()
        market_id = "test_market"
        _setup_redis_state(redis_ops, market_id)

        # Create a broken db (closed connection)
        db_path = str(tmp_path / "broken.db")
        broken_db = DatabaseManager(db_path)
        broken_db.initialize()
        broken_db.close()

        agent = ExecutorAgent(config, redis_client, storage_db=broken_db)
        agent._clob_adapter = PaperClobAdapter()
        agent._market_ids = [market_id]
        agent._initialize()

        # Should not raise
        agent.run_cycle()   # entry cycle
        agent.run_cycle()   # settlement cycle (SQLite fails, Redis still written)

        # Redis should still have the trade
        redis_keys = redis_ops.keys_scan("trade:log:*", count=100)
        assert len(redis_keys) >= 1

    def test_learner_weight_history_written_to_sqlite_when_storage_db_provided(
        self, redis_client, db
    ):
        """Regression: MetaLearnerAgent must write weight history to SQLite when storage_db is passed.

        Before fix: run_agent.py never passed storage_db → _append_history skipped SQLite write.
        After fix: storage_db is passed → INSERT into learner_weight_history succeeds.
        """
        from agents.learner_agent import MetaLearnerAgent
        from contracts import LearnerWeights

        config = GlobalConfig()
        agent = MetaLearnerAgent(config, redis_client, storage_db=db)

        weights = LearnerWeights(ta=1.05, narrative=0.01, learner=0.02)
        agent._append_history(weights, trigger="test_regression")

        rows = db.execute(
            "SELECT ts, weights_json, trigger FROM learner_weight_history"
        ).fetchall()
        assert len(rows) == 1, f"Expected 1 row in learner_weight_history, got {len(rows)}"
        assert rows[0][2] == "test_regression"
