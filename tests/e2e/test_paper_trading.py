"""E2E: Paper trading volume and win rate (Phase 5 gates 3, 4)."""

import time

import pytest
from contracts import (
    LearnerWeights,
    MarketState,
    OrderIntent,
    RiskPortfolioState,
    StrategySignal,
    InvalidationRules,
)
from redis_layer.keys import (
    learner_weights_current,
    market_odds,
    paper_position,
    risk_portfolio,
    signal_ta,
    system_data_stale,
)
from redis_layer.operations import RedisOperations

from agents.executor_agent import ExecutorAgent


def _seed_odds(redis_ops: RedisOperations, market_id: str, mid: float) -> None:
    redis_ops.hash_set(market_odds(market_id), {
        "best_bid": str(mid - 0.01), "best_ask": str(mid + 0.01),
        "mid": str(mid), "timestamp": str(time.time()),
    })


def _seed_pipeline(redis_ops: RedisOperations, market_id: str, probability: float = 0.60) -> None:
    redis_ops.string_set(system_data_stale(), "0")
    signal = StrategySignal(
        market_state=MarketState.RANGE,
        setup_id="wyckoff_spring",
        direction="YES",
        probability=probability,
        confidence=0.70,
        expected_edge_bps=300.0,
        expected_cost_bps=50.0,
        ev_after_costs_bps=250.0,  # > playbook.min_edge_buffer_bps (200) -> consumption passes
        expected_fill_prob=0.85,
        time_horizon_sec=300,
        invalidations=InvalidationRules(),
        order_intent=OrderIntent.MAKER_LIMIT,
        tags=[],
    )
    redis_ops.hash_set(signal_ta(market_id), signal.to_redis_hash())
    state = RiskPortfolioState(status="approved", max_size_pct=0.003, reason="ok", timestamp=time.time())
    redis_ops.hash_set(risk_portfolio(), state.to_redis_hash())
    w = LearnerWeights(ta=1.0, narrative=0.0, learner=0.0)
    redis_ops.hash_set(learner_weights_current(), w.to_redis_hash())


@pytest.mark.slow
class TestPaperTrading:
    """Phase 5 gate 3: 500+ paper trades; gate 4: win rate vs break-even."""

    def test_trade_count_500_paper_trades_completed(self, redis_client, default_config, redis_ops):
        """Gate 3: Two cycles with 500 markets produces 500 trade logs (entry then settlement)."""
        market_ids = [f"m{i}" for i in range(500)]
        default_config.data_pipeline.market_ids = market_ids
        for mid in market_ids:
            _seed_pipeline(redis_ops, mid, probability=0.60)
            _seed_odds(redis_ops, mid, mid=0.62)  # settlement odds above entry
        agent = ExecutorAgent(config=default_config, redis_client=redis_client)
        agent._initialize()
        agent.run_cycle()   # entry cycle: 500 positions opened
        agent.run_cycle()   # settlement cycle: 500 positions settled
        keys = redis_ops.keys_scan("trade:log:*", count=600)
        assert len(keys) >= 500, f"Expected >= 500 trades, got {len(keys)}"

    def test_win_rate_above_break_even_over_500_trades(self, redis_client, default_config, redis_ops):
        """Gate 4: 500 YES trades with settlement odds above entry yield win rate >= 53%.

        Entry cycle seeds mid=0.60; settlement cycle re-seeds mid=0.65.
        YES pnl = (0.65 - 0.60) / 0.60 ≈ +8.3% → WIN for all 500 trades.
        """
        market_ids = [f"m{i}" for i in range(500)]
        default_config.data_pipeline.market_ids = market_ids
        for mid in market_ids:
            _seed_pipeline(redis_ops, mid, probability=0.60)
            _seed_odds(redis_ops, mid, mid=0.60)  # entry odds
        agent = ExecutorAgent(config=default_config, redis_client=redis_client)
        agent._initialize()
        agent.run_cycle()   # entry cycle: entry_odds = 0.60 per market
        # settle_paper_trade holds a winning position (pnl > 0) until its time
        # horizon is reached (rule 2). Re-seed odds higher AND age each position
        # past the seeded time_horizon_sec (300) so the +8.3% move settles as a
        # realized WIN this cycle instead of staying open.
        aged_entry_time = time.time() - 301  # > _seed_pipeline time_horizon_sec (300)
        for mid in market_ids:
            _seed_odds(redis_ops, mid, mid=0.65)
            redis_ops.hash_set(paper_position(mid), {"entry_time": str(aged_entry_time)})
        agent.run_cycle()   # settlement cycle: horizon reached, current_mid = 0.65 → WIN
        keys = redis_ops.keys_scan("trade:log:*", count=600)
        assert len(keys) >= 500
        wins = 0
        for k in keys[:500]:
            data = redis_ops.hash_get(k)
            if data.get("outcome") == "win":
                wins += 1
        win_rate = wins / 500.0
        assert win_rate >= 0.53, f"Win rate {win_rate:.2%} below break-even 53%"
