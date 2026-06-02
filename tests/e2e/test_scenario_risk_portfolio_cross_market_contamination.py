"""E2E scenario (issue #18): one global risk:portfolio verdict (from liquid market A) must
NOT authorize a position in a different, illiquid market B within the same executor loop.

SCENARIO [shared / Risk->Executor critical path]
    pipeline:active_market_ids = [A, B] in one cycle. Market A is liquid ($20k) and gets
    an approved risk verdict; market B is illiquid ($2k < the $5k min_liquidity_usd) and,
    had Risk evaluated it, would veto/zero-size with reason "size_cap". But
    RiskManagerAgent.run_cycle loops markets, evaluates the FIRST market with a
    signal+liquidity (A), writes RiskPortfolioState(status=approved, max_size_pct=X) to the
    SINGLE global risk:portfolio key, then `break`s (src/agents/risk_agent.py:213-248).
    RiskPortfolioState carries NO market_id (src/contracts/risk_portfolio.py:10-25).
    ExecutorAgent then reads that one global verdict (executor_agent.py:411) and processes
    BOTH A and B against it (executor_agent.py:462-479).

SCENARIO-EXPECTED (the safety contract the design owes):
    Market B MUST NOT be sized off market A's max_size_pct. A correct design must NOT let
    one market's approved verdict authorize size for a different, illiquid market: the
    executor must re-derive/guard size per-market against B's own liquidity, or
    risk:portfolio must be scoped per market so B inherits a veto/zero size. SAFE outcome:
    no trade:pending:{B} and no paper:position:{B} are created (B is vetoed or sized to 0);
    an executor:decisions skip_market (size_zero / risk_veto / liquidity) event exists for B.
    Only market A may trade.

FIX (issue #18 — executor-side per-market liquidity guard):
    risk:portfolio stays a single GLOBAL portfolio verdict (drawdown / daily-loss /
    cooldown / exposure are genuinely portfolio-wide). The executor now re-reads
    market:{id}:liquidity per market and runs check_eligibility before submit
    (MarketProcessor._apply_liquidity_guard). A market whose own snapshot fails the $5k
    floor is blocked even when the global verdict is approved (no trade:pending /
    paper:position; an executor:decisions skip_market event with reason "liquidity"). A
    market with no seeded snapshot stays lenient — the data pipeline writes it in prod.

This module makes the safety contract executable:
  * test_risk_writes_one_global_verdict_from_first_market — grounds the root cause: Risk
    drives one real cycle over [A, B], evaluates only A (break after first), and leaves a
    single global approved verdict with NO market scoping. Documents the INTENTIONAL design.
  * test_illiquid_market_B_SHOULD_NOT_inherit_market_A_approval — the fail-safe: illiquid B
    is blocked (skip_market, reason "liquidity") off A's verdict; only liquid A trades.

Track boundary respected: imports only from contracts / config / redis_layer / agents /
executor; never venues or domain.
"""

from __future__ import annotations

import json
import time

from contracts import (
    InvalidationRules,
    LearnerWeights,
    LiquiditySnapshot,
    MarketState,
    OrderIntent,
    StrategySignal,
)
from redis_layer.keys import (
    executor_decisions,
    learner_weights_current,
    market_liquidity,
    market_odds,
    paper_position,
    pipeline_active_market_ids,
    risk_portfolio,
    signal_ta,
    system_data_stale,
    trade_pending,
)
from redis_layer.operations import RedisOperations

from agents.executor_agent import ExecutorAgent
from agents.risk_agent import RiskManagerAgent

# Market A is liquid and gets evaluated/approved first; B is illiquid.
MARKET_A = "market_a_liquid"
MARKET_B = "market_b_illiquid"

# A: $20k available — comfortably above the $5k min_liquidity_usd.
LIQUIDITY_A_USD = 20_000.0
# B: $2k available — below the $5k floor; Risk would veto/zero-size B with reason "size_cap".
LIQUIDITY_B_USD = 2_000.0


def _high_ev_signal() -> StrategySignal:
    """A confidently-actionable signal that clears every executor gate.

    confidence 0.70 > min_confidence_threshold (0.58); ev_after_costs_bps 300 >
    min_edge_buffer_bps (200), so neither fusion-abstain nor the consumption rule blocks
    it. Both A and B carry the IDENTICAL signal so the ONLY differentiator between them is
    market liquidity — isolating the cross-market authorization leak as the sole cause of
    any trade on B.
    """
    return StrategySignal(
        market_state=MarketState.RANGE,
        setup_id="wyckoff_spring",
        direction="YES",
        probability=0.65,
        confidence=0.70,
        expected_edge_bps=350.0,
        expected_cost_bps=50.0,
        ev_after_costs_bps=300.0,
        expected_fill_prob=0.85,
        time_horizon_sec=300,
        invalidations=InvalidationRules(price_below=0.45, price_above=0.75, time_expiry_sec=600),
        order_intent=OrderIntent.MAKER_LIMIT,
        tags=[],
    )


def _seed_two_market_cycle(redis_ops: RedisOperations) -> None:
    """Seed pipeline:active_market_ids=[A, B] with identical signals + odds, A liquid / B illiquid.

    Mirrors the seed-then-drive helper in tests/e2e/test_full_pipeline.py::_seed_pipeline,
    extended to two markets so the single-global-verdict path is exercised. risk:portfolio is
    deliberately NOT pre-seeded — the real RiskManagerAgent writes it from market A.
    """
    redis_ops.string_set(system_data_stale(), "0")
    redis_ops.string_set(pipeline_active_market_ids(), json.dumps([MARKET_A, MARKET_B]))

    weights = LearnerWeights(ta=1.0, narrative=0.0, learner=0.0)
    redis_ops.hash_set(learner_weights_current(), weights.to_redis_hash())

    for market_id, liquidity_usd in ((MARKET_A, LIQUIDITY_A_USD), (MARKET_B, LIQUIDITY_B_USD)):
        redis_ops.hash_set(signal_ta(market_id), _high_ev_signal().to_redis_hash())
        mid = 0.67
        redis_ops.hash_set(market_odds(market_id), {
            "best_bid": str(mid - 0.01),
            "best_ask": str(mid + 0.01),
            "mid": str(mid),
            "timestamp": str(time.time()),
        })
        snapshot = LiquiditySnapshot(
            mid_price=mid,
            available_liquidity_usd=liquidity_usd,
            depth_bps=50.0,
            imbalance=0.55,
        )
        redis_ops.string_set(market_liquidity(market_id), json.dumps(snapshot.to_dict()))


def _drive_risk_cycle(redis_client, default_config, redis_ops: RedisOperations) -> RiskManagerAgent:
    """Run ONE real RiskManagerAgent cycle over [A, B] (resolves markets from Redis)."""
    default_config.data_pipeline.market_ids = []  # force pipeline:active_market_ids resolution
    risk = RiskManagerAgent(config=default_config, redis_client=redis_client)
    risk._initialize()
    risk.redis_ops = redis_ops
    risk.run_cycle()
    return risk


def _decisions_for_market(redis_ops: RedisOperations, market_id: str) -> list[dict[str, str]]:
    """All executor:decisions stream entries whose market_id field equals `market_id`."""
    return [
        fields
        for _id, fields in redis_ops.stream_range(executor_decisions())
        if fields.get("market_id") == market_id
    ]


def _disable_paper_floor(default_config) -> None:
    """Remove the PR-R min-ticket floor so size = max_size_pct x capital exactly.

    With the floor active, an approved verdict would force a >=$5 ticket regardless of
    sizing; disabling it makes B's trade attributable solely to inheriting A's max_size_pct.
    """
    default_config.executor.paper_dev_min_ticket_usd = 0.0


class TestRiskPortfolioCrossMarketContamination:
    """One global risk:portfolio verdict (from A) must not authorize a position for illiquid B."""

    def test_risk_writes_one_global_verdict_from_first_market(self, redis_client, default_config, redis_ops):
        """Root cause: Risk evaluates only market A (break after first) and writes ONE global verdict.

        Proves the precondition the whole scenario depends on: a single, market-agnostic
        risk:portfolio approval derived exclusively from the liquid market A.
        """
        _seed_two_market_cycle(redis_ops)
        risk = _drive_risk_cycle(redis_client, default_config, redis_ops)

        # Exactly one market was evaluated then `break` (src/agents/risk_agent.py:248).
        assert risk._markets_evaluated_this_cycle == 1
        assert risk._approved_this_cycle == 1

        state = redis_ops.hash_get(risk_portfolio())
        # Market A is liquid -> approved with a positive size cap (0.5% hard cap dominates).
        assert state["status"] == "approved"
        assert float(state["max_size_pct"]) > 0.0
        assert state["reason"] == "ok"
        # RiskPortfolioState has NO market_id field — the verdict carries no market scoping,
        # so the executor cannot tell this approval was derived only from market A.
        assert "market_id" not in state

    def test_illiquid_market_B_SHOULD_NOT_inherit_market_A_approval(self, redis_client, default_config, redis_ops):
        """Intended fail-safe: illiquid B is sized to 0 / vetoed; only liquid A may trade."""
        _disable_paper_floor(default_config)
        _seed_two_market_cycle(redis_ops)
        _drive_risk_cycle(redis_client, default_config, redis_ops)

        executor = ExecutorAgent(config=default_config, redis_client=redis_client)
        executor._initialize()
        executor.redis_ops = redis_ops
        executor.run_cycle()

        # Liquid market A is still allowed to trade.
        assert redis_ops.exists(paper_position(MARKET_A)) is True

        # SAFE outcome: illiquid B must NOT have a position or a pending snapshot.
        assert redis_ops.exists(paper_position(MARKET_B)) is False, (
            "B (liquidity $2k < $5k floor) must not open a paper position off market A's verdict"
        )
        assert redis_ops.hash_get(trade_pending(MARKET_B)) == {}, (
            "B must not leave a trade:pending snapshot when it was never independently approved"
        )

        # B must record a skip decision attributable to its own (in)liquidity / sizing.
        b_decisions = _decisions_for_market(redis_ops, MARKET_B)
        assert any(
            d.get("decision") in ("skip_market", "skip_cycle")
            and d.get("reason") in ("size_zero", "liquidity", "size_cap", "risk_veto")
            for d in b_decisions
        ), "Executor should record a per-market skip (size_zero/liquidity/risk_veto) for illiquid B"
