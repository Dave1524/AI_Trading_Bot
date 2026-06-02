"""Strategist overrides must take effect each cycle in the Executor.

Regression guard for the gap where `ExecutorAgent._run_signal_processing_phase`
read `min_confidence_threshold` from the constructor-time config and ignored
`strategist:overrides` written to Redis (see `config/overrides.py`).
"""

import json
import time

from agents.executor_agent import ExecutorAgent
from contracts import (
    InvalidationRules,
    LearnerWeights,
    MarketState,
    OrderIntent,
    RiskPortfolioState,
    StrategySignal,
)
from redis_layer.keys import (
    learner_weights_current,
    market_odds,
    signal_ta,
    strategist_overrides,
    system_data_stale,
)


def _seed_ta_signal(redis_ops, market_id: str, confidence: float) -> None:
    redis_ops.string_set(system_data_stale(), "0")
    redis_ops.hash_set(
        learner_weights_current(),
        LearnerWeights(ta=1.0, narrative=0.0, learner=0.0).to_redis_hash(),
    )
    redis_ops.hash_set(
        market_odds(market_id),
        {"best_bid": "0.64", "best_ask": "0.66", "mid": "0.65", "timestamp": str(time.time())},
    )
    signal = StrategySignal(
        market_state=MarketState.RANGE,
        setup_id="wyckoff_spring",
        direction="YES",
        probability=0.65,
        confidence=confidence,
        expected_edge_bps=100.0,
        expected_cost_bps=10.0,
        ev_after_costs_bps=90.0,
        expected_fill_prob=1.0,
        time_horizon_sec=300,
        invalidations=InvalidationRules(),
        order_intent=OrderIntent.MAKER_LIMIT,
        tags=["wyckoff_spring"],
    )
    redis_ops.hash_set(signal_ta(market_id), signal.to_redis_hash())


def test_executor_applies_strategist_min_confidence_override(
    redis_client, redis_ops, default_config
):
    """A 0.63-confidence signal sits above the 0.58 default (would trade) but below
    a 0.65 strategist override (must abstain). Asserting the abstain proves the
    override — not the constructor-time config — drives the cycle."""
    market_id = "m1"
    default_config.data_pipeline.market_ids = [market_id]
    _seed_ta_signal(redis_ops, market_id, confidence=0.63)
    redis_ops.string_set(
        strategist_overrides(),
        json.dumps({"risk.min_confidence_threshold": "0.65"}),
    )

    agent = ExecutorAgent(default_config, redis_client)
    agent._initialize()

    risk_state = RiskPortfolioState(
        status="approved", max_size_pct=0.003, reason="ok", timestamp=time.time()
    )
    agent._run_signal_processing_phase(time.time(), risk_state)

    assert agent._cycle_counters.skipped_abstain == 1
