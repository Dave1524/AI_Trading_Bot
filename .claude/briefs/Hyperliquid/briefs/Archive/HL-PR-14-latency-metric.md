# PR Title
HL-PR-14: Latency Metric Module (End-to-End Pipeline Latency Tracking)

## Description
Instrument the full HL pipeline (ingest → feature → signal → risk → OMS → fill) with per-stage
latency tracking. Each stage records elapsed milliseconds to a Redis Sorted Set capped at 1000
samples. P50/P95/P99/max percentiles are computed on demand via a shared `compute_percentiles()`
helper that is also consumed by the existing Polymarket latency route (eliminating duplication).
A `check_budgets()` call compares current P95 against per-stage budgets and returns a list of
breached stages (logging `WARNING` for each). Overhead of the tracker itself must not exceed 1ms
per `record()` call.

A new `GET /api/hl/metrics/latency/summary` endpoint surfaces HL latency data to the dashboard.
`LatencyView.tsx` is extended with an "HL Pipeline" tab so both tracks are visible in one screen.

## Acceptance Criteria

### Core tracker (original)
1. Valid stage names: `ingest`, `feature`, `signal`, `risk`, `oms`, `fill`, `e2e`.
2. `record(stage, latency_ms)` appends to Redis Sorted Set `hl:latency:{stage}` (score = latency_ms,
   member = `{timestamp_ms}:{latency_ms}`); trims to 1000 entries after insert.
3. `get_percentiles(stage) → dict` returns `{p50, p95, p99, max, count}` computed from the sorted set.
4. Default budgets (ms): `ingest=50`, `feature=10`, `signal=20`, `risk=20`, `oms=50`, `fill=100`,
   `e2e=200`.
5. `check_budgets(budgets: dict[str, float] | None = None) → list[str]` returns list of stage names
   where P95 > budget; logs `WARNING: latency budget breached: {stage} P95={actual:.1f}ms > {budget}ms`.
6. `record()` overhead <1ms measured in unit test (1000 calls timed).
7. `tests/unit/test_hl_latency.py` covers all criteria above.

### Shared percentile helper (improvement 1)
8. `compute_percentiles(values: list[float]) → dict` is a **module-level function** in
   `src/monitoring/latency.py`, returning `{p50, p95, p99, max, count}`. Empty list returns all
   zeros with `count=0`.
9. `src/dashboard_api/routes/latency.py` replaces its local `_percentiles()` function with an
   import of `compute_percentiles` from `monitoring.latency`. No behaviour change — same output
   shape, same algorithm.

### HL latency API endpoint (improvement 2)
10. `GET /api/hl/metrics/latency/summary` added to `src/dashboard_api/routes/latency.py`.
    - Reads `hl:latency:{stage}` sorted sets for all 7 valid stages via `RedisOperations`.
    - Returns:
      ```json
      {
        "stages": [
          {
            "stage_name": "ingest",
            "p50_ms": 12.0,
            "p95_ms": 44.0,
            "p99_ms": 48.0,
            "max_ms": 51.0,
            "count": 100,
            "budget_ms": 50.0,
            "breached": false
          }
        ],
        "breached_stages": []
      }
      ```
    - Uses `compute_percentiles()` (AC-8) for all percentile maths.
    - Returns empty stage list (not 503) if no HL data exists yet.

### Frontend tab (improvement 3)
11. `frontend/types/index.ts` adds:
    ```ts
    export type HLLatencyStage = {
      stage_name: string; p50_ms: number; p95_ms: number; p99_ms: number
      max_ms: number; count: number; budget_ms: number; breached: boolean
    }
    export type HLLatencySummaryResponse = {
      stages: HLLatencyStage[]; breached_stages: string[]
    }
    ```
12. `frontend/api/client.ts` adds `hlLatencySummary: () => apiGet<HLLatencySummaryResponse>('/hl/metrics/latency/summary')`.
13. `frontend/hooks/useLatency.ts` adds `useHLLatencySummary(pollMs = 10000)` following the same
    pattern as `useLatencySummary`.
14. `frontend/views/LatencyView.tsx` adds an **"HL PIPELINE"** tab alongside the existing
    Polymarket view. The tab renders a stage table with columns: Stage | p50 | p95 (bar) | p99 |
    Samples | Budget | Status. Budget column shows the `budget_ms` value; Status shows "OK" in
    green or "BREACH" in red based on `breached`. Reuses existing `BarCell` and `slaColor` helpers
    (budget_ms replaces SLA_MS as the colour threshold per row).

## Files to Change / Create

**Create:**
- `src/monitoring/__init__.py` — package init, exports `LatencyTracker`
- `src/monitoring/latency.py` — `compute_percentiles(values) → dict`; `DEFAULT_BUDGETS: dict[str, float]`;
  `LatencyTracker(redis_ops: RedisOperations)`: `record(stage, latency_ms)`, `get_percentiles(stage) → dict`,
  `check_budgets(budgets=None) → list[str]`
- `tests/unit/test_hl_latency.py` — all unit tests (see Test Plan)

**Modify:**
- `src/dashboard_api/routes/latency.py` — remove local `_percentiles()`; add
  `from monitoring.latency import compute_percentiles`; add `GET /hl/metrics/latency/summary`
- `frontend/types/index.ts` — add `HLLatencyStage`, `HLLatencySummaryResponse`
- `frontend/api/client.ts` — add `hlLatencySummary()`
- `frontend/hooks/useLatency.ts` — add `useHLLatencySummary()`
- `frontend/views/LatencyView.tsx` — add "HL PIPELINE" tab; tab state with `useState<'poly'|'hl'>`

## Test Plan
- **Unit:** `tests/unit/test_hl_latency.py`
  - Record 100 `ingest` samples uniformly distributed 0–100ms; assert `P50 ≈ 50`, `P95 ≈ 95` (±5ms tolerance)
  - Record 1001 samples; assert sorted set has exactly 1000 entries (oldest trimmed)
  - Record `e2e` samples all at 250ms; assert `check_budgets()` returns `["e2e"]`
  - Record `risk` samples all at 15ms (< 20ms budget); assert `"risk"` NOT in breach list
  - Time 1000 `record()` calls with fakeredis; assert total elapsed <1s (≤1ms/call)
  - Assert `get_percentiles("unknown_stage")["count"] == 0` (no data = zero count, no error)
  - Assert `compute_percentiles([]) == {"p50": 0.0, "p95": 0.0, "p99": 0.0, "max": 0.0, "count": 0}`
  - Assert `compute_percentiles([10, 20, 30])["p50"] == 20.0`

- **Integration (added to `tests/unit/test_latency_tracking.py`):**
  - Seed `hl:latency:ingest` with 10 values (0–100ms); call `GET /api/hl/metrics/latency/summary`;
    assert `stages[0]["stage_name"] == "ingest"`, `stages[0]["count"] == 10`, `stages[0]["budget_ms"] == 50`,
    `stages[0]["breached"] == False` (p95 < 50ms for uniform 0–100ms set)
  - Seed `hl:latency:e2e` with values all at 250ms; assert `breached_stages == ["e2e"]`
  - Empty data → `stages == []`, status 200

- **Regression:** `make test-unit` must pass with no changes to existing AC-L-01 through AC-L-06
  behaviour (the `_percentiles()` refactor is pure import swap — same algorithm).

## Risk Notes (§6)
- This module must be imported by HL-PR-10 (paper runner) to instrument the critical path. Overhead
  >1ms would materially affect pipeline latency measurements.
- `check_budgets()` is advisory only — it logs warnings but does NOT trigger the circuit breaker.
  Circuit breaker is in HL-PR-09.
- `hl:latency:*` keys use different prefix from existing `metrics:latency:*` Polymarket keys to
  avoid collision.
- `src/monitoring/` is a **new shared package** (imports only from `redis_layer/`). Track boundary
  rules are satisfied: Polymarket route imports `compute_percentiles` from `monitoring.latency` —
  this crosses no forbidden boundary since `monitoring` imports nothing from `contracts/` or
  `venues/`.
- The `_percentiles()` → `compute_percentiles()` swap in `routes/latency.py` is a safe refactor:
  same algorithm, same output shape. Existing AC-L-05 / AC-L-06 tests guard against regression.

## Links to Relevant PLAN Sections
- §10 Monitoring: "Latency: ingest→feature→signal→order intent→fill (paper) histograms"
- §7 Validation: "Execution KPIs: slippage distribution, reject rate, fill latency"
- §4 Week 2 Day 10 (monitoring metrics)
- Immediate next step: latency metric
