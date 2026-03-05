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
            continue
    # Sort by timestamp ascending (oldest first) for consecutive loss (newest last)
    logs.sort(key=lambda t: t.timestamp_placed)
    return logs


def get_trade_log_entries_since(
    redis_ops: RedisOperations,
    since_ts: float,
    max_keys: int = 100,
) -> list[tuple[str, TradeLog]]:
    """Scan trade:log:* keys, return (trade_id, TradeLog) for timestamp_placed >= since_ts.

    Used by dashboard API to show Redis-only trades when SQLite is empty (e.g. executor
    started without storage_db). Keys sorted by timestamp ascending.
    Accepts timestamp_placed in Redis as seconds or milliseconds.
    """
    keys = redis_ops.keys_scan(TRADE_LOG_PATTERN, count=max_keys, page_size=100)
    entries: list[tuple[str, TradeLog]] = []
    for key in keys:
        try:
            trade_id = key.replace("trade:log:", "", 1)
            data = redis_ops.hash_get(key)
            if not data or "timestamp_placed" not in data:
                continue
            ts = float(data["timestamp_placed"])
            # Accept both seconds and milliseconds (e.g. 1772110705.95 or 1772110705950)
            ts_sec = ts / 1000.0 if ts > 1e12 else ts
            if ts_sec >= since_ts:
                log = TradeLog.from_redis_hash(data)
                if ts > 1e12:
                    # Normalize for sort/display: use seconds
                    log = TradeLog(
                        market_id=log.market_id,
                        direction=log.direction,
                        size=log.size,
                        outcome=log.outcome,
                        pnl_pct=log.pnl_pct,
                        timestamp_placed=ts_sec,
                        expected_cost_bps=log.expected_cost_bps,
                        realized_cost_bps=log.realized_cost_bps,
                        order_intent=log.order_intent,
                        filled=log.filled,
                        timestamp_fill=log.timestamp_fill,
                        setup_id=log.setup_id,
                        exit_reason_code=log.exit_reason_code,
                        gas_usd=log.gas_usd,
                        llm_usd=log.llm_usd,
                        market_slug=log.market_slug,
                    )
                entries.append((trade_id, log))
        except (KeyError, ValueError, TypeError) as e:
            logger.warning("Skip invalid trade log %s: %s", key, e)
            continue
    entries.sort(key=lambda e: e[1].timestamp_placed)
    return entries
