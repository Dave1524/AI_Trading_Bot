#!/usr/bin/env python3
"""Rollback learner weights to the pre-update profile for an audited update.

Usage:
    PYTHONPATH=src python scripts/rollback_learner_weights.py --update-id lw_...
    PYTHONPATH=src python scripts/rollback_learner_weights.py --row-id 123
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Any

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from config.loader import load_config
from contracts import LearnerWeights
from learner.provenance import (
    SQLITE_INSERT,
    build_weight_update_provenance,
    sqlite_insert_values,
)
from redis_layer.client import RedisClient
from redis_layer.keys import (
    learner_weights_current,
    learner_weights_current_regime,
    learner_weights_history,
)
from redis_layer.operations import RedisOperations
from storage.database import DatabaseManager


def _weights_from_json(raw: str | None) -> dict[str, str]:
    if not raw:
        return {}
    data = json.loads(raw)
    return {
        "ta": str(data.get("ta", "1.0")),
        "narrative": str(data.get("narrative", "0.0")),
        "learner": str(data.get("learner", "0.0")),
    }


def _weights_obj(data: dict[str, str]) -> LearnerWeights:
    return LearnerWeights.from_redis_hash(data)


def _find_sqlite_payload(
    storage_db: DatabaseManager | None,
    *,
    update_id: str | None,
    row_id: int | None,
) -> dict[str, Any] | None:
    if storage_db is None:
        return None
    if update_id:
        row = storage_db.execute(
            "SELECT * FROM learner_weight_history WHERE update_id = ? ORDER BY id DESC LIMIT 1",
            (update_id,),
        ).fetchone()
    elif row_id is not None:
        row = storage_db.execute(
            "SELECT * FROM learner_weight_history WHERE id = ?",
            (row_id,),
        ).fetchone()
    else:
        raise ValueError("update_id or row_id is required")
    return dict(row) if row else None


def _find_redis_payload(
    redis_ops: RedisOperations,
    *,
    update_id: str | None,
    row_id: int | None,
) -> dict[str, Any] | None:
    if row_id is not None and update_id is None:
        return None
    for raw in reversed(redis_ops.list_range(learner_weights_history(), 0, -1)):
        try:
            data = json.loads(raw)
        except (json.JSONDecodeError, TypeError):
            continue
        if update_id and data.get("update_id") == update_id:
            return data
    return None


def _current_weights(redis_ops: RedisOperations, regime: str | None) -> LearnerWeights:
    key = learner_weights_current_regime(regime) if regime else learner_weights_current()
    data = redis_ops.hash_get(key) or redis_ops.hash_get(learner_weights_current())
    return LearnerWeights.from_redis_hash(data or {})


def _target_weights(payload: dict[str, Any]) -> LearnerWeights:
    target = _weights_from_json(payload.get("previous_weights_json"))
    if not target:
        target = _weights_from_json(
            payload.get("new_weights_json") or payload.get("weights_json")
        )
    if not target:
        raise ValueError("selected history entry has no restorable weights")
    return _weights_obj(target)


def rollback_learner_weights(
    *,
    redis_ops: RedisOperations,
    storage_db: DatabaseManager | None = None,
    update_id: str | None = None,
    row_id: int | None = None,
) -> dict[str, Any]:
    payload = _find_sqlite_payload(storage_db, update_id=update_id, row_id=row_id)
    if payload is None:
        payload = _find_redis_payload(redis_ops, update_id=update_id, row_id=row_id)
    if payload is None:
        raise ValueError("learner weight history entry not found")

    regime = payload.get("regime")
    target = _target_weights(payload)
    previous_current = _current_weights(redis_ops, regime)

    if regime:
        redis_ops.hash_set(learner_weights_current_regime(regime), target.to_redis_hash())
    redis_ops.hash_set(learner_weights_current(), target.to_redis_hash())

    rollback_payload = build_weight_update_provenance(
        previous_weights=previous_current,
        new_weights=target,
        trade_entries=[],
        config=load_config(),
        regime=regime,
        trigger="rollback",
        extra={
            "rollback_target_update_id": payload.get("update_id") or update_id,
            "rollback_target_row_id": payload.get("id") or row_id,
        },
    )
    redis_ops.list_push(learner_weights_history(), json.dumps(rollback_payload))
    redis_ops.list_trim(learner_weights_history(), -100, -1)
    if storage_db is not None:
        storage_db.execute(SQLITE_INSERT, sqlite_insert_values(rollback_payload))
        storage_db.commit()
    return rollback_payload


def _main() -> None:
    parser = argparse.ArgumentParser(description="Rollback learner weights")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--update-id")
    group.add_argument("--row-id", type=int)
    args = parser.parse_args()

    config = load_config()
    redis_client = RedisClient(config.redis)
    redis_client.connect()
    storage_db = DatabaseManager(config.storage.sqlite_path)
    storage_db.initialize()
    try:
        payload = rollback_learner_weights(
            redis_ops=RedisOperations(redis_client),
            storage_db=storage_db,
            update_id=args.update_id,
            row_id=args.row_id,
        )
    finally:
        redis_client.disconnect()
    print(json.dumps(payload, indent=2, sort_keys=True))


if __name__ == "__main__":
    _main()
