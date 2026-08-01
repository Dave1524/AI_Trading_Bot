# Brief: HL-PR-14 Latency Metric Module
**Spec:** N/A  **Date:** 2026-03-05

## Acceptance criteria

### Core tracker
1. Valid stage names: `ingest`, `feature`, `signal`, `risk`, `oms`, `fill`, `e2e`.
2. `record(stage, latency_ms)` appends to Redis Sorted Set `hl:latency:{stage}` (score=latency_ms, member=`{timestamp_ms}:{latency_ms}`); trims to 1000 entries after insert.
3. `get_percentiles(stage) → dict` returns `{p50, p95, p99, max, count}` computed from the sorted set.
4. Default budgets (ms): `ingest=50`, `feature=10`, `signal=20`, `risk=20`, `oms=50`, `fill=100`, `e2e=200`.
5. `check_budgets(budgets: dict[str, float] | None = None) → list[str]` returns breached stage names where P95 > budget; logs `WARNING: latency budget breached: {stage} P95={actual:.1f}ms > {budget}ms`.
6. `record()` overhead <1ms measured in unit test (1000 calls timed).
7. `tests/unit/test_hl_latency.py` covers all criteria.

### Shared percentile helper
8. `compute_percentiles(values: list[float]) → dict` is a module-level function in `src/monitoring/latency.py`, returning `{p50, p95, p99, max, count}`. Empty list returns all zeros with `count=0`.
9. `src/dashboard_api/routes/latency.py` replaces its local `_percentiles()` function with `from monitoring.latency import compute_percentiles`. No behaviour change — same algorithm; `min` field dropped (not displayed anywhere in the existing frontend).

### HL latency API endpoint
10. `GET /hl/metrics/latency/summary` added to `src/dashboard_api/routes/latency.py`.
    - Reads `hl:latency:{stage}` sorted sets for all 7 valid stages via `RedisOperations`.
    - Uses `compute_percentiles()` and `DEFAULT_BUDGETS` for breached flag.
    - Returns:
      ```json
      {
        "stages": [
          {
            "stage_name": "ingest",
            "p50_ms": 12.0, "p95_ms": 44.0, "p99_ms": 48.0,
            "max_ms": 51.0, "count": 100, "budget_ms": 50.0, "breached": false
          }
        ],
        "breached_stages": []
      }
      ```
    - Returns empty `stages` list (not 503) if no HL data exists yet.

### Frontend tab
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
12. `frontend/api/client.ts` adds:
    ```ts
    hlLatencySummary: () => apiGet<HLLatencySummaryResponse>('/hl/metrics/latency/summary')
    ```
13. `frontend/hooks/useLatency.ts` adds `useHLLatencySummary(pollMs = 10000)` following same pattern as `useLatencySummary`.
14. `frontend/views/LatencyView.tsx` adds `useState<'poly'|'hl'>('poly')` tab state. Renders tab bar with "POLYMARKET" and "HL PIPELINE" tabs. HL tab shows a stage table with columns: Stage | p50 | p95 (BarCell) | p99 | Samples | Budget | Status. Budget column shows `budget_ms`; Status shows "OK" (green) or "BREACH" (red) based on `breached`. Reuses existing `BarCell` helper; per-row color threshold is `budget_ms` instead of `SLA_MS`. Polymarket tab shows existing content unchanged.

---

## Files to modify

- `src/redis_layer/keys.py` — add `hl_latency(stage: str) → str` returning `hl:latency:{stage}`; add entry to `KEY_REGISTRY`
- `src/dashboard_api/routes/latency.py` — remove `_percentiles()`; import `compute_percentiles` from `monitoring.latency`; replace calls to `_percentiles()` with `compute_percentiles()`; add `GET /hl/metrics/latency/summary` endpoint using `hl_latency(stage)` keys and `DEFAULT_BUDGETS`; import `hl_latency` from `redis_layer.keys`
- `frontend/types/index.ts` — add `HLLatencyStage`, `HLLatencySummaryResponse`
- `frontend/api/client.ts` — add `hlLatencySummary` to `API` object
- `frontend/hooks/useLatency.ts` — add `useHLLatencySummary(pollMs = 10000)`
- `frontend/views/LatencyView.tsx` — add tab state, tab bar, HL pipeline stage table
- `tests/unit/test_latency_tracking.py` — append 3 integration tests for `/api/hl/metrics/latency/summary`

## Files to create

- `src/monitoring/__init__.py` — package init; `from monitoring.latency import LatencyTracker`
- `src/monitoring/latency.py` — `compute_percentiles`, `DEFAULT_BUDGETS`, `VALID_STAGES`, `LatencyTracker`
- `tests/unit/test_hl_latency.py` — all unit tests for `LatencyTracker` and `compute_percentiles`

---

## New interfaces

```python
# src/monitoring/latency.py
VALID_STAGES: frozenset[str] = frozenset({"ingest", "feature", "signal", "risk", "oms", "fill", "e2e"})
DEFAULT_BUDGETS: dict[str, float] = {"ingest": 50.0, "feature": 10.0, "signal": 20.0,
                                      "risk": 20.0, "oms": 50.0, "fill": 100.0, "e2e": 200.0}

def compute_percentiles(values: list[float]) -> dict:
    # Returns {p50, p95, p99, max, count}; empty list → all 0.0 with count=0
    # Algorithm: sorted list, statistics.median for p50, index int(0.95*n) for p95, etc.

class LatencyTracker:
    def __init__(self, redis_ops: RedisOperations): ...
    def record(self, stage: str, latency_ms: float) -> None:
        # member = f"{ts_ms}:{latency_ms:.3f}", score = latency_ms
        # sorted_set_add(hl_latency(stage), {member: latency_ms})
        # sorted_set_trim(hl_latency(stage), 1000)
    def get_percentiles(self, stage: str) -> dict:
        # sorted_set_range(hl_latency(stage), "-inf", "+inf") → [(member, score)]
        # values = [score for _, score in entries]
        # return compute_percentiles(values)
    def check_budgets(self, budgets: dict[str, float] | None = None) -> list[str]:
        # budgets = budgets or DEFAULT_BUDGETS
        # for stage in VALID_STAGES: if p95 > budget → WARNING + append to breached

# src/redis_layer/keys.py
def hl_latency(stage: str) -> str:  # hl:latency:{stage}
```

```
# dashboard route
GET /api/hl/metrics/latency/summary → {stages: [HLLatencyStageStat], breached_stages: list[str]}
```

---

## Test plan

**Unit** (`tests/unit/test_hl_latency.py`):
- Seed 100 `ingest` values uniformly 0–100ms; assert `p50 ≈ 50`, `p95 ≈ 95` (±5ms tolerance)
- Seed 1001 samples for one stage; assert sorted set has exactly 1000 entries
- Seed `e2e` samples all at 250ms; assert `check_budgets()` returns `["e2e"]`
- Seed `risk` samples all at 15ms; assert `"risk"` NOT in `check_budgets()`
- Time 1000 `record()` calls with fakeredis; assert total elapsed < 1.0 seconds
- `get_percentiles("unknown_stage")["count"] == 0` (no data → no error)
- `compute_percentiles([]) == {"p50": 0.0, "p95": 0.0, "p99": 0.0, "max": 0.0, "count": 0}`
- `compute_percentiles([10, 20, 30])["p50"] == 20.0`

**Integration** (appended to `tests/unit/test_latency_tracking.py`):
- Seed `hl:latency:ingest` with 10 values (0–100ms); GET `/api/hl/metrics/latency/summary`; assert `stages[0]["stage_name"] == "ingest"`, `stages[0]["count"] == 10`, `stages[0]["budget_ms"] == 50.0`, `stages[0]["breached"] == False`
- Seed `hl:latency:e2e` with values all at 250ms; assert `breached_stages == ["e2e"]`
- Empty Redis → GET `/api/hl/metrics/latency/summary`; assert `stages == []`, status 200

**Regression**: `make test-unit` passes; existing AC-L-05/AC-L-06 tests unaffected by `_percentiles` → `compute_percentiles` swap.

---

## Do not touch

- `src/contracts/` — no new contracts needed; `LatencyTracker` is self-contained in `monitoring/`
- `src/agents/` — no agent instrumentation in this PR (future HL-PR-10)
- `src/venues/` — no venue code changes
- `src/domain/` — no domain type changes
- `src/dashboard_api/main.py` — no new router registration needed; `latency_routes` already registered with `/api` prefix; the new endpoint is added to the existing `latency_routes.router`
- Existing Polymarket latency sorted set keys (`metrics:latency:cycle`, `metrics:latency:settlement`) — untouched
- `_sorted_set_percentiles()` in `routes/latency.py` — keep as-is; only `_percentiles()` is replaced

---

## Pre-conditions / notes

- `sorted_set_range(key, "-inf", "+inf")` returns `list[tuple[str, float]]` where tuple is `(member_str, score_float)`. For `hl:latency:{stage}` sets, score = latency_ms. Extract as `values = [score for _, score in entries]`.
- `sorted_set_trim(key, max_count)` removes entries with lowest scores, keeping `max_count` highest. For score=latency_ms this trims lowest-latency samples — correct per spec.
- `compute_percentiles` drops the `min` field that `_percentiles` had. Frontend `LatencyStageStats` type has `min` but StageTable never renders it. `CriticalPathStats` also has `min` but `LatencyView.tsx` only displays p50/p95/p99 for critical path. Safe to drop.
- `fakeredis` is available in `tests/conftest.py` via `redis_ops` fixture. HL latency tests should use the same fixture (fakeredis is fast enough for the <1ms overhead assertion).
- The endpoint `/api/hl/metrics/latency/summary` is registered via the existing `latency_routes` router (already mounted at `/api`), so path in router is `/hl/metrics/latency/summary`.
- `monitoring` package imports only from `redis_layer` — satisfies track boundary rules (no `contracts/`, no `venues/`, no `domain/`).
- For `check_budgets()`, iterate over `VALID_STAGES` in a deterministic order for consistent return list ordering.
- `_percentiles()` is called in two places in `routes/latency.py`: once inside the `for (agent, stage), durations` loop, and once for `cp_totals`. Both replacements are straightforward substitutions.
- The integration tests in `test_latency_tracking.py` patch `_get_redis_ops` to return the fakeredis `redis_ops` fixture, matching the pattern in existing AC-L-05/AC-L-06 tests.
