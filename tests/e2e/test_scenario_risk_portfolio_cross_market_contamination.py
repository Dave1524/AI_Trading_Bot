"""E2E scenario: one global risk:portfolio verdict (from liquid market A) authorizes a
position in illiquid market B within the same executor loop.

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

ACTUAL IMPLEMENTATION (verified against source on 2026-05-30):
    The executor's per-market pipeline reads ONLY TA / narrative / calibration into its
    MarketContext (src/executor/market_context_reader.py:57-62) — there is NO
    market:{id}:liquidity read anywhere on the executor path. MarketProcessor._resolve_position_size
    (src/executor/market_processor.py:339-377) sizes purely from the shared
    risk_state.max_size_pct + risk_state.status. So the global approved verdict derived
    from liquid market A directly authorizes a non-zero size for illiquid market B, opening
    a paper:position:{B} + trade:pending:{B}. This is the cross-market authorization leak;
    the SAFE outcome above is NOT satisfied, so this module follows the
    pipeline_crash_stale_ttl pattern: a characterization test GREEN on the current (unsafe)
    behavior, plus an xfail(strict=True) test encoding the intended-correct behavior.

This module makes the gap executable:
  * test_risk_writes_one_global_verdict_from_first_market — grounds the root cause: Risk
    drives one real cycle over [A, B], evaluates only A (break after first), and leaves a
    single global approved verdict with NO market scoping.
  * test_global_approved_verdict_LEAKS_size_to_illiquid_market_B — CURRENT (unsafe)
    behavior: B inherits A's approval and opens a paper position. Green today; documents
    the leak in code.
  * test_illiquid_market_B_SHOULD_NOT_inherit_market_A_approval — xfail(strict=True);
    encodes the fail-safe ("any failure -> HALT; never size B off A"). XPASSes the moment
    the leak is fixed, alerting whoever closes it that the lock-in assertions must change.

Track boundary respected: imports only from contracts / config / redis_layer / agents /
executor; never venues or domain.
"""

from __future__ import annotations

import json
import time

import pytest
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

    def test_global_approved_verdict_LEAKS_size_to_illiquid_market_B(self, redis_client, default_config, redis_ops):
        """CURRENT (unsafe) behavior: illiquid B inherits A's approval and opens a paper position.

        If this test ever fails, the cross-market authorization leak has been closed and the
        companion xfail test below becomes the source of truth.
        """
        _disable_paper_floor(default_config)
        _seed_two_market_cycle(redis_ops)
        _drive_risk_cycle(redis_client, default_config, redis_ops)

        executor = ExecutorAgent(config=default_config, redis_client=redis_client)
        executor._initialize()
        executor.redis_ops = redis_ops
        executor.run_cycle()  # entry cycle only (no settlement) so positions are still OPEN

        # Sanity: the liquid market A traded (proves the executor loop reached B too).
        assert redis_ops.exists(paper_position(MARKET_A)) is True
        assert redis_ops.hash_get(trade_pending(MARKET_A)).get("status") == "open"

        # THE LEAK: illiquid B inherited A's global approval and opened a position even
        # though B's own $2k liquidity is below the $5k floor and Risk never evaluated B.
        assert redis_ops.exists(paper_position(MARKET_B)) is True, (
            "CURRENT behavior: executor never re-reads market:{B}:liquidity; it sizes B off "
            "the global risk_state.max_size_pct derived from liquid market A, opening a "
            "paper:position for the illiquid market."
        )
        b_pending = redis_ops.hash_get(trade_pending(MARKET_B))
        assert b_pending.get("status") == "open"
        assert float(b_pending["size"]) > 0.0

        # The leak surfaces as a `trade` decision for B (not a skip).
        b_decisions = _decisions_for_market(redis_ops, MARKET_B)
        assert any(d.get("decision") == "trade" for d in b_decisions), (
            "CURRENT behavior: B records a `trade` decision, not a skip — no per-market "
            "liquidity guard runs on the executor path."
        )

    @pytest.mark.xfail(
        reason=(
            "Cross-market authorization leak: there is ONE global risk:portfolio key with no "
            "market_id (src/contracts/risk_portfolio.py:10-25). RiskManagerAgent.run_cycle "
            "evaluates only the first market with a signal+liquidity, then `break`s "
            "(src/agents/risk_agent.py:213-248). The executor reads that single verdict "
            "(executor_agent.py:411) and applies it to EVERY market in the cycle "
            "(executor_agent.py:462-479); MarketProcessor never re-reads market:{id}:liquidity "
            "(market_context_reader.py:57-62) and sizes purely off risk_state.max_size_pct "
            "(market_processor.py:339-377). The fail-safe default ('any failure -> HALT') "
            "requires that an approval derived from liquid market A NOT authorize a position "
            "for illiquid market B. This xfail encodes that intended-correct behavior and "
            "will XPASS once the leak is fixed (per-market liquidity guard or per-market "
            "risk:portfolio scoping)."
        ),
        strict=True,
    )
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
