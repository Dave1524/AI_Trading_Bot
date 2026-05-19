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

sys.path.insert(0, "src")

from config.loader import load_config
from redis_layer.client import RedisClient
from redis_layer.operations import RedisOperations
from risk.hl_circuit_breakers import HLCircuitBreaker
from risk.hl_kill_switch import HLKillSwitch

# Must match run_hl.py / executor risk dict shape (only used for CB thresholds on future trips).
_DEFAULT_RISK_CONFIG = {
    "daily_loss_cap_pct": 0.03,
    "max_position_pct": 0.05,
    "max_total_exposure_pct": 0.20,
    "cooldown_sec": 300,
    "max_consecutive_rejects": 5,
    "max_slippage_breaches_in_window": 3,
    "slippage_window": 10,
    "max_ws_disconnects_in_window": 3,
    "ws_disconnect_window_sec": 60,
    "risk_pct": 0.01,
    "k_atr": 2.0,
}


def main() -> None:
    config = load_config()
    client = RedisClient(config.redis)
    client.connect()
    ops = RedisOperations(client)
    try:
        HLKillSwitch(ops).deactivate()
        HLCircuitBreaker(ops, _DEFAULT_RISK_CONFIG).reset()
        print("HL kill switch deactivated and circuit breaker state reset.")
    finally:
        client.disconnect()


if __name__ == "__main__":
    main()
