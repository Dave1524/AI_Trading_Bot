"""Redis read/write for signal:narrative:{market_id} Hash (SPEC-005 FR-03)."""

import logging

from contracts.narrative_signal import NarrativeSignal
from redis_layer.keys import signal_narrative
from redis_layer.operations import RedisOperations

logger = logging.getLogger("polyscalper.narrative.signal_writer")


def write_narrative_signal(
    redis_ops: RedisOperations,
    signal: NarrativeSignal,
    ttl_sec: int = 90,
) -> bool:
    """Write NarrativeSignal to Redis Hash with TTL.

    Returns True on success, False on failure (no crash per edge case #3).
    """
    key = signal_narrative(signal.market_id)
    try:
        redis_ops.hash_set(key, signal.to_redis_hash())
        redis_ops.set_ttl(key, ttl_sec)
        logger.debug("Wrote narrative signal for %s: bias=%s", signal.market_id, signal.bias)
        return True
    except Exception as e:
        logger.error("Failed to write narrative signal for %s: %s", signal.market_id, e)
        return False


def read_narrative_signal(
    redis_ops: RedisOperations,
    market_id: str,
) -> NarrativeSignal | None:
    """Read NarrativeSignal from Redis Hash. Returns None if missing or expired."""
    key = signal_narrative(market_id)
    try:
        data = redis_ops.hash_get(key)
        if not data:
            return None
        return NarrativeSignal.from_redis_hash(data)
    except Exception as e:
        logger.error("Failed to read narrative signal for %s: %s", market_id, e)
        return None
