"""Per-market signal reads — extracted from ExecutorAgent's Redis read helpers.

Reads the TA signal, narrative signal, and calibration bucket for a single
market and bundles them into an immutable `MarketContext`. Behaviour mirrors the
original `_read_ta_signal` / `_read_narrative_signal` / `_read_calibration_bucket`
helpers exactly, including their swallow-and-return-None error handling.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass

from contracts import (
    BIAS_NEUTRAL,
    BIAS_NO,
    BIAS_YES,
    LiquiditySnapshot,
    NarrativeSignal,
    StrategySignal,
)
from redis_layer.keys import market_liquidity, signal_narrative, signal_ta
from redis_layer.operations import RedisOperations

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class MarketContext:
    """Per-market signal bundle assembled once and threaded through the pipeline."""

    ta_signal: StrategySignal | None
    narrative_signal: NarrativeSignal | None
    calibration_bucket: int | None
    liquidity: LiquiditySnapshot | None = None


def narrative_bias_value(narrative_signal: NarrativeSignal | None) -> float | None:
    """Map a narrative bias to a signed confidence for trade-context storage."""
    if narrative_signal is None:
        return None
    bias = narrative_signal.bias
    confidence = narrative_signal.confidence
    if bias == BIAS_YES:
        return confidence
    if bias == BIAS_NO:
        return -confidence
    if bias == BIAS_NEUTRAL:
        return 0.0
    return None


def narrative_decision_id(
    market_id: str, narrative_signal: NarrativeSignal | None
) -> str | None:
    """Reconstruct the narrative LLM decision_id from the signal's timestamp.

    Byte-equal to the id ``analyze_sentiment`` minted from the same
    ``signal.timestamp`` (Story 227). Returns ``None`` when there is no signal.
    Pure — no Redis. NOT derived from ``entry_time`` (narrative runs on its own
    30s loop; an entry-time-derived id would never match the call record).
    """
    if narrative_signal is None:
        return None
    return f"narrative:{market_id}:{int(narrative_signal.timestamp * 1000)}"


class MarketContextReader:
    """Reads per-market TA/narrative/calibration data from Redis."""

    def __init__(self, redis_ops: RedisOperations) -> None:
        self._redis_ops = redis_ops

    def collect(self, market_id: str) -> MarketContext:
        return MarketContext(
            ta_signal=self.read_ta_signal(market_id),
            narrative_signal=self.read_narrative_signal(market_id),
            calibration_bucket=self.read_calibration_bucket(market_id),
            liquidity=self.read_liquidity(market_id),
        )

    def read_ta_signal(self, market_id: str) -> StrategySignal | None:
        try:
            data = self._redis_ops.hash_get(signal_ta(market_id))
            if not data or "probability" not in data:
                return None
            return StrategySignal.from_redis_hash(data)
        except (KeyError, ValueError, TypeError) as e:
            logger.debug("[Executor] Invalid TA signal %s: %s", market_id, e)
            return None

    def read_narrative_signal(self, market_id: str) -> NarrativeSignal | None:
        try:
            data = self._redis_ops.hash_get(signal_narrative(market_id))
            if not data or "bias" not in data:
                return None
            return NarrativeSignal.from_redis_hash(data)
        except (KeyError, ValueError, TypeError):
            return None

    def read_calibration_bucket(self, market_id: str) -> int | None:
        try:
            ta_raw = self._redis_ops.hash_get(signal_ta(market_id))
            if ta_raw and "calibration_bucket" in ta_raw:
                return int(ta_raw["calibration_bucket"])
        except Exception:
            return None
        return None

    def read_liquidity(self, market_id: str) -> LiquiditySnapshot | None:
        # A missing key stays None (the guard is lenient on None); never defaults to a
        # zero-liquidity snapshot — only the risk agent does that.
        try:
            raw = self._redis_ops.string_get(market_liquidity(market_id))
            if not raw:
                return None
            return LiquiditySnapshot.from_dict(json.loads(raw))
        except (json.JSONDecodeError, KeyError, TypeError, ValueError):
            return None
