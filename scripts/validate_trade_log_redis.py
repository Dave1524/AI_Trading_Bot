#!/usr/bin/env python3
"""Validate that Redis has trade:log keys and the API can read them.

Run from project root with the same env as the dashboard API (e.g. REDIS_URL for Docker).
  REDIS_URL=redis://redis:6379/0 python scripts/validate_trade_log_redis.py
  # or from host if Redis is on localhost:
  python scripts/validate_trade_log_redis.py
"""

import sys
import time

sys.path.insert(0, "src")

from config.loader import load_config
from redis_layer.client import RedisClient
from redis_layer.operations import RedisOperations
from risk.trade_log_reader import get_trade_log_entries_since


def main() -> None:
    config = load_config()
    client = RedisClient(config.redis)
    client.connect()
    try:
        ops = RedisOperations(client)
        # Raw key count
        keys = ops.keys_scan("trade:log:*", count=1000, page_size=100)
        print(f"Redis keys matching trade:log:*: {len(keys)}")
        if keys:
            print(f"  Sample key: {keys[0]}")
            # Show raw hash for first key (debug parsing)
            h = ops.hash_get(keys[0])
            print(f"  Sample hash keys: {list(h.keys())}")
        # Same logic as API fallback: 30-day window
        since = time.time() - (86400 * 30)
        entries = get_trade_log_entries_since(ops, since, max_keys=500)
        print(f"Entries from get_trade_log_entries_since (last 30d): {len(entries)}")
        if entries:
            tid, log = entries[-1]
            print(f"  Newest: trade_id={tid[:50]}... outcome={log.outcome.value} pnl_pct={log.pnl_pct}")
        else:
            print("  If keys exist but entries=0, check timestamp_placed or parsing.")
        print("\nNext: curl http://localhost:8000/api/trade-log/diagnostics")
        print("      curl http://localhost:8000/api/trade-log")
    finally:
        client.disconnect()


if __name__ == "__main__":
    main()
