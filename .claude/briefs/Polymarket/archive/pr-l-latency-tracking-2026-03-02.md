# Brief: PR L — System Telemetry: Latency Tracking + Cycle Metrics
**Spec:** N/A (dev-plan)  **Date:** 2026-03-02

## Context — What's Already Done

A richer stream-based observability system was partially pre-built and is present as
untracked/modified files. It covers per-stage instrumentation for all agents. **Do not
re-implement or remove any of this work.**

Already present (do not modify):
- `src/contracts/latency_event.py` — LatencyEvent dataclass
- `src/observability/latency_writer.py` — LatencyWriter with `track_stage` ctx mgr
- `src/dashboard_api/routes/latency.py` — `GET /api/metrics/latency` (events) + `GET /api/metrics/latency/summary`
- `frontend/hooks/useLatency.ts`, `frontend/views/LatencyView.tsx`
- All agent files (ta, risk, executor, narrative, learner) — already import LatencyWriter and call `track_stage`
- `src/redis_layer/operations.py` — stream_add/stream_range/stream_trim/stream_len added
- `src/storage/schema.py` — LATENCY_EVENTS_TABLE exists
- Tests: test_latency_event, test_latency_writer, test_latency_schema, test_redis_stream_ops, test_agent_latency_emission, test_latency_api

**What this PR still needs** are the 5 items from the acceptance criteria not yet
satisfied: sorted-set cycle/settlement tracking, SLA breach warnings, hypothesis_outcomes
table, the cycle-stats API endpoint, and their unit tests.

---

## Acceptance criteria
(verbatim from plan)

AC-L-01: base.py _run_loop measures wall-clock latency per cycle and writes to
  metrics:latency:cycle sorted set; sorted set is capped at 1000 entries.
AC-L-02: A cycle exceeding 500ms emits a structured log.warning with event="sla_breach".
AC-L-03: executor_agent measures settlement latency (signal receipt to submit/reject decision)
  and writes to metrics:latency:settlement.
AC-L-04: At settlement, hypothesis_ids and outcome are written to hypothesis_outcomes SQLite table.
AC-L-05: GET /api/metrics/latency/stats returns p50, p95, p99, max, sample_count for both cycle and
  settlement latency buckets, plus sla_ms=500 and sla_breach_count_last_100.
  (Note: route path adjusted from spec's /api/metrics/latency to avoid breaking the existing
  events endpoint at that path.)
AC-L-06: When no latency data exists, endpoint returns zeros with sample_count=0 (not 500).
AC-L-07: make test green.

---

## Files to modify

- `src/redis_layer/keys.py` — add two new key functions: `metrics_latency_cycle()` and `metrics_latency_settlement()`; add both to KEY_REGISTRY
- `src/agents/base.py` — in `_run_loop`, after `self.run_cycle()` completes, compute elapsed ms, write to sorted set, emit SLA breach warning if > 500 ms
- `src/agents/executor_agent.py` — in `_process_market`, track settlement latency (signal-reads to decision); in `_settle_open_positions`, write to `hypothesis_outcomes` SQLite table
- `src/storage/schema.py` — add `HYPOTHESIS_OUTCOMES_TABLE`, `HYPOTHESIS_OUTCOMES_INDEXES`, include in `ALL_TABLES` and `ALL_INDEXES`
- `src/dashboard_api/routes/latency.py` — add `GET /api/metrics/latency/stats` endpoint reading from sorted sets

## Files to create

- `tests/unit/test_latency_tracking.py` — tests for AC-L-01..AC-L-06

---

## New interfaces

### redis_layer/keys.py
```python
metrics_latency_cycle() → str      # "metrics:latency:cycle"
metrics_latency_settlement() → str  # "metrics:latency:settlement"
```

### storage/schema.py
```sql
CREATE TABLE IF NOT EXISTS hypothesis_outcomes (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    ts              INTEGER NOT NULL,
    cycle_id        TEXT NOT NULL,
    hypothesis_ids  TEXT NOT NULL,   -- JSON array e.g. '["wyckoff_spring"]'
    market_id       TEXT NOT NULL,
    outcome         TEXT NOT NULL,   -- "win" | "loss" | "break_even"
    pnl_usdc        REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_hyp_outcomes_ts ON hypothesis_outcomes(ts);
CREATE INDEX IF NOT EXISTS idx_hyp_outcomes_market ON hypothesis_outcomes(market_id);
```

### dashboard_api/routes/latency.py
```
GET /api/metrics/latency/stats → {
    cycle:      { p50_ms, p95_ms, p99_ms, max_ms, sample_count },
    settlement: { p50_ms, p95_ms, p99_ms, max_ms, sample_count },
    sla_ms:     500,
    sla_breach_count_last_100: int
}
```

---

## Implementation details

### 1. keys.py additions

Add after `paper_position`:
```python
def metrics_latency_cycle() -> str:
    """Sorted set: member=latency_ms (str), score=epoch_ts. Capped at 1000."""
    return "metrics:latency:cycle"

def metrics_latency_settlement() -> str:
    """Sorted set: member=latency_ms (str), score=epoch_ts. Capped at 1000."""
    return "metrics:latency:settlement"
```
Add to KEY_REGISTRY: `"metrics:latency:cycle": "sorted_set"` and `"metrics:latency:settlement": "sorted_set"`.

### 2. base.py — _run_loop cycle latency (AC-L-01, AC-L-02)

Add imports at top of file:
```python
from redis_layer.keys import system_health, learner_weights_current, metrics_latency_cycle
```

In `_run_loop`, after the `self.run_cycle()` try/except block (before `_sleep_remaining`),
insert:
```python
# AC-L-01/02: Cycle latency tracking
cycle_latency_ms = int(elapsed_ms(cycle_start))
try:
    import time as _time
    self.redis_ops.sorted_set_add(
        metrics_latency_cycle(), {str(cycle_latency_ms): _time.time()}
    )
    self.redis_ops.sorted_set_trim(metrics_latency_cycle(), 1000)
except Exception as _e:
    logger.warning("[%s] Cycle latency write failed: %s", self.name, _e)
if cycle_latency_ms > 500:
    logger.warning(
        "[%s] event=sla_breach latency_ms=%d", self.name, cycle_latency_ms
    )
```
NOTE: `time` is already imported in base.py. Remove the inline import; just use `time.time()`.
The sorted_set_add call uses `{str(cycle_latency_ms): time.time()}` — member is latency as
string, score is epoch timestamp (enables trim-by-age via rank).

### 3. executor_agent.py — settlement latency (AC-L-03)

Add to imports:
```python
from redis_layer.keys import (
    ...,
    metrics_latency_settlement,
)
```

In `_process_market`, add `settlement_start_ms = int(time.monotonic() * 1000)` at the very
beginning of the method body (before the cycle-guard check).

Add a helper that writes settlement latency:
```python
def _write_settlement_latency(self, start_ms: int) -> None:
    latency_ms = int(time.monotonic() * 1000) - start_ms
    try:
        self.redis_ops.sorted_set_add(
            metrics_latency_settlement(), {str(latency_ms): time.time()}
        )
        self.redis_ops.sorted_set_trim(metrics_latency_settlement(), 1000)
    except Exception as e:
        logger.warning("[Executor] Settlement latency write failed: %s", e)
```

Call `self._write_settlement_latency(settlement_start_ms)` at EACH exit path in
`_process_market` that represents a real decision (i.e., all exits after the TA signal is
read — skip the early guards before signal reading). Concretely, add the call:
- After `if fused.direction is None: return`
- After `if not passes_consumption_rule(...): return`
- After `if slippage_reject(...): return`
- After `if size <= 0: return`
- After `result = self._place_with_retry(...)` (whether success or failure)

### 4. schema.py — hypothesis_outcomes table (AC-L-04)

Add after `LATENCY_EVENTS_INDEXES`:
```python
HYPOTHESIS_OUTCOMES_TABLE = """
CREATE TABLE IF NOT EXISTS hypothesis_outcomes (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    ts              INTEGER NOT NULL,
    cycle_id        TEXT NOT NULL,
    hypothesis_ids  TEXT NOT NULL,
    market_id       TEXT NOT NULL,
    outcome         TEXT NOT NULL,
    pnl_usdc        REAL NOT NULL
);
"""

HYPOTHESIS_OUTCOMES_INDEXES = [
    "CREATE INDEX IF NOT EXISTS idx_hyp_outcomes_ts ON hypothesis_outcomes(ts);",
    "CREATE INDEX IF NOT EXISTS idx_hyp_outcomes_market ON hypothesis_outcomes(market_id);",
]
```

Append `HYPOTHESIS_OUTCOMES_TABLE` to `ALL_TABLES` list.
Append `+ HYPOTHESIS_OUTCOMES_INDEXES` to `ALL_INDEXES`.

### 5. executor_agent.py — hypothesis_outcomes write (AC-L-04)

In `_settle_open_positions`, after `write_trade_log_to_redis` succeeds and before
`self._position_tracker.clear(market_id)`, add:
```python
if self._storage_db is not None:
    try:
        hyp_ids = getattr(position, "hypothesis_ids", None) or "[]"
        pnl_usdc = net_pnl * position.size
        self._storage_db.execute(
            """INSERT INTO hypothesis_outcomes
               (ts, cycle_id, hypothesis_ids, market_id, outcome, pnl_usdc)
               VALUES (?,?,?,?,?,?)""",
            (int(now_ts * 1000), position.trade_id, hyp_ids,
             market_id, outcome.value, pnl_usdc),
        )
        self._storage_db.commit()
    except Exception as e:
        logger.warning("[Executor] hypothesis_outcomes write failed: %s", e)
```

### 6. latency.py — GET /api/metrics/latency/stats (AC-L-05, AC-L-06)

Add to imports in latency.py:
```python
from redis_layer.keys import latency_events_stream, metrics_latency_cycle, metrics_latency_settlement
```

Add a percentile helper:
```python
def _sorted_set_percentiles(ops: RedisOperations, key: str) -> dict:
    try:
        entries = ops.sorted_set_range(key, "-inf", "+inf")
    except Exception:
        entries = []
    if not entries:
        return {"p50_ms": 0, "p95_ms": 0, "p99_ms": 0, "max_ms": 0, "sample_count": 0}
    values = sorted([float(m) for m, _ in entries])
    n = len(values)
    last_100 = ops.sorted_set_rev_range_by_rank(key, 0, 99)  # newest 100, no scores
    sla_breach = sum(1 for m in last_100 if float(m) > SLA_MS)
    return {
        "p50_ms": values[min(int(0.50 * n), n - 1)],
        "p95_ms": values[min(int(0.95 * n), n - 1)],
        "p99_ms": values[min(int(0.99 * n), n - 1)],
        "max_ms": values[-1],
        "sample_count": n,
        "_sla_breach": sla_breach,  # used only by stats endpoint
    }
```

Add endpoint:
```python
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
```

---

## Test plan

### tests/unit/test_latency_tracking.py (new)

**AC-L-01 — cycle sorted set write:**
```python
def test_run_loop_writes_cycle_latency(fake_redis, default_config):
    # Create a concrete agent subclass with no-op run_cycle
    # Patch _sleep_remaining to immediately stop after 1 cycle
    # Call _run_loop; assert sorted_set metrics:latency:cycle has >= 1 entry
```

**AC-L-01 — cap at 1000:**
```python
def test_cycle_sorted_set_capped_at_1000(...):
    # Seed sorted set with 1001 entries; verify trim keeps 1000
    # (can test sorted_set_trim directly, or via _run_loop with monkeypatch)
```

**AC-L-02 — SLA breach warning:**
```python
def test_sla_breach_warning_emitted(fake_redis, default_config, caplog):
    # Stub run_cycle to sleep 600ms (or monkeypatch elapsed_ms to return 600)
    # Assert log.warning with "event=sla_breach" emitted
```

**AC-L-03 — settlement sorted set write:**
```python
def test_process_market_writes_settlement_latency(fake_redis, default_config):
    # Build minimal ExecutorAgent; call _process_market with stubbed signals
    # Assert sorted_set metrics:latency:settlement has an entry
```

**AC-L-04 — hypothesis_outcomes table write:**
```python
def test_settle_paper_trade_writes_hypothesis_outcomes(fake_redis, default_config, tmp_db):
    # Create ExecutorAgent with tmp storage_db
    # Simulate a paper position that settles
    # Assert hypothesis_outcomes row exists with correct hypothesis_ids / outcome
```

**AC-L-05 — stats endpoint happy path:**
```python
def test_get_latency_stats(client, fake_redis):
    # Seed metrics:latency:cycle with 10 values (50ms–600ms)
    # Seed metrics:latency:settlement with 5 values
    # GET /api/metrics/latency/stats
    # Assert p50, p95, p99 in expected range
    # Assert sla_breach_count_last_100 == 1 (only 600ms entry)
    # Assert sla_ms == 500
```

**AC-L-06 — empty data returns zeros:**
```python
def test_get_latency_stats_empty(client):
    # No data in sorted sets
    # GET /api/metrics/latency/stats
    # Assert cycle.sample_count == 0, p50_ms == 0
```

---

## Do not touch

- `src/observability/latency_writer.py` — complete
- `src/observability/__init__.py` — complete
- `src/contracts/latency_event.py` — complete
- `frontend/` — all frontend files complete
- `tests/unit/test_latency_event.py` — complete
- `tests/unit/test_latency_writer.py` — complete
- `tests/unit/test_latency_schema.py` — complete (note: must extend to cover hypothesis_outcomes table)
- `tests/unit/test_redis_stream_ops.py` — complete
- `tests/integration/test_agent_latency_emission.py` — complete
- `tests/integration/test_latency_api.py` — complete
- Existing `GET /api/metrics/latency` and `GET /api/metrics/latency/summary` endpoints — complete, do not change

**Exception to "do not touch":** `tests/unit/test_latency_schema.py` should be extended (not
replaced) with two assertions verifying the `hypothesis_outcomes` table and its indexes exist
after `DatabaseManager.initialize()`.

---

## Pre-conditions / notes

- `position.hypothesis_ids` is a JSON string `'["setup_id"]'` stored on `PaperPosition`; always available at settlement since executor_agent.py sets it on construction.
- `outcome.value` is a string e.g. "win", "loss", "break_even" from TradeOutcome enum.
- The sorted set member collision risk (two cycles with identical latency_ms) is accepted per spec. Each new cycle with the same ms value overwrites the previous entry's timestamp score. Statistical impact is negligible for percentile estimation.
- `sorted_set_rev_range_by_rank(key, 0, 99)` gives the 100 most-recent entries (highest score = newest timestamp) without scores — this is how `sla_breach_count_last_100` is computed.
- `sorted_set_range` uses `"-inf"` and `"+"` as string sentinels to `ZRANGEBYSCORE`; pass them as strings, not as floats.
- The existing `metrics_latency_cycle` / `metrics_latency_settlement` keys are NOT in the current `KEY_REGISTRY` — add them both.
- `time` module is already imported in `base.py`; no new import needed for `time.time()`. Only `metrics_latency_cycle` needs to be added to the import from `redis_layer.keys`.
- `DatabaseManager` already has `executemany` and `execute` + `commit` methods — use those directly for hypothesis_outcomes write; no new repo function needed.
- Run `make test-unit` after changes; `make test` before PR (excludes slow e2e).
