"""One-time idempotent Redis -> SQLite migration for existing trade logs."""

import logging
import time

from contracts import TradeLog
from redis_layer.operations import RedisOperations
from .database import DatabaseManager
from . import trade_repo

logger = logging.getLogger(__name__)


def migrate_redis_trades_to_sqlite(
    redis_ops: RedisOperations,
    db: DatabaseManager,
    dry_run: bool = False,
) -> int:
    """Migrate trade:log:* keys from Redis to SQLite trades table.

    Idempotent: uses INSERT OR IGNORE so re-running is safe.
    Returns the number of trades migrated.
    """
    migrated = 0
    keys = redis_ops.keys_scan("trade:log:*", count=10000)

    for key in keys:
        try:
            data = redis_ops.hash_get(key)
            if not data or "market_id" not in data:
                continue

            trade_id = key.replace("trade:log:", "", 1)
            log = TradeLog.from_redis_hash(data)

            if not dry_run:
                trade_repo.insert_trade(db, trade_id, log, simulated=True)
            migrated += 1

        except Exception as e:
            logger.warning("Migration: failed to migrate %s: %s", key, e)
            continue

    logger.info("Migration complete: %d trades migrated (dry_run=%s)", migrated, dry_run)
    return migrated
