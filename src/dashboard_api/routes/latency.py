"""Latency observability endpoints — p50/p95/p99 per agent stage."""

from typing import Any, Optional

from fastapi import APIRouter, Query, HTTPException

from config.loader import load_config
from monitoring.latency import compute_percentiles, DEFAULT_BUDGETS, VALID_STAGES
from redis_layer.client import RedisClient
from redis_layer.keys import (
    hl_latency,
    latency_events_stream,
    metrics_latency_cycle,
    metrics_latency_settlement,
)
from redis_layer.operations import RedisOperations
from contracts.latency_event import LatencyEvent

router = APIRouter()

CRITICAL_PATH_AGENTS = ["pipeline_agent", "ta_agent", "risk_agent", "executor_agent"]
SLA_MS = 500


def _get_redis_ops() -> RedisOperations:
    config = load_config()
    client = RedisClient(config.redis)
    client.connect()
    return RedisOperations(client)


def _get_stream_events() -> list[dict]:
    """Read all entries from latency:events stream."""
    ops = _get_redis_ops()
    try:
        raw = ops.stream_range(latency_events_stream())
    except Exception as e:
        raise HTTPException(status_code=503, detail=f"Redis unavailable: {e}")
    events = []
    for _entry_id, fields in raw:
        event = LatencyEvent.from_dict(fields)
        events.append({
            "cycle_id": event.cycle_id,
            "agent_name": event.agent_name,
            "stage_name": event.stage_name,
            "start_ms": event.start_ms,
            "end_ms": event.end_ms,
            "duration_ms": event.duration_ms,
            "status": event.status,
            "error_msg": event.error_msg,
            "metadata": event.metadata,
        })
    return events



@router.get("/metrics/latency")
def get_latency_events(
    agent: Optional[str] = Query(None),
    cycle_id: Optional[str] = Query(None),
    limit: int = Query(200, le=1000),
) -> dict[str, Any]:
    """Return recent latency events with optional filters."""
    events = _get_stream_events()
    if agent:
        events = [e for e in events if e["agent_name"] == agent]
    if cycle_id:
        events = [e for e in events if e["cycle_id"] == cycle_id]
    events = events[-limit:]
    return {"events": events, "count": len(events)}


@router.get("/metrics/latency/summary")
def get_latency_summary() -> dict[str, Any]:
    """Return p50/p95/p99 per (agent_name, stage_name) pair."""
    events = _get_stream_events()

    # Group by (agent_name, stage_name)
    groups: dict[tuple, list[float]] = {}
    for e in events:
        key = (e["agent_name"], e["stage_name"])
        groups.setdefault(key, []).append(float(e["duration_ms"]))

    stages = []
    for (agent_name, stage_name), durations in sorted(groups.items()):
        p = compute_percentiles(durations)
        p["agent_name"] = agent_name
        p["stage_name"] = stage_name
        p["sla_breach_pct"] = round(
            sum(1 for d in durations if d > SLA_MS) / len(durations) * 100, 1
        )
        stages.append(p)

    # Critical path: sum p95 across critical path agents
    cp_durations: dict[str, list[float]] = {}
    for e in events:
        if e["agent_name"] in CRITICAL_PATH_AGENTS:
            cp_durations.setdefault(e["cycle_id"], []).append(float(e["duration_ms"]))

    cp_totals = [sum(v) for v in cp_durations.values()]
    critical_path = compute_percentiles(cp_totals)
    critical_path["sla_ms"] = SLA_MS

    return {
        "stages": stages,
        "critical_path": critical_path,
        "total_events": len(events),
    }


@router.get("/hl/metrics/latency/summary")
def get_hl_latency_summary() -> dict[str, Any]:
    """HL pipeline per-stage latency percentiles from hl:latency:{stage} sorted sets."""
    ops = _get_redis_ops()
    stages = []
    breached_stages: list[str] = []
    for stage in sorted(VALID_STAGES):
        try:
            entries = ops.sorted_set_range(hl_latency(stage), "-inf", "+inf")
        except Exception:
            entries = []
        if not entries:
            continue
        values = [score for _, score in entries]
        p = compute_percentiles(values)
        budget = DEFAULT_BUDGETS[stage]
        breached = p["p95"] > budget
        if breached:
            breached_stages.append(stage)
        stages.append({
            "stage_name": stage,
            "p50_ms": p["p50"],
            "p95_ms": p["p95"],
            "p99_ms": p["p99"],
            "max_ms": p["max"],
            "count": p["count"],
            "budget_ms": budget,
            "breached": breached,
        })
    return {"stages": stages, "breached_stages": breached_stages}


def _sorted_set_percentiles(ops: RedisOperations, key: str) -> dict:
    """Compute p50/p95/p99/max/sample_count from a latency sorted set (AC-L-05)."""
    try:
        entries = ops.sorted_set_range(key, "-inf", "+inf")
    except Exception:
        entries = []
    if not entries:
        return {"p50_ms": 0, "p95_ms": 0, "p99_ms": 0, "max_ms": 0, "sample_count": 0,
                "_sla_breach": 0}
    values = sorted([float(m) for m, _ in entries])
    n = len(values)
    last_100 = ops.sorted_set_rev_range_by_rank(key, 0, 99)
    sla_breach = sum(1 for m in last_100 if float(m) > SLA_MS)
    return {
        "p50_ms": values[min(int(0.50 * n), n - 1)],
        "p95_ms": values[min(int(0.95 * n), n - 1)],
        "p99_ms": values[min(int(0.99 * n), n - 1)],
        "max_ms": values[-1],
        "sample_count": n,
        "_sla_breach": sla_breach,
    }


@router.get("/metrics/latency/stats")
def get_latency_stats() -> dict[str, Any]:
    """Cycle and settlement latency percentiles from sorted sets (AC-L-05)."""
    ops = _get_redis_ops()
    cycle = _sorted_set_percentiles(ops, metrics_latency_cycle())
    settlement = _sorted_set_percentiles(ops, metrics_latency_settlement())
    sla_breach = cycle.pop("_sla_breach", 0)
    settlement.pop("_sla_breach", None)
    return {
        "cycle": cycle,
        "settlement": settlement,
        "sla_ms": SLA_MS,
        "sla_breach_count_last_100": sla_breach,
    }
