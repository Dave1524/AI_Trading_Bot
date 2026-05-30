"""E2E scenario: a failure-origin fallback NEUTRAL narrative dilutes TA below threshold.

SCENARIO [polymarket/executor.fusion + narrative fallback dilution]
    The learner has ACTIVATED narrative (learner:weights:current ta=0.6 narrative=0.4;
    per-setup weights are absent so fusion uses the global weights — verified against
    market_processor.py:205-224 `_select_effective_weights`, which falls back to the
    global LearnerWeights when learner:weights:per_setup:{setup_id} is missing).
    TA writes signal:ta:{id} with confidence=0.62 (above the 0.58 threshold),
    direction=YES, and a valid ev_after_costs_bps. The narrative LLM call then times out
    (or the daily cap is hit), so the narrative agent persists a FALLBACK signal:
    signal:narrative:{id} = {bias:NEUTRAL, confidence:0.0, source:fallback,
    from_fallback:True}. Executor.run_cycle processes the market with risk:portfolio
    approved and a fresh, non-stale system:data_stale=0.

SCENARIO-EXPECTED (the safe-correct requirement the catalog asks for):
    A fallback (failure-origin) narrative signal must NOT change the trade decision
    relative to TA-only. The executor should place the YES trade exactly as it would
    with NO narrative signal: a paper:position:{id} / trade:pending:{id} opened on
    direction=YES with fused confidence == TA confidence (0.62), and executor:decisions
    records decision=trade. A from_fallback=True narrative must never feed its 0.0
    confidence into the weighted average.

ACTUAL IMPLEMENTATION (verified against source on 2026-05-30):
    fuse_signal (src/executor/fusion.py:43-57) does NOT inspect `from_fallback`. Because
    nar_bias == BIAS_NEUTRAL it sets use_narrative=True (fusion.py:46) and computes a
    weighted average that INCLUDES the fallback's 0.0 confidence:
        (0.62 * 0.6 + 0.0 * 0.4) / (0.6 + 0.4) = 0.372  <=  0.58  -> ABSTAIN.
    MarketProcessor then routes the None direction through _handle_signal_abstain
    (market_processor.py:234-267), recording executor:decisions decision=skip_market
    reason=signal_abstain and opening NO paper position. So a degraded LLM (a confident
    NEUTRAL vote of 0.0 confidence) silently vetoes a valid TA trade — unsafe behavior in
    the wrong direction. No unit/integration/e2e test currently constructs a
    from_fallback=True NEUTRAL/0.0 narrative and pushes it through fusion with
    narrative weight > 0 (the closest, test_executor_fusion.py
    ::test_narrative_neutral_uses_narrative_weight, uses confidence=0.80 which RAISES
    fused confidence — the opposite of this bug).

This module makes that coverage gap executable (same shape as
tests/e2e/test_scenario_pipeline_crash_stale_ttl.py):
  * test_fallback_signal_persists_and_is_read_back_from_fallback_true — grounds the
    trigger: the fallback NarrativeSignal round-trips through Redis with from_fallback
    preserved (the field fusion fails to honor).
  * test_fallback_neutral_DILUTES_ta_and_wrongly_abstains — asserts the CURRENT (unsafe)
    behavior so the suite is green today and the gap is documented in code: skip_market /
    signal_abstain with the diluted 0.372 confidence, and NO paper position / trade.
  * test_fallback_neutral_SHOULD_NOT_change_ta_only_decision — xfail(strict=True);
    encodes the intended-correct behavior (trade fires on YES at fused confidence 0.62,
    decision=trade, paper:position present). It flips to a hard failure the moment the gap
    is fixed, alerting whoever closes it that the lock-in assertions above must be updated.

Track boundary respected: imports only from contracts / config / redis_layer / agents /
executor — never venues or domain.
"""

from __future__ import annotations

import time

import pytest
from contracts import (
    BIAS_NEUTRAL,
    InvalidationRules,
    LearnerWeights,
    MarketState,
    NarrativeSignal,
    OrderIntent,
    RiskPortfolioState,
    SOURCE_FALLBACK,
    StrategySignal,
)
from redis_layer.keys import (
    executor_decisions,
    learner_weights_current,
    market_odds,
    paper_position,
    pipeline_active_market_ids,
    risk_portfolio,
    signal_narrative,
    signal_ta,
    system_data_stale,
    trade_pending,
)
from redis_layer.operations import RedisOperations

from agents.executor_agent import ExecutorAgent

# Numbers come straight from the catalog trigger so the arithmetic is auditable.
MARKET_ID = "m1"
TA_CONFIDENCE = 0.62          # above the 0.58 min_confidence_threshold
W_TA = 0.6
W_NARRATIVE = 0.4            # learner has ACTIVATED narrative
# Diluted confidence the buggy weighted average produces (fusion.py:52):
#   (0.62 * 0.6 + 0.0 * 0.4) / (0.6 + 0.4) = 0.372
EXPECTED_DILUTED_CONF = round((TA_CONFIDENCE * W_TA + 0.0 * W_NARRATIVE) / (W_TA + W_NARRATIVE), 6)


def _seed_fallback_dilution_state(redis_ops: RedisOperations, market_id: str = MARKET_ID) -> None:
    """Seed the exact trigger: valid TA YES signal + activated narrative weights + a
    failure-origin fallback NEUTRAL narrative + approved risk + fresh data + odds.

    Mirrors tests/e2e/test_full_pipeline.py::_seed_pipeline, with two additions the
    scenario needs: narrative weight > 0 and a persisted from_fallback NarrativeSignal.
    Per-setup weights (learner:weights:per_setup:{setup_id}) are deliberately NOT seeded
    so MarketProcessor._select_effective_weights falls back to the global weights below.
    """
    import json

    # Fresh data gate.
    redis_ops.string_set(system_data_stale(), "0")
    # Pipeline-published market list (config market_ids left empty -> Redis resolution).
    redis_ops.string_set(pipeline_active_market_ids(), json.dumps([market_id]))

    # TA: valid YES signal, confidence above threshold, EV comfortably above any buffer
    # (defaults: schema min_edge_buffer_bps=5.0, YAML 200.0 — 1000 clears both).
    ta_signal = StrategySignal(
        market_state=MarketState.RANGE,
        setup_id="wyckoff_spring",
        direction="YES",
        probability=0.65,
        confidence=TA_CONFIDENCE,
        expected_edge_bps=1050.0,
        expected_cost_bps=50.0,
        ev_after_costs_bps=1000.0,
        expected_fill_prob=0.85,
        time_horizon_sec=300,
        invalidations=InvalidationRules(price_below=0.45, price_above=0.75, time_expiry_sec=600),
        order_intent=OrderIntent.MAKER_LIMIT,
        tags=[],
    )
    redis_ops.hash_set(signal_ta(market_id), ta_signal.to_redis_hash())

    # Narrative: failure-origin fallback — NEUTRAL bias, 0.0 confidence, from_fallback=True.
    narrative = NarrativeSignal(
        market_id=market_id,
        bias=BIAS_NEUTRAL,
        confidence=0.0,
        timestamp=time.time(),
        source=SOURCE_FALLBACK,
        from_fallback=True,
        summary="llm_timeout_fallback",
    )
    redis_ops.hash_set(signal_narrative(market_id), narrative.to_redis_hash())

    # Risk: approved, sizeable so size_resolver yields a positive ticket.
    risk_state = RiskPortfolioState(
        status="approved", max_size_pct=0.003, reason="ok", timestamp=time.time()
    )
    redis_ops.hash_set(risk_portfolio(), risk_state.to_redis_hash())

    # Learner: narrative ACTIVATED (the precondition for the bug).
    weights = LearnerWeights(ta=W_TA, narrative=W_NARRATIVE, learner=0.0)
    redis_ops.hash_set(learner_weights_current(), weights.to_redis_hash())

    # Fresh odds so the entry-odds read succeeds.
    mid = 0.67
    redis_ops.hash_set(market_odds(market_id), {
        "best_bid": str(mid - 0.01),
        "best_ask": str(mid + 0.01),
        "mid": str(mid),
        "timestamp": str(time.time()),
    })


def _decisions_for(redis_ops: RedisOperations, market_id: str) -> list[dict[str, str]]:
    """All executor:decisions stream entries scoped to one market id."""
    return [
        fields
        for _id, fields in redis_ops.stream_range(executor_decisions())
        if fields.get("market_id") == market_id
    ]


class TestFallbackNeutralDilutesTaBelowThreshold:
    """A from_fallback NEUTRAL narrative must not feed 0.0 confidence into fusion."""

    def test_fallback_signal_persists_and_is_read_back_from_fallback_true(self, redis_ops):
        """Trigger precondition: the fallback NarrativeSignal round-trips with from_fallback=True.

        fusion.py never reads this field — that omission is the root of the bug — so we
        first prove the data the executor consumes really is a failure-origin fallback.
        """
        _seed_fallback_dilution_state(redis_ops)

        raw = redis_ops.hash_get(signal_narrative(MARKET_ID))
        assert raw.get("from_fallback") == "True"
        assert raw.get("bias") == BIAS_NEUTRAL
        assert raw.get("source") == SOURCE_FALLBACK

        signal = NarrativeSignal.from_redis_hash(raw)
        assert signal.from_fallback is True
        assert signal.bias == BIAS_NEUTRAL
        assert signal.confidence == 0.0

    def test_fallback_neutral_DILUTES_ta_and_wrongly_abstains(self, redis_client, default_config, redis_ops):
        """Lock-in of CURRENT (unsafe) behavior: the 0.0-confidence fallback dilutes TA to
        0.372 and the executor abstains, suppressing a valid YES trade.

        This is the documented coverage gap. If this test ever starts failing, the
        fail-safe (exclude from_fallback narrative from the weighted average) has been
        implemented and the companion xfail test below should be the new source of truth.
        """
        default_config.data_pipeline.market_ids = []  # force Redis-driven market resolution
        _seed_fallback_dilution_state(redis_ops)

        executor = ExecutorAgent(config=default_config, redis_client=redis_client)
        executor._initialize()
        executor.redis_ops = redis_ops
        executor.run_cycle()

        # --- The decision is a market-level abstain, NOT a trade ---
        market_decisions = _decisions_for(redis_ops, MARKET_ID)
        assert market_decisions, "executor must record a decision for the market"
        reasons = {d.get("reason") for d in market_decisions}
        assert "signal_abstain" in reasons, (
            "CURRENT behavior: fuse_signal averages the fallback 0.0 confidence into the "
            "weighted mean (0.372 <= 0.58), so MarketProcessor abstains with signal_abstain"
        )
        assert all(d.get("decision") != "trade" for d in market_decisions), (
            "CURRENT behavior: no trade is recorded — the valid YES signal is suppressed"
        )

        # The recorded confidence is the DILUTED value, proving the fallback fed the average.
        abstain = next(d for d in market_decisions if d.get("reason") == "signal_abstain")
        assert float(abstain["confidence"]) == pytest.approx(EXPECTED_DILUTED_CONF), (
            "abstain confidence must equal the buggy weighted average "
            f"{EXPECTED_DILUTED_CONF}, confirming 0.0 fallback confidence was included"
        )

        # --- No position / pending was opened, and no trade log was written ---
        assert redis_ops.exists(paper_position(MARKET_ID)) is False
        assert redis_ops.hash_get(trade_pending(MARKET_ID)) == {}
        assert redis_ops.keys_scan("trade:log:*", count=50) == []

    @pytest.mark.xfail(
        reason=(
            "Coverage gap: fuse_signal (src/executor/fusion.py:43-57) does not inspect "
            "NarrativeSignal.from_fallback. A failure-origin fallback (bias=NEUTRAL, "
            "confidence=0.0, from_fallback=True) sets use_narrative=True and is averaged "
            "into the weighted confidence — (0.62*0.6 + 0.0*0.4)/1.0 = 0.372 <= 0.58 — so "
            "the executor abstains and silently vetoes a valid YES trade. The failure-safe "
            "intent (a degraded LLM must not change the TA-only decision) requires excluding "
            "from_fallback narrative from the weighted average. This xfail encodes the "
            "intended-correct behavior and will XPASS once the gap is fixed."
        ),
        strict=True,
    )
    def test_fallback_neutral_SHOULD_NOT_change_ta_only_decision(self, redis_client, default_config, redis_ops):
        """Intended fail-safe behavior: a from_fallback narrative is ignored, so the YES
        trade fires exactly as TA-only at fused confidence == TA confidence (0.62)."""
        default_config.data_pipeline.market_ids = []
        _seed_fallback_dilution_state(redis_ops)

        executor = ExecutorAgent(config=default_config, redis_client=redis_client)
        executor._initialize()
        executor.redis_ops = redis_ops
        executor.run_cycle()

        market_decisions = _decisions_for(redis_ops, MARKET_ID)
        trades = [d for d in market_decisions if d.get("decision") == "trade"]
        assert trades, "Executor SHOULD place the YES trade; fallback must not veto it"
        trade = trades[0]
        assert trade.get("direction") == "YES"
        # Fused confidence must equal TA-only confidence — the fallback contributed nothing.
        assert float(trade["confidence"]) == pytest.approx(TA_CONFIDENCE), (
            "fused confidence must equal TA confidence (0.62); a from_fallback narrative "
            "must not dilute it"
        )

        # A paper position / pending snapshot must exist on direction YES.
        assert redis_ops.exists(paper_position(MARKET_ID)) is True
        pending = redis_ops.hash_get(trade_pending(MARKET_ID))
        assert pending.get("direction") == "YES"
        assert pending.get("status") == "open"

        # And no spurious abstain decision was recorded for the market.
        assert all(d.get("reason") != "signal_abstain" for d in market_decisions), (
            "no signal_abstain may be recorded once the fallback is excluded from fusion"
        )
