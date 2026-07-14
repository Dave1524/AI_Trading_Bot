"""Tests for HL-PR-14: LatencyTracker and compute_percentiles."""

import time
import pytest

from monitoring.latency import LatencyTracker, compute_percentiles, DEFAULT_BUDGETS, VALID_STAGES
from redis_layer.keys import hl_latency


# ── compute_percentiles unit tests ───────────────────────────────────────────

def test_compute_percentiles_empty():
    result = compute_percentiles([])
    assert result == {"p50": 0.0, "p95": 0.0, "p99": 0.0, "min": 0.0, "max": 0.0, "count": 0}


def test_compute_percentiles_three_values():
    result = compute_percentiles([10.0, 20.0, 30.0])
    assert result["p50"] == 20.0
    assert result["count"] == 3
    assert result["max"] == 30.0


# ── LatencyTracker: percentile accuracy ─────────────────────────────────────

def test_get_percentiles_ingest_uniform(redis_ops):
    """Seed 100 ingest values 0–99ms; assert p50≈50 and p95≈95 (±5ms)."""
    tracker = LatencyTracker(redis_ops)
    for i in range(100):
        tracker.record("ingest", float(i))

    p = tracker.get_percentiles("ingest")
    assert abs(p["p50"] - 49.5) <= 5.0
    assert abs(p["p95"] - 95.0) <= 5.0
    assert p["count"] == 100


# ── LatencyTracker: sorted set cap ──────────────────────────────────────────

def test_sorted_set_capped_at_1000(redis_ops):
    """After 1001 inserts the sorted set has exactly 1000 entries."""
    tracker = LatencyTracker(redis_ops)
    for i in range(1001):
        tracker.record("signal", float(i))

    entries = redis_ops.sorted_set_range(hl_latency("signal"), "-inf", "+inf")
    assert len(entries) == 1000


# ── LatencyTracker: budget breach ───────────────────────────────────────────

def test_check_budgets_e2e_breach(redis_ops):
    """e2e samples all at 250ms; DEFAULT_BUDGETS["e2e"]=200 → breached."""
    tracker = LatencyTracker(redis_ops)
    for _ in range(20):
        tracker.record("e2e", 250.0)

    breached = tracker.check_budgets()
    assert "e2e" in breached


def test_check_budgets_risk_ok(redis_ops):
    """risk samples all at 15ms; DEFAULT_BUDGETS["risk"]=20 → not breached."""
    tracker = LatencyTracker(redis_ops)
    for _ in range(20):
        tracker.record("risk", 15.0)

    breached = tracker.check_budgets()
    assert "risk" not in breached


# ── LatencyTracker: record overhead ─────────────────────────────────────────

# Coarse regression guard, NOT a benchmark. 1000 record() calls are two in-memory
# fakeredis ops each — tens of ms on real hardware. A genuine per-call regression
# (a network round-trip, or O(n) work per record()) would blow past 10s. The
# generous ceiling only catches that class while tolerating the CPU variance of
# shared CI runners, so runner noise alone can't red the build. A hard 1.0s bound
# flaked exactly that way when the runner was saturated (DOC-009 2026-07-14).
_RECORD_OVERHEAD_CEILING_S = 5.0


@pytest.mark.slow
def test_record_overhead_is_bounded(redis_ops):
    """1000 record() calls stay well under the coarse regression ceiling.

    Marked ``slow`` so it is EXCLUDED from the CI merge gate (``make test`` runs
    ``-m "not slow"``): a wall-clock microbenchmark must not red a merge on shared-
    runner variance. It still runs in local ``make test-unit`` / ``make test-hl``
    (no slow filter), so the perf guard stays live for development (DOC-009
    2026-07-14 — the whack-a-mole ends by not letting runner weather gate the build).
    """
    tracker = LatencyTracker(redis_ops)
    start = time.perf_counter()
    for i in range(1000):
        tracker.record("oms", float(i % 50))
    elapsed = time.perf_counter() - start
    assert elapsed < _RECORD_OVERHEAD_CEILING_S, (
        f"1000 record() calls took {elapsed:.3f}s "
        f"(ceiling {_RECORD_OVERHEAD_CEILING_S}s) — likely a per-call regression "
        "(network / O(n) work), not runner noise"
    )


# ── LatencyTracker: unknown stage returns zero ───────────────────────────────

def test_get_percentiles_unknown_stage_returns_zero(redis_ops):
    """get_percentiles on a stage with no data returns count==0 without error."""
    tracker = LatencyTracker(redis_ops)
    p = tracker.get_percentiles("unknown_stage")
    assert p["count"] == 0
    assert p["p50"] == 0.0
    assert p["p95"] == 0.0


# ── Regression: dashboard schema requires `min` ─────────────────────────────


def test_fix_compute_percentiles_includes_min():
    """latencySummaryResponseSchema requires `min`; compute_percentiles must emit it."""
    result = compute_percentiles([30.0, 10.0, 20.0])
    assert result["min"] == 10.0
    assert result["max"] == 30.0


def test_fix_compute_percentiles_empty_includes_min():
    """Empty input still returns `min` so the schema parses with count=0."""
    result = compute_percentiles([])
    assert result["min"] == 0.0
    assert result["count"] == 0
