"""HL authoritative open-position read.

The terminal position card must reflect the executor's published open-position
state (``hl:executor:positions``, written by ``HLExecutorAgent`` and consumed by
``HLRiskAgent``) — not the most recent trade-log fill. When the executor is flat it
publishes ``"{}"``, so the card shows no position instead of a phantom derived from
old fills.
"""

from __future__ import annotations

from typing import Any

from dashboard_api.services.hl._safe import safe_float, safe_json
from redis_layer.keys import hl_executor_positions, hl_trade_log
from redis_layer.operations import RedisOperations


def load_open_position(
    ops: RedisOperations | None, symbol: str
) -> dict[str, Any] | None:
    """The executor's open position for ``symbol``, or None when flat / unavailable."""
    if ops is None:
        return None
    record = safe_json(ops.string_get(hl_executor_positions())).get(symbol)
    return record if isinstance(record, dict) else None


def load_all_open_positions(ops: RedisOperations | None) -> dict[str, dict[str, Any]]:
    """All executor-managed open positions from hl:executor:positions, keyed by symbol."""
    if ops is None:
        return {}
    raw = safe_json(ops.string_get(hl_executor_positions()))
    return {k: v for k, v in raw.items() if isinstance(v, dict)}


def load_position_meta(
    ops: RedisOperations | None, record: dict[str, Any] | None
) -> dict[str, Any]:
    """Setup id + confidence joined from the position's ``trade_id`` → trade-log hash.

    Empty when flat, joinless (no trade_id), or unavailable — the position view treats
    the values as optional, so a missing join never blocks the snapshot.
    """
    if ops is None or not isinstance(record, dict):
        return {}
    trade_id = record.get("trade_id")
    if not trade_id:
        return {}
    data = ops.hash_get(hl_trade_log(str(trade_id))) or {}
    return {
        "setupId": data.get("setup_id") or None,
        "confidence": safe_float(data.get("confidence")),
    }
