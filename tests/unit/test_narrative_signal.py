"""Unit tests for NarrativeSignal contract (SPEC-005)."""

import pytest

from contracts.narrative_signal import (
    NarrativeSignal,
    BIAS_YES,
    BIAS_NO,
    BIAS_NEUTRAL,
    VALID_BIASES,
    SOURCE_LLM,
    SOURCE_SEMANTIC,
    SOURCE_FALLBACK,
    VALID_SOURCES,
)


class TestNarrativeSignalValidation:
    """Test NarrativeSignal field validation."""

    def test_valid_signal_yes(self):
        sig = NarrativeSignal(
            market_id="m1", bias=BIAS_YES, confidence=0.8,
            timestamp=1700000000.0, source=SOURCE_LLM, from_fallback=False,
        )
        assert sig.bias == "YES"
        assert sig.confidence == 0.8

    def test_valid_signal_no(self):
        sig = NarrativeSignal(
            market_id="m1", bias=BIAS_NO, confidence=0.5,
            timestamp=1700000000.0, source=SOURCE_LLM, from_fallback=False,
        )
        assert sig.bias == "NO"

    def test_valid_signal_neutral(self):
        sig = NarrativeSignal(
            market_id="m1", bias=BIAS_NEUTRAL, confidence=0.0,
            timestamp=1700000000.0, source=SOURCE_FALLBACK, from_fallback=True,
        )
        assert sig.bias == "NEUTRAL"
        assert sig.from_fallback is True

    def test_invalid_bias_raises(self):
        with pytest.raises(ValueError, match="bias must be one of"):
            NarrativeSignal(
                market_id="m1", bias="MAYBE", confidence=0.5,
                timestamp=1700000000.0, source=SOURCE_LLM, from_fallback=False,
            )

    def test_confidence_below_zero_raises(self):
        with pytest.raises(ValueError, match="confidence must be"):
            NarrativeSignal(
                market_id="m1", bias=BIAS_YES, confidence=-0.1,
                timestamp=1700000000.0, source=SOURCE_LLM, from_fallback=False,
            )

    def test_confidence_above_one_raises(self):
        with pytest.raises(ValueError, match="confidence must be"):
            NarrativeSignal(
                market_id="m1", bias=BIAS_YES, confidence=1.1,
                timestamp=1700000000.0, source=SOURCE_LLM, from_fallback=False,
            )

    def test_confidence_boundary_zero(self):
        sig = NarrativeSignal(
            market_id="m1", bias=BIAS_NEUTRAL, confidence=0.0,
            timestamp=1700000000.0, source=SOURCE_FALLBACK, from_fallback=True,
        )
        assert sig.confidence == 0.0

    def test_confidence_boundary_one(self):
        sig = NarrativeSignal(
            market_id="m1", bias=BIAS_YES, confidence=1.0,
            timestamp=1700000000.0, source=SOURCE_LLM, from_fallback=False,
        )
        assert sig.confidence == 1.0

    def test_invalid_source_raises(self):
        with pytest.raises(ValueError, match="source must be one of"):
            NarrativeSignal(
                market_id="m1", bias=BIAS_YES, confidence=0.5,
                timestamp=1700000000.0, source="twitter", from_fallback=False,
            )

    def test_all_valid_sources(self):
        for src in [SOURCE_LLM, SOURCE_SEMANTIC, SOURCE_FALLBACK]:
            sig = NarrativeSignal(
                market_id="m1", bias=BIAS_NEUTRAL, confidence=0.0,
                timestamp=1.0, source=src, from_fallback=False,
            )
            assert sig.source == src

    def test_default_summary_empty(self):
        sig = NarrativeSignal(
            market_id="m1", bias=BIAS_YES, confidence=0.5,
            timestamp=1.0, source=SOURCE_LLM, from_fallback=False,
        )
        assert sig.summary == ""


class TestNarrativeSignalSerialization:
    """Test Redis Hash serialization round-trip."""

    def test_to_redis_hash(self, sample_narrative_signal):
        h = sample_narrative_signal.to_redis_hash()
        assert h["market_id"] == "market_abc_123"
        assert h["bias"] == "YES"
        assert h["confidence"] == "0.72"
        assert h["source"] == "llm"
        assert h["from_fallback"] == "False"

    def test_from_redis_hash_round_trip(self, sample_narrative_signal):
        h = sample_narrative_signal.to_redis_hash()
        restored = NarrativeSignal.from_redis_hash(h)
        assert restored.market_id == sample_narrative_signal.market_id
        assert restored.bias == sample_narrative_signal.bias
        assert restored.confidence == sample_narrative_signal.confidence
        assert restored.source == sample_narrative_signal.source
        assert restored.from_fallback == sample_narrative_signal.from_fallback
        assert restored.summary == sample_narrative_signal.summary

    def test_from_redis_hash_fallback(self, sample_narrative_signal_fallback):
        h = sample_narrative_signal_fallback.to_redis_hash()
        restored = NarrativeSignal.from_redis_hash(h)
        assert restored.from_fallback is True
        assert restored.bias == BIAS_NEUTRAL
        assert restored.confidence == 0.0
        assert restored.source == SOURCE_FALLBACK

    def test_from_redis_hash_missing_summary(self):
        data = {
            "market_id": "m1",
            "bias": "YES",
            "confidence": "0.5",
            "timestamp": "1700000000.0",
            "source": "llm",
            "from_fallback": "False",
        }
        sig = NarrativeSignal.from_redis_hash(data)
        assert sig.summary == ""


class TestNarrativeSignalConstants:
    """Test constant definitions."""

    def test_valid_biases(self):
        assert VALID_BIASES == {"YES", "NO", "NEUTRAL"}

    def test_valid_sources(self):
        assert VALID_SOURCES == {"llm", "semantic", "fallback"}

    def test_default_fusion_weight_zero(self, default_config):
        """AC-02: default fusion weight is 0."""
        assert default_config.narrative_agent.default_fusion_weight == 0.0
