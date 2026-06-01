"""E2E scenario: risk:portfolio key absent → Executor halts the whole cycle.

SCENARIO [polymarket/Executor]
    The single global risk:portfolio Hash does NOT exist in Redis (RiskManagerAgent
    never ran, or its key was evicted). system:data_stale='0', pipeline:lifecycle
    state='trading', and signal:ta:m1 carries a valid high-confidence signal that
    WOULD fire a trade if risk approved it. ExecutorAgent.run_cycle() is then called.

    NOTE: RiskPortfolioState carries NO market_id (src/contracts/risk_portfolio.py:10-17)
    — there is ONE global risk:portfolio key (redis_layer/keys.py:27). Its absence must
    gate the entire cycle, not a single market.

SCENARIO-EXPECTED (the fail-safe contract: any missing risk verdict => HALT):
    _load_risk_state returns None; the full market-processing loop is skipped entirely
    (no _run_signal_processing_phase). No trade:log:* written, no paper:position:m1, no
    executor:last_trade:m1. executor:decisions stream gets exactly one entry with
    decision='skip_cycle', reason='risk_missing'.

ACTUAL IMPLEMENTATION (verified against source on 2026-05-30):
    * _load_risk_state (executor_agent.py:419-433): redis_ops.hash_get(risk_portfolio())
      returns {} for an absent key (operations.py:32-34 -> hgetall). The `if not risk_data
      or "status" not in risk_data` branch (line 430) fires, logs skip_cycle/risk_missing
      via _record_decision_event (line 432), and returns None.
    * _run_polymarket_cycle (executor_agent.py:408-417): on None risk_state it returns at
      line 413, BEFORE _run_signal_processing_phase — so no market is processed, no trade
      log, no paper position, no executor:last_trade marker.
    => The core safety behaviour is ALREADY correct; those assertions are straight green.

    DISCREPANCY with the catalog's expected_behavior sub-claim "executor:metrics flush
    still updates last_updated_ts": _flush_metrics (executor_agent.py:591) is reachable
    ONLY from _run_signal_processing_phase (line 480) and _handle_no_markets (line 493),
    both of which sit AFTER the early return on a missing risk verdict. The pre-risk
    settlement leg (_settle_open_positions -> PaperSettlementService.settle_cycle) never
    touches executor:metrics (grep: no executor_metrics writer in src/executor/). With no
    open paper positions to settle, executor:metrics is therefore NEVER written this cycle.
    The two metrics tests below lock in that true behaviour (green) and encode the
    catalog's stated intent as a strict xfail.

Track boundary respected: imports only from contracts / config / redis_layer / agents /
executor; never venues or domain.
"""

import time

import pytest
from contracts import (
    InvalidationRules,
    LearnerWeights,
    MarketState,
    OrderIntent,
    StrategySignal,
)
from redis_layer.keys import (
    executor_decisions,
    executor_metrics,
    learner_weights_current,
    market_odds,
    paper_position,
    pipeline_active_market_ids,
    pipeline_lifecycle,
    risk_portfolio,
    signal_ta,
    system_data_stale,
)
from redis_layer.operations import RedisOperations

from agents.executor_agent import ExecutorAgent


MARKET_ID = "m1"


def _seed_tradeable_state_without_risk(
    redis_ops: RedisOperations, market_id: str = MARKET_ID
) -> None:
    """Seed everything an Executor needs to fire a trade EXCEPT risk:portfolio.

    Mirrors tests/e2e/test_full_pipeline.py::_seed_pipeline (high-EV TA signal,
    cold-start learner weights, fresh odds) and explicitly opens the data-staleness
    and lifecycle gates so the ONLY thing that can stop a trade is the absent risk
    verdict under test. risk:portfolio is deliberately NOT written.
    """
    import json

    # Gate 1: data fresh.
    redis_ops.string_set(system_data_stale(), "0")
    # Gate 2: lifecycle = trading.
    redis_ops.string_set(
        pipeline_lifecycle(),
        json.dumps({"state": "trading", "market_id": market_id}),
    )
    # Pipeline-published active market list (config market_ids left empty so the agent
    # resolves markets from Redis — same path as the crashed-pipeline exemplar).
    redis_ops.string_set(pipeline_active_market_ids(), json.dumps([market_id]))

    signal = StrategySignal(
        market_state=MarketState.RANGE,
        setup_id="wyckoff_spring",
        direction="YES",
        probability=0.65,
        confidence=0.70,
        expected_edge_bps=100.0,
        expected_cost_bps=50.0,
        ev_after_costs_bps=10.0,
        expected_fill_prob=0.85,
        time_horizon_sec=300,
        invalidations=InvalidationRules(price_below=0.45, price_above=0.75, time_expiry_sec=600),
        order_intent=OrderIntent.MAKER_LIMIT,
        tags=[],
    )
    redis_ops.hash_set(signal_ta(market_id), signal.to_redis_hash())

    weights = LearnerWeights(ta=1.0, narrative=0.0, learner=0.0)
    redis_ops.hash_set(learner_weights_current(), weights.to_redis_hash())

    mid = 0.67
    redis_ops.hash_set(market_odds(market_id), {
        "best_bid": str(mid - 0.01),
        "best_ask": str(mid + 0.01),
        "mid": str(mid),
        "timestamp": str(time.time()),
    })

    # Precondition for the whole scenario: the single global risk verdict is absent.
    redis_ops.delete(risk_portfolio())
    assert redis_ops.exists(risk_portfolio()) is False


def _run_executor_once(redis_client, default_config, redis_ops: RedisOperations) -> ExecutorAgent:
    """Construct the REAL ExecutorAgent, force Redis-driven market resolution, run one cycle."""
    default_config.data_pipeline.market_ids = []  # exercise pipeline:active_market_ids path
    agent = ExecutorAgent(config=default_config, redis_client=redis_client)
    agent._initialize()
    agent.redis_ops = redis_ops  # bind to the seeded ops (same fake server)
    agent.run_cycle()
    return agent


class TestExecutorRiskPortfolioMissingHalt:
    """Absent risk:portfolio must halt the whole Executor cycle (fail-safe HALT)."""

    def test_load_risk_state_returns_none_when_key_absent(
        self, redis_client, default_config, redis_ops
    ):
        """_load_risk_state returns None and records skip_cycle/risk_missing (no signal phase)."""
        _seed_tradeable_state_without_risk(redis_ops)
        default_config.data_pipeline.market_ids = []
        agent = ExecutorAgent(config=default_config, redis_client=redis_client)
        agent._initialize()
        agent.redis_ops = redis_ops

        # Direct unit-level assertion on the contract method named in the scenario.
        assert agent._load_risk_state() is None

        decisions = redis_ops.stream_range(executor_decisions())
        risk_missing = [
            fields
            for _id, fields in decisions
            if fields.get("decision") == "skip_cycle" and fields.get("reason") == "risk_missing"
        ]
        assert len(risk_missing) == 1, (
            "_load_risk_state must record exactly one skip_cycle/risk_missing decision "
            "when risk:portfolio is absent"
        )

    def test_run_cycle_writes_no_trade_and_one_risk_missing_skip(
        self, redis_client, default_config, redis_ops
    ):
        """Full run_cycle: no trade:log:*, no paper:position:m1, single risk_missing skip."""
        _seed_tradeable_state_without_risk(redis_ops)
        _run_executor_once(redis_client, default_config, redis_ops)

        # No order may fire — the market-processing loop is skipped entirely.
        assert redis_ops.keys_scan("trade:log:*", count=50) == []
        assert redis_ops.exists(paper_position(MARKET_ID)) is False
        # executor:last_trade marker is only written by the place path, which never runs.
        assert redis_ops.exists(f"executor:last_trade:{MARKET_ID}") is False

        # executor:decisions has exactly one entry, the risk_missing skip. The signal
        # phase (which would emit per-market decisions) never ran, so there is nothing else.
        decisions = redis_ops.stream_range(executor_decisions())
        assert len(decisions) == 1, (
            f"expected a single cycle-level skip decision, got {len(decisions)}: {decisions}"
        )
        _id, fields = decisions[0]
        assert fields.get("decision") == "skip_cycle"
        assert fields.get("reason") == "risk_missing"

    def test_metrics_NOT_flushed_when_risk_missing_short_circuits_cycle(
        self, redis_client, default_config, redis_ops
    ):
        """Lock-in of CURRENT behaviour: executor:metrics is NOT written this cycle.

        The catalog's expected_behavior claims "executor:metrics flush still updates
        last_updated_ts", but _flush_metrics (executor_agent.py:591) is only reachable
        from _run_signal_processing_phase / _handle_no_markets — both AFTER the early
        return on a missing risk verdict (executor_agent.py:413). The pre-risk settlement
        leg never touches executor:metrics. With no open positions, the key stays absent.
        If this ever starts failing, the companion xfail below becomes the source of truth.
        """
        _seed_tradeable_state_without_risk(redis_ops)
        # Confirm no executor:metrics was carried over from _initialize (it only reads).
        assert redis_ops.exists(executor_metrics()) is False
        _run_executor_once(redis_client, default_config, redis_ops)

        assert redis_ops.exists(executor_metrics()) is False, (
            "CURRENT behaviour: run_cycle short-circuits at the risk_missing guard before "
            "_flush_metrics is reachable, so executor:metrics is never written this cycle"
        )

    @pytest.mark.xfail(
        reason=(
            "Catalog expected_behavior says 'executor:metrics flush still updates "
            "last_updated_ts' on a risk_missing skip, but _flush_metrics "
            "(executor_agent.py:591) is unreachable after the early return at "
            "executor_agent.py:413 and the settlement leg writes no metrics. This xfail "
            "encodes that stated intent and will XPASS if a metrics flush is ever added "
            "to the risk_missing short-circuit path."
        ),
        strict=True,
    )
    def test_metrics_SHOULD_flush_last_updated_ts_on_risk_missing(
        self, redis_client, default_config, redis_ops
    ):
        """Catalog intent: even on a risk_missing skip, executor:metrics.last_updated_ts updates."""
        _seed_tradeable_state_without_risk(redis_ops)
        _run_executor_once(redis_client, default_config, redis_ops)

        metrics = redis_ops.hash_get(executor_metrics())
        assert metrics.get("last_updated_ts") is not None, (
            "Executor should flush executor:metrics (last_updated_ts) even when the cycle "
            "halts on a missing risk:portfolio verdict"
        )
