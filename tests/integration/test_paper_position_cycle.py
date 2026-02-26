"""Integration: two-cycle paper trading (entry N → settlement N+1).

Adapts the plan's test code to match actual codebase conventions:
- Seeds TA signal via hash_set + StrategySignal.to_redis_hash()
- Seeds risk via hash_set + RiskPortfolioState.to_redis_hash()
- Reads trade logs via hash_get (trade:log is stored as a hash)
- Uses keys_scan() not scan_match()
- Uses correct enum values (lowercase: "win", "loss")
"""

import time
import pytest
from contracts import (
    StrategySignal, InvalidationRules, RiskPortfolioState, LearnerWeights,
    MarketState, OrderIntent, TradeOutcome,
)
from redis_layer.keys import (
    signal_ta, risk_portfolio, market_odds as market_odds_key,
    learner_weights_current, system_data_stale, executor_last_trade,
    paper_position,
)
from redis_layer.operations import RedisOperations
from agents.executor_agent import ExecutorAgent
from config.loader import load_config


# ── Fixtures ───────────────────────────────────────────────────────────────

@pytest.fixture
def market_id():
    return "test-paper-001"


@pytest.fixture
def executor_agent(redis_client, default_config, market_id):
    default_config.data_pipeline.market_ids = [market_id]
    default_config.executor.paper_mode = True
    agent = ExecutorAgent(config=default_config, redis_client=redis_client)
    agent._initialize()
    return agent


# ── Seed helpers ───────────────────────────────────────────────────────────

def _seed_ta(redis_ops: RedisOperations, market_id: str,
             direction: str = "YES", mid: float = 0.55) -> None:
    signal = StrategySignal(
        market_state=MarketState.RANGE,
        setup_id="wyckoff_spring",
        direction=direction,
        probability=0.60,
        confidence=0.65,
        expected_edge_bps=100.0,
        expected_cost_bps=5.0,
        ev_after_costs_bps=95.0,
        expected_fill_prob=0.85,
        time_horizon_sec=300,
        invalidations=InvalidationRules(
            price_below=None,
            price_above=None,
            time_in_trade_exit_sec=120,
        ),
        order_intent=OrderIntent.TAKER_MARKET,
        tags=[],
    )
    redis_ops.hash_set(signal_ta(market_id), signal.to_redis_hash())


def _seed_risk(redis_ops: RedisOperations) -> None:
    # Use max_size_pct=1.0 so size = 1.0 * PAPER_CAPITAL_USD ($1.0).
    # This keeps gas_usd ($0.01) as ~1% of position rather than 3x.
    state = RiskPortfolioState(
        status="approved",
        max_size_pct=1.0,
        reason="ok",
        timestamp=time.time(),
    )
    redis_ops.hash_set(risk_portfolio(), state.to_redis_hash())


def _seed_weights(redis_ops: RedisOperations) -> None:
    w = LearnerWeights(ta=1.0, narrative=0.0, learner=0.0)
    redis_ops.hash_set(learner_weights_current(), w.to_redis_hash())


def _seed_odds(redis_ops: RedisOperations, market_id: str, mid: float) -> None:
    redis_ops.hash_set(market_odds_key(market_id), {
        "best_bid": str(mid - 0.01),
        "best_ask": str(mid + 0.01),
        "mid": str(mid),
        "timestamp": str(time.time()),
    })


def _seed_market(redis_ops: RedisOperations, market_id: str,
                 mid: float, direction: str = "YES") -> None:
    redis_ops.string_set(system_data_stale(), "0")
    _seed_ta(redis_ops, market_id, direction=direction, mid=mid)
    _seed_risk(redis_ops)
    _seed_weights(redis_ops)
    _seed_odds(redis_ops, market_id, mid)


# ── Tests ──────────────────────────────────────────────────────────────────

@pytest.mark.integration
class TestPaperPositionCycle:
    def test_entry_cycle_stores_position_no_trade_log(
        self, executor_agent, redis_ops, market_id
    ):
        """Cycle N: position stored, no trade log written yet."""
        _seed_market(redis_ops, market_id, mid=0.55)

        executor_agent.run_cycle()

        assert redis_ops.exists(paper_position(market_id))
        trade_log_keys = redis_ops.keys_scan("trade:log:*", count=100)
        assert len(trade_log_keys) == 0

    def test_settlement_cycle_writes_trade_log(
        self, executor_agent, redis_ops, market_id
    ):
        """Cycle N+1: settlement writes a real trade log."""
        _seed_market(redis_ops, market_id, mid=0.55)
        executor_agent.run_cycle()   # entry

        _seed_market(redis_ops, market_id, mid=0.62)
        # Clear cycle guard so second run_cycle is not blocked
        redis_ops.delete(executor_last_trade(market_id))

        executor_agent.run_cycle()   # settlement

        trade_log_keys = redis_ops.keys_scan("trade:log:*", count=100)
        assert len(trade_log_keys) == 1

    def test_settlement_win_with_higher_odds(
        self, executor_agent, redis_ops, market_id
    ):
        """Settlement at higher odds → WIN outcome."""
        _seed_market(redis_ops, market_id, mid=0.55)
        executor_agent.run_cycle()

        _seed_market(redis_ops, market_id, mid=0.62)
        redis_ops.delete(executor_last_trade(market_id))
        executor_agent.run_cycle()

        keys = redis_ops.keys_scan("trade:log:*", count=100)
        log = redis_ops.hash_get(keys[0])
        assert log["outcome"] == TradeOutcome.WIN.value
        assert float(log["pnl_pct"]) > 0

    def test_settlement_loss_with_lower_odds(
        self, executor_agent, redis_ops, market_id
    ):
        """Settlement at lower odds → LOSS outcome."""
        _seed_market(redis_ops, market_id, mid=0.55)
        executor_agent.run_cycle()

        _seed_market(redis_ops, market_id, mid=0.48)
        redis_ops.delete(executor_last_trade(market_id))
        executor_agent.run_cycle()

        keys = redis_ops.keys_scan("trade:log:*", count=100)
        log = redis_ops.hash_get(keys[0])
        assert log["outcome"] == TradeOutcome.LOSS.value
        assert float(log["pnl_pct"]) < 0

    def test_open_position_blocks_new_entry(
        self, executor_agent, redis_ops, market_id
    ):
        """While a position is open, a second cycle must not create a duplicate."""
        _seed_market(redis_ops, market_id, mid=0.55)
        executor_agent.run_cycle()   # entry — position stored

        # Record entry_time from the stored position to verify it wasn't overwritten
        pos_before = redis_ops.hash_get(paper_position(market_id))
        entry_time_before = pos_before["entry_time"]

        # Remove cycle guard so processing runs again
        redis_ops.delete(executor_last_trade(market_id))
        # Remove odds so settlement can't complete (no mid price)
        from redis_layer.keys import market_odds as market_odds_key2
        redis_ops.delete(market_odds_key2(market_id))
        # Re-seed everything except odds so the signal still exists
        _seed_ta(redis_ops, market_id, mid=0.55)
        _seed_risk(redis_ops)
        _seed_weights(redis_ops)
        redis_ops.string_set(system_data_stale(), "0")

        executor_agent.run_cycle()   # should skip entry — position already open

        pos_after = redis_ops.hash_get(paper_position(market_id))
        # Entry time must be unchanged (position was not re-stored)
        assert pos_after["entry_time"] == entry_time_before
