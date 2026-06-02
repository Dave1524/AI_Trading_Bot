"""Unit tests for MarketContextReader — per-market TA/narrative/calibration reads.

Mirrors the test_executor_paper_settlement.py pattern: the `redis_ops` fixture from
conftest.py backs a real reader; per-market Redis state is seeded directly. Covers the
swallow-and-return-None error handling the reader inherited from ExecutorAgent.
"""

from __future__ import annotations

import json

import pytest

from contracts import (
    BIAS_NEUTRAL,
    BIAS_NO,
    BIAS_YES,
    InvalidationRules,
    LiquiditySnapshot,
    MarketState,
    NarrativeSignal,
    OrderIntent,
    StrategySignal,
)
from executor.market_context_reader import (
    MarketContext,
    MarketContextReader,
    narrative_bias_value,
)
from redis_layer.keys import market_liquidity, signal_narrative, signal_ta


def _ta_signal(
    *,
    setup_id: str = "wyckoff_spring",
    direction: str = "YES",
    probability: float = 0.65,
    confidence: float = 0.70,
) -> StrategySignal:
    return StrategySignal(
        market_state=MarketState.RANGE,
        setup_id=setup_id,
        direction=direction,
        probability=probability,
        confidence=confidence,
        expected_edge_bps=300.0,
        expected_cost_bps=50.0,
        ev_after_costs_bps=250.0,
        expected_fill_prob=0.85,
        time_horizon_sec=300,
        invalidations=InvalidationRules(price_below=0.45, price_above=0.75, time_expiry_sec=600),
        order_intent=OrderIntent.MAKER_LIMIT,
        tags=["wyckoff_spring"],
    )


def _narrative_signal(*, bias: str = BIAS_YES, confidence: float = 0.72) -> NarrativeSignal:
    return NarrativeSignal(
        market_id="m1",
        bias=bias,
        confidence=confidence,
        timestamp=1_700_000_000.0,
        source="llm",
        from_fallback=False,
        summary="",
    )


def _seed_ta(redis_ops, market_id: str, signal: StrategySignal, *, calibration_bucket=None) -> None:
    h = signal.to_redis_hash()
    if calibration_bucket is not None:
        h["calibration_bucket"] = str(calibration_bucket)
    redis_ops.hash_set(signal_ta(market_id), h)


class TestReadTaSignal:
    def test_returns_signal_when_present(self, redis_ops):
        _seed_ta(redis_ops, "m1", _ta_signal(setup_id="bos_retest"))
        sig = MarketContextReader(redis_ops).read_ta_signal("m1")
        assert sig is not None
        assert sig.setup_id == "bos_retest"
        assert sig.direction == "YES"

    def test_returns_none_when_key_missing(self, redis_ops):
        assert MarketContextReader(redis_ops).read_ta_signal("absent") is None

    def test_returns_none_when_probability_field_absent(self, redis_ops):
        # Hash exists but lacks the required 'probability' guard field — treated as no signal.
        redis_ops.hash_set(signal_ta("m1"), {"direction": "YES"})
        assert MarketContextReader(redis_ops).read_ta_signal("m1") is None

    def test_returns_none_when_hash_malformed(self, redis_ops):
        # 'probability' present (passes the guard) but other required fields missing —
        # StrategySignal.from_redis_hash raises KeyError, swallowed to None.
        redis_ops.hash_set(signal_ta("m1"), {"probability": "0.6"})
        assert MarketContextReader(redis_ops).read_ta_signal("m1") is None


class TestReadNarrativeSignal:
    def test_returns_signal_when_present(self, redis_ops):
        redis_ops.hash_set(signal_narrative("m1"), _narrative_signal(bias=BIAS_YES).to_redis_hash())
        sig = MarketContextReader(redis_ops).read_narrative_signal("m1")
        assert sig is not None
        assert sig.bias == BIAS_YES
        assert sig.confidence == 0.72

    def test_returns_none_when_key_missing(self, redis_ops):
        assert MarketContextReader(redis_ops).read_narrative_signal("absent") is None

    def test_returns_none_when_bias_field_absent(self, redis_ops):
        redis_ops.hash_set(signal_narrative("m1"), {"confidence": "0.5"})
        assert MarketContextReader(redis_ops).read_narrative_signal("m1") is None

    def test_returns_none_when_hash_malformed(self, redis_ops):
        # 'bias' present but the rest of the contract fields are missing — KeyError -> None.
        redis_ops.hash_set(signal_narrative("m1"), {"bias": "YES"})
        assert MarketContextReader(redis_ops).read_narrative_signal("m1") is None


class TestReadCalibrationBucket:
    def test_returns_bucket_when_present(self, redis_ops):
        _seed_ta(redis_ops, "m1", _ta_signal(), calibration_bucket=4)
        assert MarketContextReader(redis_ops).read_calibration_bucket("m1") == 4

    def test_returns_none_when_field_absent(self, redis_ops):
        _seed_ta(redis_ops, "m1", _ta_signal())  # no calibration_bucket field
        assert MarketContextReader(redis_ops).read_calibration_bucket("m1") is None

    def test_returns_none_when_key_missing(self, redis_ops):
        assert MarketContextReader(redis_ops).read_calibration_bucket("absent") is None

    def test_returns_none_when_value_not_int(self, redis_ops):
        # Unparseable bucket — int("abc") raises, swallowed to None.
        redis_ops.hash_set(signal_ta("m1"), {"probability": "0.6", "calibration_bucket": "abc"})
        assert MarketContextReader(redis_ops).read_calibration_bucket("m1") is None


class TestCollect:
    def test_bundles_all_three_reads(self, redis_ops):
        _seed_ta(redis_ops, "m1", _ta_signal(setup_id="upthrust"), calibration_bucket=2)
        redis_ops.hash_set(
            signal_narrative("m1"), _narrative_signal(bias=BIAS_NO, confidence=0.6).to_redis_hash()
        )

        ctx = MarketContextReader(redis_ops).collect("m1")

        assert isinstance(ctx, MarketContext)
        assert ctx.ta_signal is not None and ctx.ta_signal.setup_id == "upthrust"
        assert ctx.narrative_signal is not None and ctx.narrative_signal.bias == BIAS_NO
        assert ctx.calibration_bucket == 2

    def test_all_none_when_nothing_seeded(self, redis_ops):
        ctx = MarketContextReader(redis_ops).collect("empty")
        # liquidity defaults to None, so a fully-empty market still equals the all-None bundle.
        assert ctx == MarketContext(ta_signal=None, narrative_signal=None, calibration_bucket=None)


def _liquidity_snapshot(*, available_liquidity_usd: float = 12_000.0, mid_price: float = 0.55) -> LiquiditySnapshot:
    return LiquiditySnapshot(
        mid_price=mid_price,
        available_liquidity_usd=available_liquidity_usd,
        depth_bps=50.0,
        imbalance=0.6,
    )


def _seed_liquidity(redis_ops, market_id: str, snapshot: LiquiditySnapshot) -> None:
    redis_ops.string_set(market_liquidity(market_id), json.dumps(snapshot.to_dict()))


class TestReadLiquidity:
    def test_returns_snapshot_when_present(self, redis_ops):
        _seed_liquidity(redis_ops, "m1", _liquidity_snapshot(available_liquidity_usd=12_000.0))
        snap = MarketContextReader(redis_ops).read_liquidity("m1")
        assert snap is not None
        assert snap.available_liquidity_usd == 12_000.0
        assert snap.mid_price == 0.55

    def test_returns_none_when_key_missing(self, redis_ops):
        assert MarketContextReader(redis_ops).read_liquidity("absent") is None

    def test_returns_none_when_json_malformed(self, redis_ops):
        redis_ops.string_set(market_liquidity("m1"), "{not valid json")
        assert MarketContextReader(redis_ops).read_liquidity("m1") is None

    def test_returns_none_when_fields_bad(self, redis_ops):
        # Valid JSON, but mid_price is non-numeric — from_dict's float() raises ValueError.
        redis_ops.string_set(
            market_liquidity("m1"),
            json.dumps({"mid_price": "abc", "available_liquidity_usd": 1.0, "depth_bps": 1.0, "imbalance": 0.5}),
        )
        assert MarketContextReader(redis_ops).read_liquidity("m1") is None

    def test_collect_populates_liquidity_from_snapshot(self, redis_ops):
        _seed_ta(redis_ops, "m1", _ta_signal())
        _seed_liquidity(redis_ops, "m1", _liquidity_snapshot(available_liquidity_usd=8_000.0))
        ctx = MarketContextReader(redis_ops).collect("m1")
        assert ctx.liquidity is not None
        assert ctx.liquidity.available_liquidity_usd == 8_000.0


class TestNarrativeBiasValue:
    def test_none_signal_returns_none(self):
        assert narrative_bias_value(None) is None

    @pytest.mark.parametrize(
        "bias, confidence, expected",
        [
            (BIAS_YES, 0.72, 0.72),
            (BIAS_NO, 0.60, -0.60),
            (BIAS_NEUTRAL, 0.50, 0.0),
        ],
    )
    def test_bias_maps_to_signed_confidence(self, bias, confidence, expected):
        assert narrative_bias_value(_narrative_signal(bias=bias, confidence=confidence)) == expected
