"""HL system-status + halt-gating service.

The halt cluster lifted from routes/hyperliquid.py: feature-snapshot freshness,
kill-switch / circuit-breaker reads, and the human-readable halt warning. HL
terminal status uses feature-snapshot freshness (HL_FEATURE_STALE_MS), NOT the
Polymarket system:data_stale key — Redis persists across container restarts and
poly staleness was incorrectly halting the HL UI.

`build_system_status` returns the typed HLSystemStatus model so /hl/status and the
terminal snapshot share one source of truth. The smaller helpers (feed_stale,
is_halted, latest_feature_snapshot, load_monitoring_metrics,
derive_risk_utilization) are consumed by the terminal orchestrator too.
"""

from __future__ import annotations

from typing import Any

from dashboard_api.models.hl_terminal_models import HLSystemStatus
from dashboard_api.services.hl._safe import safe_float, safe_int, safe_json
from redis_layer.keys import (
    hl_circuit_breaker_state,
    hl_executor_paused,
    hl_features,
    hl_kill_switch,
    hl_kill_switch_reason,
    hl_monitoring_metrics,
    system_data_stale,
)
from redis_layer.operations import RedisOperations

# HL terminal status uses feature snapshot freshness, not system:data_stale (Polymarket pipeline).
# Redis persists across container restarts; poly staleness was incorrectly halting the HL UI.
HL_FEATURE_STALE_MS = 120_000
# Signal age (seconds) above which the terminal shows a stale-signal hint.
HL_STALE_SIGNAL_AGE_SEC = 120.0


def latest_feature_snapshot(ops: RedisOperations | None, symbol: str) -> dict[str, Any]:
    if ops is None:
        return {}
    try:
        return safe_json(ops.string_get(hl_features(symbol)))
    except Exception:
        return {}


def feed_stale(feature_snapshot: dict[str, Any], now_ms: int) -> bool:
    """True if HL feature snapshot is missing or older than HL_FEATURE_STALE_MS."""
    updated = safe_int(feature_snapshot.get("updated_ts_ms"))
    if updated is None:
        return True
    return (now_ms - updated) > HL_FEATURE_STALE_MS


def load_monitoring_metrics(ops: RedisOperations | None) -> dict[str, str]:
    if ops is None:
        return {}
    try:
        return ops.hash_get(hl_monitoring_metrics())
    except Exception:
        return {}


def derive_risk_utilization(metrics: dict[str, str]) -> float | None:
    fills = safe_float(metrics.get("fills_total")) or 0.0
    rejects = safe_float(metrics.get("rejects_total")) or 0.0
    total = fills + rejects
    if total <= 0:
        return None
    return min(100.0, (rejects / total) * 100.0)


def is_halted(
    ops: RedisOperations | None,
    feature_snapshot: dict[str, Any],
    now_ms: int,
) -> bool:
    """HL automation halted: kill switch or HL feature feed stale (not Polymarket system:data_stale)."""
    if feed_stale(feature_snapshot, now_ms):
        return True
    if ops is None:
        return False
    try:
        return ops.string_get(hl_kill_switch()) == "1"
    except Exception:
        return True


def _halt_warning(
    kill_switch: bool,
    kill_reason: str | None,
    stale: bool,
    circuit_breaker: dict[str, Any],
) -> str | None:
    """Human-readable halt banner text; enriches generic executor kill reason with CB trip_reason."""
    base = kill_reason or ("Hyperliquid feature feed is stale" if stale else None)
    if not kill_switch or not kill_reason or kill_reason != "circuit_breaker_tripped":
        return base
    detail = str(circuit_breaker.get("trip_reason") or "").strip()
    if not detail:
        return base
    return f"{kill_reason} ({detail})"


def build_system_status(
    ops: RedisOperations | None,
    feature_snapshot: dict[str, Any],
    now_ms: int,
) -> HLSystemStatus:
    """System status: halted/active, circuit breaker, feed latency (typed)."""
    metrics = load_monitoring_metrics(ops)
    poly_stale = False
    kill_switch = False
    kill_reason = None
    circuit_breaker: dict[str, Any] = {}
    paused = False
    if ops is not None:
        try:
            poly_stale = ops.string_get(system_data_stale()) == "1"
            kill_switch = ops.string_get(hl_kill_switch()) == "1"
            kill_reason = ops.string_get(hl_kill_switch_reason())
            circuit_breaker = ops.hash_get(hl_circuit_breaker_state())
            paused = ops.string_get(hl_executor_paused()) == "1"
        except Exception:
            poly_stale = True
    updated_ts = safe_int(feature_snapshot.get("updated_ts_ms"))
    hl_feed_stale = feed_stale(feature_snapshot, now_ms)
    stale = hl_feed_stale
    return HLSystemStatus.model_validate(
        {
            "automationStatus": "halted" if stale or kill_switch else "active",
            "paperMode": True,
            "liveModeEnabled": False,
            "stale": stale,
            "hlFeedStale": hl_feed_stale,
            "polyDataStale": poly_stale,
            "halted": stale or kill_switch,
            "paused": paused,
            "warning": _halt_warning(kill_switch, kill_reason, stale, circuit_breaker),
            "killSwitchActive": kill_switch,
            "circuitBreaker": {
                "active": bool(circuit_breaker.get("tripped_at")),
                "reason": circuit_breaker.get("trip_reason"),
                "consecutiveRejects": safe_int(circuit_breaker.get("consecutive_rejects")) or 0,
            },
            "metrics": {
                "signalsTotal": safe_int(metrics.get("signals_total")) or 0,
                "fillsTotal": safe_int(metrics.get("fills_total")) or 0,
                "rejectsTotal": safe_int(metrics.get("rejects_total")) or 0,
                "feedLatencyMs": (now_ms - updated_ts) if updated_ts is not None else None,
            },
        }
    )
