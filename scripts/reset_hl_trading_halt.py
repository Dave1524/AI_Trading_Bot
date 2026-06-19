#!/usr/bin/env python3
"""Clear every HL trading-halt latch in Redis.

Deactivates the kill switch, resets circuit-breaker counters, and clears the
session-drawdown pause (hl:executor:paused — the "Session paused (drawdown
limit)" banner) plus its baseline so trading can resume without waiting for the
00:00-UTC TTL or wiping trade history. Shares risk.hl_halt_reset with the
/hl/reset-halt dashboard route to avoid drift.

Usage (from project root):
  .venv/bin/python scripts/reset_hl_trading_halt.py
"""

import sys

import redis

sys.path.insert(0, "src")

from config.loader import load_config
from redis_layer.client import RedisClient
from redis_layer.operations import RedisOperations
from risk.hl_halt_reset import reset_hl_trading_halt


def main() -> None:
    config = load_config()
    client = RedisClient(config.redis)
    try:
        client.connect()
    except (redis.ConnectionError, redis.TimeoutError) as exc:
        print(f"Redis unreachable ({exc}); nothing to reset.", file=sys.stderr)
        sys.exit(1)
    ops = RedisOperations(client)
    try:
        reset_hl_trading_halt(ops)
        print(
            "HL kill switch, circuit breaker, and session-drawdown pause reset."
        )
    finally:
        client.disconnect()


if __name__ == "__main__":
    main()
