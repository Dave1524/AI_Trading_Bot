#!/usr/bin/env python3
"""Clear HL kill switch and circuit breaker state in Redis.

When the circuit breaker trips, the executor sets hl:kill_switch=1; the CB hash
keeps tripped_at/trip_reason until cooldown or an explicit reset. This script
deactivates the kill switch and resets CB counters so trading can resume
without waiting or wiping trade history.

Usage (from project root):
  .venv/bin/python scripts/reset_hl_trading_halt.py
"""

import sys

import redis

sys.path.insert(0, "src")

from config.loader import load_config
from redis_layer.client import RedisClient
from redis_layer.operations import RedisOperations
from risk.hl_circuit_breakers import HLCircuitBreaker
from risk.hl_default_risk_config import DEFAULT_HL_RISK_CONFIG
from risk.hl_kill_switch import HLKillSwitch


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
        HLKillSwitch(ops).deactivate()
        HLCircuitBreaker(ops, DEFAULT_HL_RISK_CONFIG).reset()
        print("HL kill switch deactivated and circuit breaker state reset.")
    finally:
        client.disconnect()


if __name__ == "__main__":
    main()
