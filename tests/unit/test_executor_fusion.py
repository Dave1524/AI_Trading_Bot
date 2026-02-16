"""Unit tests for executor signal fusion (AC-02)."""

import pytest
from contracts import StrategySignal, NarrativeSignal, LearnerWeights
from contracts import MarketState, OrderIntent, InvalidationRules
from contracts import BIAS_YES, BIAS_NO, BIAS_NEUTRAL, SOURCE_LLM, SOURCE_FALLBACK

from executor.fusion import fuse_signal, FusedSignal


def _ta_signal(confidence: float = 0.70, direction: str = "YES", probability: float = 0.65) -> StrategySignal:
    return StrategySignal(
        market_state=MarketState.RANGE,
        setup_id="wyckoff_spring",
        direction=direction,
        probability=probability,
        confidence=confidence,
        expected_edge_bps=150.0,
        expected_cost_bps=50.0,
        ev_after_costs_bps=100.0,
        expected_fill_prob=0.85,
        time_horizon_sec=300,
        invalidations=InvalidationRules(),
        order_intent=OrderIntent.MAKER_LIMIT,
        tags=[],
    )


def _narrative(bias: str = BIAS_YES, confidence: float = 0.72) -> NarrativeSignal:
    return NarrativeSignal(
        market_id="m1",
        bias=bias,
        confidence=confidence,
        timestamp=1700000000.0,
        source=SOURCE_LLM,
        from_fallback=False,
        summary="",
    )


class TestFuseSignal:
    """Fusion uses learner weights; abstain when confidence <= 0.58."""

    def test_no_ta_signal_abstain(self):
        weights = LearnerWeights(ta=1.0, narrative=0.0, learner=0.0)
        result = fuse_signal(None, None, weights)
        assert result.direction is None
        assert result.confidence == 0.0

    def test_confidence_below_threshold_abstain(self):
        ta = _ta_signal(confidence=0.50)
        weights = LearnerWeights(ta=1.0, narrative=0.0, learner=0.0)
        result = fuse_signal(ta, None, weights, min_confidence_threshold=0.58)
        assert result.direction is None
        assert result.confidence == 0.50

    def test_confidence_at_threshold_abstain(self):
        ta = _ta_signal(confidence=0.58)
        weights = LearnerWeights(ta=1.0, narrative=0.0, learner=0.0)
        result = fuse_signal(ta, None, weights, min_confidence_threshold=0.58)
        assert result.direction is None

    def test_confidence_above_threshold_approve(self):
        ta = _ta_signal(confidence=0.70, direction="YES", probability=0.65)
        weights = LearnerWeights(ta=1.0, narrative=0.0, learner=0.0)
        result = fuse_signal(ta, None, weights, min_confidence_threshold=0.58)
        assert result.direction == "YES"
        assert result.confidence == 0.70
        assert result.probability == 0.65

    def test_one_decision_per_market_direction_from_ta(self):
        ta = _ta_signal(confidence=0.80, direction="NO", probability=0.35)
        weights = LearnerWeights(ta=1.0, narrative=0.0, learner=0.0)
        result = fuse_signal(ta, None, weights)
        assert result.direction == "NO"
        assert result.probability == 0.35

    def test_cold_start_weights_ta_only(self):
        ta = _ta_signal(confidence=0.65)
        weights = LearnerWeights(ta=1.0, narrative=0.0, learner=0.0)
        result = fuse_signal(ta, None, weights)
        assert result.direction == "YES"
        assert result.confidence == 0.65

    def test_weighted_fusion_with_narrative(self):
        ta = _ta_signal(confidence=0.60)
        nar = _narrative(confidence=0.80)
        weights = LearnerWeights(ta=0.6, narrative=0.4, learner=0.0)
        result = fuse_signal(ta, nar, weights, min_confidence_threshold=0.58)
        expected_conf = (0.60 * 0.6 + 0.80 * 0.4) / (0.6 + 0.4)
        assert result.confidence == pytest.approx(expected_conf)
        assert result.direction == "YES"

    def test_narrative_weight_zero_ignores_narrative(self):
        ta = _ta_signal(confidence=0.70)
        nar = _narrative(confidence=0.90)
        weights = LearnerWeights(ta=1.0, narrative=0.0, learner=0.0)
        result = fuse_signal(ta, nar, weights)
        assert result.confidence == 0.70
        assert result.direction == "YES"

    def test_narrative_disagrees_with_ta_ignores_narrative_weight(self):
        """DOC-017 Fix Now #4: When Narrative weight > 0 but bias disagrees with TA, use TA only."""
        ta = _ta_signal(confidence=0.60, direction="YES")
        nar = _narrative(bias=BIAS_NO, confidence=0.90)
        weights = LearnerWeights(ta=0.6, narrative=0.4, learner=0.0)
        result = fuse_signal(ta, nar, weights, min_confidence_threshold=0.58)
        assert result.confidence == 0.60
        assert result.direction == "YES"

    def test_narrative_neutral_uses_narrative_weight(self):
        """When Narrative is NEUTRAL, it contributes to fused confidence."""
        ta = _ta_signal(confidence=0.60, direction="YES")
        nar = _narrative(bias=BIAS_NEUTRAL, confidence=0.80)
        weights = LearnerWeights(ta=0.6, narrative=0.4, learner=0.0)
        result = fuse_signal(ta, nar, weights, min_confidence_threshold=0.58)
        expected_conf = (0.60 * 0.6 + 0.80 * 0.4) / (0.6 + 0.4)
        assert result.confidence == pytest.approx(expected_conf)
        assert result.direction == "YES"
