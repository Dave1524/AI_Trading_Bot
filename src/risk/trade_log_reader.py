"""Read trade logs from Redis for Risk (SPEC-003)."""

import logging
import time

from contracts import TradeLog
from redis_layer.operations import RedisOperations

logger = logging.getLogger(__name__)

TRADE_LOG_PATTERN = "trade:log:*"


def get_trade_logs_since(
    redis_ops: RedisOperations,
    since_ts: float,
    max_keys: int = 100,
) -> list[TradeLog]:
    """Scan trade:log:* keys, fetch Hashes, filter by timestamp_placed >= since_ts.

    Used for 24h window (daily/drawdown) and 15 min window (consecutive loss).
    Bounded by max_keys to stay within 50ms latency budget.
    """
    keys = redis_ops.keys_scan(TRADE_LOG_PATTERN, count=max_keys, page_size=100)
    logs: list[TradeLog] = []
    for key in keys:
        try:
            data = redis_ops.hash_get(key)
            if not data or "timestamp_placed" not in data:
                continue
            ts = float(data["timestamp_placed"])
            if ts >= since_ts:
                log = TradeLog.from_redis_hash(data)
                logs.append(log)
        except (KeyError, ValueError, TypeError) as e:
            logger.warning("Skip invalid trade log %s: %s", key, e)
    # Sort by timestamp ascending (oldest first) for consecutive loss (newest last)
    logs.sort(key=lambda t: t.timestamp_placed)
    return logs
