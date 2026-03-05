#!/usr/bin/env python3
"""Reset risk agent state for paper trades.

Deletes all trade:log:* keys from Redis so the risk agent sees no recent trades.
This clears drawdown, daily loss, and consecutive-loss circuit breakers.

Use when paper trades were executed with buggy software and you want to resume
trading without the circuit breaker blocking.

Usage (from project root):
  python scripts/reset_paper_risk.py --yes
  REDIS_URL=redis://redis:6379/0 python scripts/reset_paper_risk.py --yes  # Docker Redis
"""

import argparse
import sys

sys.path.insert(0, "src")

from config.loader import load_config
from redis_layer.client import RedisClient
from redis_layer.operations import RedisOperations

TRADE_LOG_PATTERN = "trade:log:*"


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Reset risk agent by clearing trade:log:* keys from Redis"
    )
    parser.add_argument(
        "--yes",
        action="store_true",
        help="Actually delete keys (default: dry-run)",
    )
    args = parser.parse_args()

    config = load_config()
    client = RedisClient(config.redis)
    client.connect()
    ops = RedisOperations(client)

    try:
        keys = ops.keys_scan(TRADE_LOG_PATTERN, count=10_000, page_size=500)
        n = len(keys)
        if n == 0:
            print("No trade:log:* keys found. Risk state is already clear.")
            return

        if not args.yes:
            print(f"Would delete {n} trade:log:* key(s). Run with --yes to proceed.")
            return

        for key in keys:
            ops.delete(key)
        print(f"Deleted {n} trade:log:* key(s). Risk agent will approve on next cycle.")
    finally:
        client.disconnect()


if __name__ == "__main__":
    main()
