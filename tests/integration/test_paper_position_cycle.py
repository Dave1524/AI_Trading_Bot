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
        expected_edge_bps=255.0,
        expected_cost_bps=5.0,
        ev_after_costs_bps=250.0,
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


def _backdate_position_for_settlement(redis_ops: RedisOperations, market_id: str, seconds_ago: int = 400) -> None:
    """Backdate position entry_time so settlement fires on next cycle (hold-window fix)."""
    from executor.paper_position_tracker import PaperPosition
    key = paper_position(market_id)
    data = redis_ops.hash_get(key)
    if not data:
        return
    data["entry_time"] = str(time.time() - seconds_ago)
    redis_ops.hash_set(key, data)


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


def _seed_odds(redis_ops: RedisOperations, market_id: str, mid: float, slug: str = "btc-updown-5m") -> None:
    redis_ops.hash_set(market_odds_key(market_id), {
        "best_bid": str(mid - 0.01),
        "best_ask": str(mid + 0.01),
        "mid": str(mid),
        "timestamp": str(time.time()),
        "slug": slug,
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
        redis_ops.delete(executor_last_trade(market_id))
        _backdate_position_for_settlement(redis_ops, market_id)

        executor_agent.run_cycle()   # settlement

        trade_log_keys = redis_ops.keys_scan("trade:log:*", count=100)
        assert len(trade_log_keys) == 1
        # PR D: trade log includes market_slug when available in odds
        log_data = redis_ops.hash_get(trade_log_keys[0])
        assert log_data.get("market_slug") == "btc-updown-5m"

    def test_settlement_win_with_higher_odds(
        self, executor_agent, redis_ops, market_id
    ):
        """Settlement at higher odds → WIN outcome."""
        _seed_market(redis_ops, market_id, mid=0.55)
        executor_agent.run_cycle()

        _seed_market(redis_ops, market_id, mid=0.62)
        redis_ops.delete(executor_last_trade(market_id))
        _backdate_position_for_settlement(redis_ops, market_id)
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
        _backdate_position_for_settlement(redis_ops, market_id)
        executor_agent.run_cycle()

        keys = redis_ops.keys_scan("trade:log:*", count=100)
        log = redis_ops.hash_get(keys[0])
        assert log["outcome"] == TradeOutcome.LOSS.value
        assert float(log["pnl_pct"]) < 0

    def test_settlement_net_pnl_bounded_at_production_position_size(
        self, executor_agent, redis_ops, market_id
    ):
        """Gas cost must not exceed position value at production max_size_pct (0.003).

        Bug: with PAPER_CAPITAL_USD=1.0, size=0.003*1.0=$0.003, gas_usd/size=3.33
        → net_pnl ≈ -3.35 for a breakeven trade (impossible: >-100%).
        Fix: paper_capital_usd=1000.0, size=$3.0, gas_usd/size=0.003 (reasonable).
        """
        # Use real production max_size_pct, not the existing tests' workaround of 1.0
        state = RiskPortfolioState(
            status="approved",
            max_size_pct=0.003,
            reason="ok",
            timestamp=time.time(),
        )
        redis_ops.hash_set(risk_portfolio(), state.to_redis_hash())
        _seed_ta(redis_ops, market_id)
        _seed_weights(redis_ops)
        _seed_odds(redis_ops, market_id, 0.55)
        redis_ops.string_set(system_data_stale(), "0")

        executor_agent.run_cycle()  # entry

        # Settle at same odds → breakeven raw pnl; only costs should reduce it
        _seed_odds(redis_ops, market_id, 0.55)
        redis_ops.delete(executor_last_trade(market_id))
        _backdate_position_for_settlement(redis_ops, market_id)
        executor_agent.run_cycle()  # settlement

        keys = redis_ops.keys_scan("trade:log:*", count=100)
        assert len(keys) == 1
        net_pnl = float(redis_ops.hash_get(keys[0])["pnl_pct"])
        assert net_pnl > -1.0, (
            f"net_pnl={net_pnl:.4f} is impossibly negative — gas_usd/size blowup "
            f"(expected > -1.0 for a breakeven trade)"
        )

    def test_zero_edge_trade_with_costs_is_loss_not_win(
        self, executor_agent, redis_ops, market_id
    ):
        """Bug regression: a trade that settles at entry odds has 0 gross P&L.
        After subtracting costs, net P&L is negative → outcome MUST be LOSS.
        Previously this was incorrectly classified as WIN because outcome was
        determined on gross P&L before costs were deducted.
        """
        _seed_market(redis_ops, market_id, mid=0.55)
        executor_agent.run_cycle()   # entry

        # Settle at SAME odds → 0% gross P&L, costs make it negative
        _seed_odds(redis_ops, market_id, 0.55)
        redis_ops.delete(executor_last_trade(market_id))
        _backdate_position_for_settlement(redis_ops, market_id)
        executor_agent.run_cycle()   # settlement

        keys = redis_ops.keys_scan("trade:log:*", count=100)
        assert len(keys) == 1
        log = redis_ops.hash_get(keys[0])
        net_pnl = float(log["pnl_pct"])
        assert net_pnl < 0, f"Expected negative net P&L, got {net_pnl}"
        assert log["outcome"] == TradeOutcome.LOSS.value, (
            f"Zero-edge trade with costs should be LOSS, got {log['outcome']}"
        )

    def test_restart_after_crash_clears_stale_allows_new_trade(
        self, redis_client, default_config, redis_ops, market_id
    ):
        """PR E: Restart executor clears stale positions; new trade can be placed."""
        default_config.data_pipeline.market_ids = [market_id]
        default_config.executor.paper_mode = True
        default_config.executor.stale_position_max_age_sec = 100  # 100s = stale
        _seed_market(redis_ops, market_id, mid=0.55)

        # Manually seed a stale position (simulates crash long ago)
        from executor.paper_position_tracker import PaperPosition
        stale_pos = PaperPosition(
            trade_id="stale-1",
            market_id=market_id,
            direction="YES",
            size=1.0,
            entry_odds=0.55,
            entry_time=time.time() - 200,  # 200s ago
            time_horizon_sec=300,
            time_in_trade_exit_sec=120,
            price_below=None,
            price_above=None,
            expected_cost_bps=5.0,
            setup_id="ta_baseline",
            order_intent="MARKET",
            gas_usd=0.01,
        )
        redis_ops.hash_set(paper_position(market_id), stale_pos.to_redis_hash())
        redis_ops.string_set(executor_last_trade(market_id), "1", ttl=300)
        assert redis_ops.exists(paper_position(market_id))

        # Restart: cleanup removes stale keys
        agent = ExecutorAgent(config=default_config, redis_client=redis_client)
        agent._initialize()
        assert not redis_ops.exists(paper_position(market_id))
        assert not redis_ops.exists(executor_last_trade(market_id))

        # Can place new trade
        agent.run_cycle()
        assert redis_ops.exists(paper_position(market_id))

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
