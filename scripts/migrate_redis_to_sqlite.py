#!/usr/bin/env python3
"""Standalone migration script: Redis trade logs → SQLite.

Idempotent: safe to re-run.

Usage:
  python scripts/migrate_redis_to_sqlite.py
  python scripts/migrate_redis_to_sqlite.py --dry-run
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from config.loader import load_config
from redis_layer.client import RedisClient
from redis_layer.operations import RedisOperations
from storage.database import DatabaseManager
from storage.migration import migrate_redis_trades_to_sqlite


def main() -> None:
    dry_run = "--dry-run" in sys.argv

    config = load_config()
    redis_client = RedisClient(config.redis)
    redis_client.connect()

    db = DatabaseManager(config.storage.sqlite_path)
    db.initialize()

    try:
        redis_ops = RedisOperations(redis_client)
        count = migrate_redis_trades_to_sqlite(redis_ops, db, dry_run=dry_run)
        action = "would migrate" if dry_run else "migrated"
        print(f"Done: {action} {count} trades")
    finally:
        redis_client.disconnect()
        db.close()


if __name__ == "__main__":
    main()
