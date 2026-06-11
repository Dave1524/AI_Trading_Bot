"""Manual-intent transport service (Phase 3 Slice C).

Writes one entry per operator action to ``hl:manual_intent:{symbol}`` and reads
the executor's last-wins ack hash. The executor is the single consumer and the
single writer of position state — these helpers never touch positions, and they
must never touch ``manual_orders`` (the process-local fake book).
"""

from __future__ import annotations

import uuid
from typing import Any

from domain.manual_intent import ManualIntentAction
from redis_layer.keys import hl_manual_intent, hl_manual_intent_ack
from redis_layer.operations import RedisOperations


def submit_intent(
    ops: RedisOperations,
    symbol: str,
    action: ManualIntentAction,
    now_ms: int,
    *,
    pct: float = 0.0,
    stop_px: float = 0.0,
    target_px: float = 0.0,
) -> dict[str, Any]:
    """Append one intent to the symbol's stream; returns the pending handle."""
    intent_id = uuid.uuid4().hex
    ops.stream_add(
        hl_manual_intent(symbol),
        {
            "intent_id": intent_id,
            "action": action.value,
            "pct": str(pct),
            "stop_px": str(stop_px),
            "target_px": str(target_px),
            "ts_ms": str(now_ms),
        },
    )
    return {
        "intentId": intent_id,
        "symbol": symbol,
        "action": action.value,
        "status": "pending",
    }


def read_ack(ops: RedisOperations, symbol: str) -> dict[str, Any]:
    """The executor's latest ack for the symbol; status 'none' when absent."""
    data = ops.hash_get(hl_manual_intent_ack(symbol))
    if not data:
        return {"status": "none"}
    ts_raw = data.get("ts_ms")
    return {
        "intentId": data.get("intent_id"),
        "action": data.get("action"),
        "status": data.get("status") or "none",
        "reason": data.get("reason") or None,
        "tsMs": int(ts_raw) if ts_raw else None,
    }
