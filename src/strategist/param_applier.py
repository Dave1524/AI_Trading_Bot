"""Apply validated strategist decisions to Redis overrides + SQLite audit trail."""

import json
import logging
import time

from redis_layer.keys import strategist_overrides
from redis_layer.operations import RedisOperations
from .decision_parser import StrategistDecision

logger = logging.getLogger(__name__)


def apply_decisions(
    decisions: list[StrategistDecision],
    redis_ops: RedisOperations,
    storage_db=None,
) -> int:
    """Write validated changes to Redis strategist:overrides and SQLite audit trail.

    Other agents read strategist:overrides at cycle start and merge into their config.

    Returns number of changes applied.
    """
    if not decisions:
        return 0

    # Read current overrides
    try:
        raw = redis_ops.string_get(strategist_overrides())
        current = json.loads(raw) if raw else {}
    except Exception:
        current = {}

    applied = 0
    for d in decisions:
        current[d.parameter_path] = d.new_value
        applied += 1

        # SQLite audit trail
        if storage_db is not None:
            try:
                from storage.strategist_repo import insert_parameter_snapshot
                insert_parameter_snapshot(
                    storage_db,
                    source="strategist",
                    parameter_path=d.parameter_path,
                    old_value=d.old_value,
                    new_value=d.new_value,
                    reason=d.reason,
                )
            except Exception as e:
                logger.warning("Strategist: SQLite audit write failed: %s", e)

    # Write back to Redis
    try:
        redis_ops.string_set(strategist_overrides(), json.dumps(current))
    except Exception as e:
        logger.error("Strategist: failed to write overrides to Redis: %s", e)
        return 0

    logger.info("Strategist: applied %d parameter changes", applied)
    return applied
