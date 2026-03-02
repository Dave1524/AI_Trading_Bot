"""Aggregated signal endpoint — one poll for all live bot state from Redis."""

import json
import logging
import time
from typing import Any

from fastapi import APIRouter, HTTPException

from dashboard_api.deps import get_redis_ops

logger = logging.getLogger("polyscalper.dashboard_api.signal")

router = APIRouter()


def _safe_json(raw: str | None) -> dict[str, Any] | None:
    if not raw:
        return None
    try:
        return json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return None


def _safe_hash(ops: Any, key: str) -> dict[str, str] | None:
    data = ops.hash_get(key)
    if not data:
        return None
    return data


@router.get("/signal/narrative/{market_id}")
def get_narrative_signal(market_id: str) -> dict[str, Any]:
    """Return current narrative signal hash for a specific market.

    AC-K-02: returns 404 when signal key is absent.
    """
    ops = get_redis_ops()
    if ops is None:
        raise HTTPException(status_code=503, detail="Redis unavailable")
    data = ops.hash_get(f"signal:narrative:{market_id}")
    if not data:
        raise HTTPException(status_code=404, detail=f"No narrative signal for market {market_id!r}")
    return {
        "bias": data.get("bias"),
        "confidence": _float(data.get("confidence")),
        "summary": data.get("summary", ""),
        "source": data.get("source"),
    }


@router.get("/signal/current")
def get_current_signal() -> dict[str, Any]:
    """Aggregate all live bot state into a single response for the frontend."""
    ops = get_redis_ops()
    if ops is None:
        raise HTTPException(status_code=503, detail="Redis unavailable")

    # Active market IDs
    raw_ids = ops.string_get("pipeline:active_market_ids")
    market_ids: list[str] = []
    if raw_ids:
        try:
            market_ids = json.loads(raw_ids)
        except (json.JSONDecodeError, TypeError):
            pass

    market_id = market_ids[0] if market_ids else None

    # TA signal
    ta_signal = None
    if market_id:
        ta_raw = _safe_hash(ops, f"signal:ta:{market_id}")
        if ta_raw:
            ta_signal = {
                "direction": ta_raw.get("direction"),
                "confidence": _float(ta_raw.get("confidence")),
                "probability": _float(ta_raw.get("probability")),
                "ev_after_costs_bps": _float(ta_raw.get("ev_after_costs_bps")),
                "setup_id": ta_raw.get("setup_id", "unknown"),
                "expected_edge_bps": _float(ta_raw.get("expected_edge_bps")),
                "expected_cost_bps": _float(ta_raw.get("expected_cost_bps")),
            }

    # Narrative signal
    narrative_signal = None
    if market_id:
        narr_raw = _safe_hash(ops, f"signal:narrative:{market_id}")
        if narr_raw:
            narrative_signal = {
                "bias": narr_raw.get("bias"),
                "confidence": _float(narr_raw.get("confidence")),
                "summary": narr_raw.get("summary", ""),
                "source": narr_raw.get("source"),
            }

    # Risk state
    risk_state = None
    risk_raw = _safe_hash(ops, "risk:portfolio")
    if risk_raw:
        risk_state = {
            "status": risk_raw.get("status"),
            "max_size_pct": _float(risk_raw.get("max_size_pct")),
            "reason": risk_raw.get("reason"),
        }

    # Lifecycle
    lifecycle = _safe_json(ops.string_get("pipeline:lifecycle"))

    # Regime
    regime = _safe_json(ops.string_get("system:regime:current"))

    return {
        "market_id": market_id,
        "market_ids": market_ids,
        "ta_signal": ta_signal,
        "narrative_signal": narrative_signal,
        "risk_state": risk_state,
        "lifecycle": lifecycle,
        "regime": regime,
        "timestamp": time.time(),
    }


def _float(val: str | None) -> float | None:
    if val is None:
        return None
    try:
        return float(val)
    except (ValueError, TypeError):
        return None
