#!/usr/bin/env python3
"""Run the paper->live cutover preflight (Story 244) — READ ONLY.

Reports whether the documented live-cutover checklist is satisfied. It NEVER flips
executor.paper_mode and NEVER places an order. Exit code 0 = cleared, 1 = blocked.

Usage:
    PYTHONPATH=src python scripts/live_cutover_preflight.py
    PYTHONPATH=src python scripts/live_cutover_preflight.py --json
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from config.loader import load_config
from learner.live_cutover import evaluate_live_cutover_preflight
from redis_layer.client import RedisClient
from redis_layer.operations import RedisOperations
from storage.database import DatabaseManager


def _run() -> int:
    parser = argparse.ArgumentParser(description="Live-cutover preflight (read-only)")
    parser.add_argument("--json", action="store_true", help="emit machine-readable JSON only")
    args = parser.parse_args()

    config = load_config()
    redis_client = RedisClient(config.redis)
    redis_client.connect()
    storage_db: DatabaseManager | None = None
    try:
        storage_db = DatabaseManager(config.storage.sqlite_path)
        storage_db.initialize()
    except Exception:
        storage_db = None

    try:
        preflight = evaluate_live_cutover_preflight(
            RedisOperations(redis_client), config, storage_db, now=time.time()
        )
    finally:
        redis_client.disconnect()

    if args.json:
        print(json.dumps(preflight.to_dict(), indent=2, sort_keys=True))
    else:
        _print_human(preflight)
    return 0 if preflight.cleared else 1


def _print_human(preflight) -> None:
    verdict = "CLEARED" if preflight.cleared else "BLOCKED"
    print(f"Live-cutover preflight: {verdict}")
    for check in preflight.checks:
        mark = "PASS" if check.passed else ("FAIL" if check.required else "info")
        print(f"  [{mark}] {check.name}: {check.detail}")
    if preflight.blockers:
        print("Blockers:", ", ".join(preflight.blockers))
    if not preflight.cleared:
        print("\nLive cutover is NOT permitted until all blockers clear. paper_mode stays true.")


if __name__ == "__main__":
    sys.exit(_run())
