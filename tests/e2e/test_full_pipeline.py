"""E2E: Data → TA → Risk → Executor; trade log; paper mode; slippage reject (AC-04, AC-06)."""

import time

import pytest
from contracts import (
    StrategySignal,
    RiskPortfolioState,
    LearnerWeights,
    MarketState,
    OrderIntent,
    InvalidationRules,
)
from redis_layer.keys import (
    executor_decisions,
    market_odds,
    risk_portfolio,
    signal_ta,
    learner_weights_current,
    system_data_stale,
)
from redis_layer.operations import RedisOperations

from agents.executor_agent import ExecutorAgent
from executor import MockClobAdapter
from tests.conftest import redis_client, default_config


def _seed_odds(redis_ops: RedisOperations, market_id: str, mid: float = 0.67) -> None:
    import time as _time
    redis_ops.hash_set(market_odds(market_id), {
        "best_bid": str(mid - 0.01), "best_ask": str(mid + 0.01),
        "mid": str(mid), "timestamp": str(_time.time()),
    })


_SEED_COST_BPS = 50.0


def _ev_clearing_buffer(config) -> float:
    """An EV that clears the configured consumption gate, whatever it is set to.

    ``playbook.min_edge_buffer_bps`` was raised to 200.0 ("require ~2% edge after
    costs", config/defaults.yaml) long after these fixtures were written with a
    hardcoded 10.0. Every signal seeded here has been rejected at the EV gate ever
    since — which turned one test red and left two GREEN FOR THE WRONG REASON: the
    slippage test asserted a reject the EV gate was already producing, and the
    latency test timed a cycle that bailed out early. Deriving the value means the
    next buffer change moves the fixtures with it instead of silently hollowing
    them out. See DOC-010 Snag #70 / audit 2026-08-01.
    """
    return config.playbook.min_edge_buffer_bps + _SEED_COST_BPS


def _seed_pipeline(redis_ops: RedisOperations, market_id: str, ev_bps: float) -> None:
    redis_ops.string_set(system_data_stale(), "0")
    signal = StrategySignal(
        market_state=MarketState.RANGE,
        setup_id="wyckoff_spring",
        direction="YES",
        probability=0.65,
        confidence=0.70,
        expected_edge_bps=ev_bps + _SEED_COST_BPS,
        expected_cost_bps=_SEED_COST_BPS,
        ev_after_costs_bps=ev_bps,
        expected_fill_prob=0.85,
        time_horizon_sec=300,
        invalidations=InvalidationRules(),
        order_intent=OrderIntent.MAKER_LIMIT,
        tags=[],
    )
    redis_ops.hash_set(signal_ta(market_id), signal.to_redis_hash())
    import time
    state = RiskPortfolioState(status="approved", max_size_pct=0.003, reason="ok", timestamp=time.time())
    redis_ops.hash_set(risk_portfolio(), state.to_redis_hash())
    w = LearnerWeights(ta=1.0, narrative=0.0, learner=0.0)
    redis_ops.hash_set(learner_weights_current(), w.to_redis_hash())


class TestFullPipelineExecutor:
    """Full pipeline: TA + Risk state + Executor → trade log (paper mode)."""

    def test_executor_writes_trade_log_paper_mode(self, redis_client, default_config, redis_ops):
        default_config.data_pipeline.market_ids = ["m1"]
        _seed_pipeline(redis_ops, "m1", ev_bps=_ev_clearing_buffer(default_config))
        _seed_odds(redis_ops, "m1", mid=0.67)
        agent = ExecutorAgent(config=default_config, redis_client=redis_client)
        agent._initialize()
        agent.run_cycle()   # entry cycle
        agent.run_cycle()   # settlement cycle
        keys = redis_ops.keys_scan("trade:log:*", count=20)
        assert len(keys) >= 1
        data = redis_ops.hash_get(keys[0])
        assert data["market_id"] == "m1"
        assert data["filled"] == "1"

    def test_slippage_exceeds_one_percent_reject_100_percent(self, redis_client, default_config, redis_ops):
        """AC-04: Slippage > 1% → reject; do not submit; no trade log from that path."""
        default_config.data_pipeline.market_ids = ["m1"]
        _seed_pipeline(redis_ops, "m1", ev_bps=_ev_clearing_buffer(default_config))
        _seed_odds(redis_ops, "m1", mid=0.67)
        mock = MockClobAdapter(
            success=True,
            reject_slippage=True,
            slippage_pct=0.02,
            max_slippage_pct=0.01,
        )
        agent = ExecutorAgent(config=default_config, redis_client=redis_client, clob_adapter=mock)
        agent._initialize()
        agent.run_cycle()
        keys = redis_ops.keys_scan("trade:log:*", count=20)
        assert len(keys) == 0

        # The absence of a trade log proves nothing on its own — the EV gate,
        # a risk veto or a missing-odds bail all produce it. Name the reason,
        # so this stays a test of the slippage path.
        decisions = [f for _, f in redis_ops.stream_rev_range(executor_decisions(), count=50)]
        reasons = {f.get("reason") for f in decisions}
        assert "ev_below_buffer" not in reasons, (
            f"signal never reached the slippage check — rejected earlier: {reasons}"
        )
        rejects = [f for f in decisions if f.get("reason") == "place_failed"]
        assert rejects, f"order was never attempted — decisions: {reasons}"
        assert "slippage" in rejects[0]["error"]

    def test_critical_path_latency_under_500ms(self, redis_client, default_config, redis_ops):
        """Phase 5 gate 2 (NFR-01): Executor cycle completes in under 500ms when Redis is pre-seeded."""
        default_config.data_pipeline.market_ids = ["m1"]
        _seed_pipeline(redis_ops, "m1", ev_bps=_ev_clearing_buffer(default_config))
        _seed_odds(redis_ops, "m1", mid=0.67)
        agent = ExecutorAgent(config=default_config, redis_client=redis_client)
        agent._initialize()
        start = time.perf_counter()
        agent.run_cycle()
        elapsed_ms = (time.perf_counter() - start) * 1000
        assert elapsed_ms < 500, f"Executor cycle took {elapsed_ms:.1f}ms (budget 500ms)"
        # A cycle that bails at the EV gate is fast for the wrong reason — the
        # 500ms budget only means something if the full path actually ran.
        reasons = {
            fields.get("reason")
            for _, fields in redis_ops.stream_rev_range(executor_decisions(), count=50)
        }
        assert "order_placed" in reasons, f"cycle placed no order — nothing was timed: {reasons}"
