#!/usr/bin/env python3
"""SPEC-008 FR-07: Hardware benchmark — report latencies per component.

Usage:
  PYTHONPATH=src python scripts/benchmark_latency.py

Expected latencies (SPEC-000):
  - Redis ping: < 5ms
  - TA cycle: < 100ms
  - Risk cycle: < 50ms
  - Executor cycle: < 500ms (critical path budget)
"""

import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from config.loader import load_config
from redis_layer.client import RedisClient


def _ms(took: float) -> float:
    return took * 1000


def main() -> None:
    config = load_config()
    client = RedisClient(config.redis)
    client.connect()
    results: list[tuple[str, float]] = []

    # Redis ping
    t0 = time.perf_counter()
    client.ping()
    took = _ms(time.perf_counter() - t0)
    results.append(("Redis ping", took))

    # Placeholder for agent cycles (would need agents running; skip in script)
    # TA, Risk, Executor latencies are validated in e2e tests

    client.disconnect()

    print("PolyScalper Latency Benchmark")
    print("-" * 40)
    for name, ms_val in results:
        print(f"  {name}: {ms_val:.2f} ms")
    print("-" * 40)
    print("Expected: Redis ping < 5ms (SPEC-000)")


if __name__ == "__main__":
    main()
