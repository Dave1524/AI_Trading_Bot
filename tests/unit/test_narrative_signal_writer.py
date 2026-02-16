"""Unit tests for narrative signal writer (SPEC-005 FR-03)."""

import pytest

from contracts.narrative_signal import (
    NarrativeSignal,
    BIAS_YES,
    BIAS_NEUTRAL,
    SOURCE_LLM,
    SOURCE_FALLBACK,
)
from narrative.signal_writer import write_narrative_signal, read_narrative_signal
from redis_layer.keys import signal_narrative


class TestWriteNarrativeSignal:
    """Test writing NarrativeSignal to Redis."""

    def test_write_and_read_round_trip(self, redis_ops, sample_narrative_signal):
        result = write_narrative_signal(redis_ops, sample_narrative_signal, ttl_sec=60)
        assert result is True

        restored = read_narrative_signal(redis_ops, sample_narrative_signal.market_id)
        assert restored is not None
        assert restored.market_id == sample_narrative_signal.market_id
        assert restored.bias == sample_narrative_signal.bias
        assert restored.confidence == sample_narrative_signal.confidence
        assert restored.source == sample_narrative_signal.source

    def test_write_sets_correct_redis_key(self, redis_ops, fake_redis, sample_narrative_signal):
        write_narrative_signal(redis_ops, sample_narrative_signal)
        key = signal_narrative(sample_narrative_signal.market_id)
        assert fake_redis.exists(key)

    def test_write_sets_ttl(self, redis_ops, fake_redis, sample_narrative_signal):
        write_narrative_signal(redis_ops, sample_narrative_signal, ttl_sec=60)
        key = signal_narrative(sample_narrative_signal.market_id)
        ttl = fake_redis.ttl(key)
        assert 0 < ttl <= 60

    def test_write_hash_fields(self, redis_ops, fake_redis, sample_narrative_signal):
        write_narrative_signal(redis_ops, sample_narrative_signal)
        key = signal_narrative(sample_narrative_signal.market_id)
        data = fake_redis.hgetall(key)
        assert data["bias"] == "YES"
        assert data["confidence"] == "0.72"
        assert data["source"] == "llm"

    def test_write_fallback_signal(self, redis_ops, sample_narrative_signal_fallback):
        result = write_narrative_signal(redis_ops, sample_narrative_signal_fallback)
        assert result is True

        restored = read_narrative_signal(redis_ops, sample_narrative_signal_fallback.market_id)
        assert restored.from_fallback is True
        assert restored.bias == BIAS_NEUTRAL

    def test_write_overwrites_previous(self, redis_ops):
        sig1 = NarrativeSignal(
            market_id="m1", bias=BIAS_YES, confidence=0.8,
            timestamp=1.0, source=SOURCE_LLM, from_fallback=False,
        )
        sig2 = NarrativeSignal(
            market_id="m1", bias=BIAS_NEUTRAL, confidence=0.0,
            timestamp=2.0, source=SOURCE_FALLBACK, from_fallback=True,
        )
        write_narrative_signal(redis_ops, sig1)
        write_narrative_signal(redis_ops, sig2)

        restored = read_narrative_signal(redis_ops, "m1")
        assert restored.bias == BIAS_NEUTRAL
        assert restored.timestamp == 2.0


class TestReadNarrativeSignal:
    """Test reading NarrativeSignal from Redis."""

    def test_read_nonexistent_returns_none(self, redis_ops):
        result = read_narrative_signal(redis_ops, "nonexistent_market")
        assert result is None

    def test_read_after_write(self, redis_ops, sample_narrative_signal):
        write_narrative_signal(redis_ops, sample_narrative_signal)
        restored = read_narrative_signal(redis_ops, sample_narrative_signal.market_id)
        assert restored is not None
        assert restored.bias == BIAS_YES
