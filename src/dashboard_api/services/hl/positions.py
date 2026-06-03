"""HL authoritative open-position read.

The terminal position card must reflect the executor's published open-position
state (``hl:executor:positions``, written by ``HLExecutorAgent`` and consumed by
``HLRiskAgent``) — not the most recent trade-log fill. When the executor is flat it
publishes ``"{}"``, so the card shows no position instead of a phantom derived from
old fills.
"""

from __future__ import annotations

from typing import Any

from dashboard_api.services.hl._safe import safe_json
from redis_layer.keys import hl_executor_positions
from redis_layer.operations import RedisOperations


def load_open_position(
    ops: RedisOperations | None, symbol: str
) -> dict[str, Any] | None:
    """The executor's open position for ``symbol``, or None when flat / unavailable."""
    if ops is None:
        return None
    record = safe_json(ops.string_get(hl_executor_positions())).get(symbol)
    return record if isinstance(record, dict) else None
