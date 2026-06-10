"""Story 243 — pure champion/challenger evaluation engine + storage adapter.

Covers the comparison labelling, the paired sign test + promotion gate, and the
idempotent storage adapter. Agent-level wiring lives in
test_challenger_shadow_agent.py.
"""

import fakeredis
import pytest

from config.schema import RedisConfig
from contracts import (
    BIAS_YES,
    InvalidationRules,
    LearnerWeights,
    MarketState,
    NarrativeSignal,
    OrderIntent,
    StrategySignal,
)
from learner.evaluation import (
    ACTION_AWAIT,
    ACTION_DISCARD,
    ACTION_PROMOTE,
    COMPARISON_CHALLENGER_BETTER,
    COMPARISON_CHAMPION_BETTER,
    COMPARISON_TIE,
    ActiveChallenger,
    ChallengerStore,
    ShadowSample,
    WeightDecision,
    compare_pair,
    decide,
    evaluate_promotion,
    paired_sign_test,
)
from learner.evaluation.significance import (
    REASON_CHALLENGER_WORSE,
    REASON_INSUFFICIENT,
    REASON_NO_DISCORDANT,
    REASON_NOT_SIGNIFICANT,
    REASON_SIGNIFICANT,
)
from redis_layer.client import RedisClient
from redis_layer.operations import RedisOperations
from storage.database import DatabaseManager


def _redis_ops(server) -> RedisOperations:
    rc = RedisClient(RedisConfig())
    rc._client = fakeredis.FakeRedis(server=server, decode_responses=True)
    rc._connected = True
    return RedisOperations(rc)


def _sample(
    opportunity_id: str,
    comparison: str,
    *,
    pnl: float = 0.01,
    ts: float = 1000.0,
    champ: bool = True,
    chal: bool = True,
) -> ShadowSample:
    return ShadowSample(
        opportunity_id=opportunity_id,
        market_id="m_" + opportunity_id,
        regime="ranging",
        setup_id="bos_retest",
        ts=ts,
        champion_id="champ_1",
        challenger_id="chal_1",
        champion_decision=champ,
        champion_confidence=0.6,
        challenger_decision=chal,
        challenger_confidence=0.6,
        outcome="win" if pnl > 0 else "loss",
        pnl_pct=pnl,
        comparison=comparison,
    )


def _samples(challenger_wins: int, champion_wins: int, ties: int) -> list[ShadowSample]:
    out: list[ShadowSample] = []
    idx = 0
    for _ in range(challenger_wins):
        out.append(_sample(f"opp_{idx}", COMPARISON_CHALLENGER_BETTER))
        idx += 1
    for _ in range(champion_wins):
        out.append(_sample(f"opp_{idx}", COMPARISON_CHAMPION_BETTER))
        idx += 1
    for _ in range(ties):
        out.append(_sample(f"opp_{idx}", COMPARISON_TIE))
        idx += 1
    return out


# --------------------------------------------------------------------------
# comparison
# --------------------------------------------------------------------------
def test_challenger_better_when_it_skips_a_loser():
    champion = WeightDecision(decision=True, confidence=0.6, direction="YES")
    challenger = WeightDecision(decision=False, confidence=0.5, direction=None)
    assert compare_pair(champion, challenger, pnl_pct=-0.02) == COMPARISON_CHALLENGER_BETTER


def test_champion_better_when_challenger_skips_a_winner():
    champion = WeightDecision(decision=True, confidence=0.6, direction="YES")
    challenger = WeightDecision(decision=False, confidence=0.5, direction=None)
    assert compare_pair(champion, challenger, pnl_pct=0.02) == COMPARISON_CHAMPION_BETTER


def test_tie_when_both_participate():
    champion = WeightDecision(decision=True, confidence=0.6, direction="YES")
    challenger = WeightDecision(decision=True, confidence=0.7, direction="YES")
    assert compare_pair(champion, challenger, pnl_pct=0.02) == COMPARISON_TIE


def test_decide_reuses_fusion_and_diverges_when_narrative_weight_flips_decision():
    """A sub-threshold TA confidence lifted over the line by an agreeing narrative:
    champion (narrative weight 0) abstains, challenger (narrative weight 1) trades."""
    ta = StrategySignal(
        market_state=MarketState.RANGE,
        setup_id="bos_retest",
        direction="YES",
        probability=0.55,
        confidence=0.55,
        expected_edge_bps=120.0,
        expected_cost_bps=40.0,
        ev_after_costs_bps=80.0,
        expected_fill_prob=0.8,
        time_horizon_sec=300,
        invalidations=InvalidationRules(),
        order_intent=OrderIntent.MAKER_LIMIT,
    )
    narrative = NarrativeSignal(
        market_id="m1", bias=BIAS_YES, confidence=0.95, timestamp=1.0,
        source="llm", from_fallback=False,
    )
    champion = decide(LearnerWeights(ta=1.0, narrative=0.0, learner=0.0), ta, narrative, 0.58)
    challenger = decide(LearnerWeights(ta=1.0, narrative=1.0, learner=0.0), ta, narrative, 0.58)
    assert champion.decision is False
    assert challenger.decision is True
    assert compare_pair(champion, challenger, pnl_pct=0.02) == COMPARISON_CHALLENGER_BETTER


# --------------------------------------------------------------------------
# significance
# --------------------------------------------------------------------------
def test_paired_sign_test_strong_edge_is_significant():
    assert paired_sign_test(30, 0) < 1e-6
    assert paired_sign_test(0, 0) == 1.0  # no discordant pairs


def test_insufficient_samples_rejects_promotion_with_reason():
    decision = evaluate_promotion(_samples(8, 0, 2), min_samples=30, alpha=0.05)
    assert decision.promote is False
    assert decision.action == ACTION_AWAIT
    assert decision.reason == REASON_INSUFFICIENT


def test_no_discordant_pairs_discards():
    decision = evaluate_promotion(_samples(0, 0, 30), min_samples=30, alpha=0.05)
    assert decision.promote is False
    assert decision.action == ACTION_DISCARD
    assert decision.reason == REASON_NO_DISCORDANT


def test_challenger_worse_discards():
    decision = evaluate_promotion(_samples(5, 20, 5), min_samples=30, alpha=0.05)
    assert decision.promote is False
    assert decision.action == ACTION_DISCARD
    assert decision.reason == REASON_CHALLENGER_WORSE


def test_not_significant_discards():
    decision = evaluate_promotion(_samples(16, 14, 0), min_samples=30, alpha=0.05)
    assert decision.promote is False
    assert decision.action == ACTION_DISCARD
    assert decision.reason == REASON_NOT_SIGNIFICANT


def test_significant_outperformance_promotes():
    decision = evaluate_promotion(
        _samples(28, 2, 0), min_samples=30, alpha=0.05, challenger_id="chal_1", regime="ranging"
    )
    assert decision.promote is True
    assert decision.action == ACTION_PROMOTE
    assert decision.reason == REASON_SIGNIFICANT
    assert decision.p_value < 0.05
    assert decision.challenger_id == "chal_1"
    assert decision.regime == "ranging"


def test_pnl_recorded_as_evidence_not_promotion_criterion():
    """PnL is tracked as evidence; a balanced discordant split is never promoted."""
    # Challenger wins its discordant pairs on big gains; champion wins its discordant
    # pairs on small gains — challenger mean PnL is higher, yet the 15/15 split is not
    # a significant edge, so the gate must NOT promote.
    samples = [_sample(f"w_{i}", COMPARISON_CHALLENGER_BETTER, pnl=0.05, chal=True, champ=False) for i in range(15)]
    samples += [_sample(f"l_{i}", COMPARISON_CHAMPION_BETTER, pnl=0.01, chal=False, champ=True) for i in range(15)]
    decision = evaluate_promotion(samples, min_samples=30, alpha=0.05)
    assert decision.promote is False  # raw PnL never promotes on its own
    # Evidence fields are populated for the audit trail and reflect the PnL gap.
    assert decision.challenger_mean_pnl == pytest.approx(0.05)
    assert decision.champion_mean_pnl == pytest.approx(0.01)


# --------------------------------------------------------------------------
# store
# --------------------------------------------------------------------------
def _active(server, sqlite=None) -> tuple[ChallengerStore, ActiveChallenger]:
    store = ChallengerStore(_redis_ops(server), storage_db=sqlite)
    active = ActiveChallenger(
        challenger_id="chal_1",
        weights=LearnerWeights(ta=1.0, narrative=0.0, learner=0.1),
        champion_weights=LearnerWeights(ta=1.0, narrative=0.0, learner=0.05),
        regime="ranging",
        staged_after_ts=900.0,
        staged_after_trade_id="t_900",
        staged_at=901.0,
        provenance={"update_id": "chal_1"},
    )
    store.stage_challenger(active)
    return store, active


def test_stage_get_clear_active_challenger(fake_redis_server):
    store, active = _active(fake_redis_server)
    loaded = store.get_active_challenger()
    assert loaded is not None
    assert loaded.challenger_id == "chal_1"
    assert loaded.weights.learner == pytest.approx(0.1)
    store.clear_challenger()
    assert store.get_active_challenger() is None


def test_record_sample_is_idempotent_redis_only(fake_redis_server):
    store, active = _active(fake_redis_server)
    sample = _sample("opp_0", COMPARISON_TIE)
    assert store.record_sample(active, sample, now=1000.0) is True
    assert store.record_sample(active, sample, now=1000.0) is False  # dedup
    assert len(store.get_samples("chal_1")) == 1


def test_record_sample_persists_and_dedupes_with_sqlite(fake_redis_server, tmp_path):
    db = DatabaseManager(str(tmp_path / "challenger.db"))
    db.initialize()
    store, active = _active(fake_redis_server, sqlite=db)
    store.record_sample(active, _sample("opp_0", COMPARISON_CHALLENGER_BETTER), now=1000.0)
    store.record_sample(active, _sample("opp_1", COMPARISON_CHAMPION_BETTER), now=1001.0)
    # Re-stage from Redis (simulates a fresh cycle) and re-record opp_0 -> ignored.
    reloaded = store.get_active_challenger()
    assert store.record_sample(reloaded, _sample("opp_0", COMPARISON_TIE), now=1002.0) is False
    samples = store.get_samples("chal_1")
    assert len(samples) == 2
    assert {s.opportunity_id for s in samples} == {"opp_0", "opp_1"}


def test_record_decision_writes_evidence_to_sqlite(fake_redis_server, tmp_path):
    db = DatabaseManager(str(tmp_path / "challenger.db"))
    db.initialize()
    store = ChallengerStore(_redis_ops(fake_redis_server), storage_db=db)
    decision = evaluate_promotion(
        _samples(28, 2, 0), min_samples=30, alpha=0.05, challenger_id="chal_1", regime="ranging"
    )
    from learner.evaluation.store import ENTRY_PROMOTION

    store.record_decision(decision, ENTRY_PROMOTION, now=2000.0)
    row = dict(
        db.execute(
            "SELECT * FROM challenger_decisions ORDER BY id DESC LIMIT 1"
        ).fetchone()
    )
    assert row["entry_type"] == ENTRY_PROMOTION
    assert row["action"] == ACTION_PROMOTE
    assert row["promote"] == 1
    assert row["challenger_id"] == "chal_1"
    assert row["challenger_wins"] == 28
