# Brief: PR K — Agent Observability: Async Agent API Endpoints
**Spec:** Docs/dev-plans/PR K  **Date:** 2026-03-02

---

## What is ALREADY implemented (verified by source inspection)

| Item | Status | Notes |
|------|--------|-------|
| `risk:events` list writing | **MISSING** | RiskManagerAgent writes ONLY to `risk:portfolio` (current state hash). `risk:events` key does not exist anywhere. Spec assumed agents already wrote this — they don't. |
| `GET /api/risk/events` | **MISSING** | Route file doesn't exist |
| `GET /api/signal/narrative/{market_id}` | **MISSING** | Only exists aggregated in `/api/signal/current`. No dedicated parameterised route. |
| `learner_weight_history` SQLite table | **MISSING** | Not in schema.py `ALL_TABLES`. MetaLearnerAgent writes weight history to Redis list only (`learner:weights:history`). |
| `GET /api/learner/weights/history` | **MISSING** | `/api/learner` only returns current weights + health. No history endpoint. |
| `executor:metrics` hash writing | **MISSING** | ExecutorAgent has no `executor:metrics` Redis hash. Spec said PR H adds this — it didn't. |
| `GET /api/executor/metrics` | **MISSING** | Route file doesn't exist |
| `GET /api/strategist/decisions` | **PARTIAL** | Endpoint exists at `/api/strategist/decisions` but reads Redis overrides only (not SQLite). `storage/strategist_repo.get_recent_decisions()` exists and is ready to wire in. |
| ExitReasonPieChart.tsx | **MISSING** | No charting lib installed (package.json has React+Vite only). Use SVG. |
| WeightHistoryChart.tsx | **MISSING** | Same — use SVG. |

---

## Acceptance criteria
(Verbatim from spec)

AC-K-01: GET /api/risk/events returns a list of veto events with ts, market_id, reason fields;
  returns [] when no events recorded.
AC-K-02: GET /api/signal/narrative/{market_id} returns current narrative signal hash or 404.
AC-K-03: GET /api/learner/weights/history returns time-ordered list of weight snapshots; each
  item has ts and weights as a parsed dict (not a JSON string).
AC-K-04: MetaLearnerAgent writes a row to learner_weight_history after each weight update.
AC-K-05: GET /api/executor/metrics returns fill_count, reject_count, fill_rate, slippage_avg_bps;
  returns zero-values (not 500) when executor:metrics key is absent.
AC-K-06: GET /api/strategist/decisions returns decision history rows with ts, action, reason.
AC-K-07: Exit reason pie chart renders in frontend without console error when data is present or
  absent.
AC-K-08: Weight history line chart renders in frontend; handles empty history gracefully.
AC-K-09: make test green.

---

## Files to modify

- `src/redis_layer/keys.py` — add `risk_events() → "risk:events"` (sorted set by ts) and `executor_metrics() → "executor:metrics"` (hash); add both to `KEY_REGISTRY`.

- `src/agents/risk_agent.py` — add `_write_risk_event(market_id, reason, portfolio_exposure_pct, now_ts)` private method: builds JSON member string `'{"market_id": "...", "reason": "...", "portfolio_exposure_pct": 0.0}'` and calls `sorted_set_add(risk_events(), {member: now_ts})` then `sorted_set_trim(risk_events(), 0, 498)` (keep last 499 so new add makes 500 total). Import `risk_events` from `redis_layer.keys`. Call `_write_risk_event()` inside `_write_veto()` before (or after) `_write_risk_portfolio()`. market_id is not in scope there — change signature: `_write_veto(self, reason, now_ts, market_id="")` or pass from call sites.

- `src/agents/executor_agent.py` — add `_metrics: dict[str, int | float]` in `__init__` (keys: fill_count, reject_count, slippage_sum_bps, retry_count). In `_initialize()`: read existing `executor:metrics` hash from Redis and populate `_metrics` (for persistence across soft restarts). Increment `_metrics["reject_count"]` when `passes_consumption_rule` or `slippage_reject` fails. Increment `_metrics["fill_count"]` when paper position is successfully opened. Increment `_metrics["retry_count"]` inside `_place_with_retry` when `attempt > 0`. Add `_flush_metrics(now_ts)` called at end of `run_cycle()`. Import `executor_metrics` from keys.

- `src/storage/schema.py` — add `LEARNER_WEIGHT_HISTORY_TABLE` DDL and index; add to `ALL_TABLES` and `ALL_INDEXES`:
  ```sql
  CREATE TABLE IF NOT EXISTS learner_weight_history (
      id            INTEGER PRIMARY KEY AUTOINCREMENT,
      ts            REAL NOT NULL,
      weights_json  TEXT NOT NULL,
      trigger       TEXT NOT NULL DEFAULT 'weight_update'
  );
  CREATE INDEX IF NOT EXISTS idx_learner_wh_ts ON learner_weight_history(ts);
  ```

- `src/agents/learner_agent.py` — extend `_append_history(self, w: LearnerWeights, trigger: str = "weight_update")`: (1) add `trigger` parameter; (2) after the Redis list push, if `self._storage_db is not None`, execute INSERT into `learner_weight_history (ts, weights_json, trigger)`. Update call site in `run_cycle()` line ~141: `self._append_history(result, trigger="weight_update")`.

- `src/dashboard_api/routes/signal.py` — add new endpoint `GET /api/signal/narrative/{market_id}`: HGETALL `signal:narrative:{market_id}`, deserialise into NarrativeSignal shape, return dict; raise 404 HTTPException if key missing.

- `src/dashboard_api/routes/learner.py` — add `GET /api/learner/weights/history?limit=50` endpoint: open `DatabaseManager(load_config().storage.sqlite_path)`, initialize, SELECT from `learner_weight_history ORDER BY ts DESC LIMIT ?`. Parse `weights_json` field into dict. Return `{"history": [...], "count": N}`. Return empty list (not 500) if table missing or DB error.

- `src/dashboard_api/routes/strategist.py` — replace `get_decisions()` body completely: open SQLite DB, call `storage.strategist_repo.get_recent_decisions(db, limit=limit)`. Accept `limit: int = 50` query param. Return `{"decisions": rows, "count": len(rows)}`. Fall back gracefully if DB unavailable. Import `load_config`, `DatabaseManager`, `get_recent_decisions`.

- `src/dashboard_api/main.py` — import and register two new routers: `risk` (from `dashboard_api.routes.risk`) and `executor_metrics` (from `dashboard_api.routes.executor_metrics`), both with `prefix="/api"`, inside try/except blocks following the existing pattern.

- `frontend/api/client.ts` — add to `API` object:
  ```ts
  riskEvents: (limit = 100, since_ts?: number) =>
    apiGet(`/risk/events?limit=${limit}${since_ts ? `&since_ts=${since_ts}` : ''}`),
  narrativeSignal: (marketId: string) =>
    apiGet(`/signal/narrative/${marketId}`),
  learnerWeightsHistory: (limit = 50) =>
    apiGet(`/learner/weights/history?limit=${limit}`),
  executorMetrics: () => apiGet('/executor/metrics'),
  strategistDecisions: (limit = 50) =>
    apiGet(`/strategist/decisions?limit=${limit}`),
  exitReasons: () => apiGet('/trade-log/exit-reasons'),
  ```

- `frontend/types/index.ts` — add new types:
  ```ts
  export type RiskEvent = { ts: number; market_id: string; reason: string; portfolio_exposure_pct: number }
  export type RiskEventsResponse = { events: RiskEvent[]; count: number }
  export type WeightSnapshot = { ts: number; weights: Record<string, number>; trigger: string }
  export type WeightHistoryResponse = { history: WeightSnapshot[]; count: number }
  export type ExecutorMetrics = { fill_count: number; reject_count: number; fill_rate: number; slippage_avg_bps: number; retry_count: number; last_updated_ts: number | null }
  export type ExitReasonRow = { exit_reason_code: string; count: number; win_rate: number; avg_pnl_pct: number }
  export type ExitReasonsResponse = { exit_reasons: ExitReasonRow[] }
  ```
  Also change `ViewType` union to add `'agents'`:
  `export type ViewType = 'command' | 'polymarket' | 'charts' | 'latency' | 'agents'`

- `frontend/App.tsx` — add `{ id: 'agents' as ViewType, label: 'Agents' }` to the tabs array; add `{activeView === 'agents' && <AgentObservabilityView />}` render branch; import `AgentObservabilityView` from `./views/AgentObservabilityView`.

---

## Files to create

- `src/dashboard_api/routes/risk.py` — `GET /api/risk/events?limit=100&since_ts=<float>`:
  - Use `sorted_set_rev_range_by_rank(risk_events(), 0, limit-1, withscores=True)` to read last N events ordered newest-first.
  - Each member is a JSON string; parse into `{ts, market_id, reason, portfolio_exposure_pct}` (ts comes from the sorted set score, not the member).
  - If `since_ts` given, filter in Python: `ts >= since_ts`.
  - Return `{"events": [...], "count": N}`.
  - Return `{"events": [], "count": 0}` when key missing (not 500).

- `src/dashboard_api/routes/executor_metrics.py` — `GET /api/executor/metrics`:
  - HGETALL `executor:metrics`. Parse: fill_count=int, reject_count=int, slippage_sum_bps=float, retry_count=int, last_updated_ts=float|None.
  - Compute `fill_rate = fill_count / max(fill_count + reject_count, 1)`.
  - Compute `slippage_avg_bps = slippage_sum_bps / max(fill_count, 1)`.
  - Return zeros with `last_updated_ts=null` when key missing (not 500).

- `frontend/components/ExitReasonPieChart.tsx` — SVG donut chart (no external deps):
  - Fetch `GET /api/trade-log/exit-reasons` (endpoint exists from PR J).
  - Compute slice angles from `count` values; render `<svg>` with `<path>` donut slices (cx=120, cy=120, r=80, innerR=50).
  - Legend below with reason code + count.
  - Empty state: `<div>No exit data recorded yet.</div>`.
  - Poll every 30s via `useState` + `useEffect` with `setInterval`.

- `frontend/components/WeightHistoryChart.tsx` — SVG multi-line chart (no external deps):
  - Fetch `GET /api/learner/weights/history`.
  - Render lines for `ta` (#10b981 green), `narrative` (#f59e0b yellow), `learner` (#58a6ff blue).
  - X axis: timestamps (relative labels). Y axis: 0–2 range. Use `<polyline>` per key.
  - Legend with color swatches.
  - Empty state: `<div>No weight updates recorded yet.</div>`.
  - Poll every 30s.

- `frontend/views/AgentObservabilityView.tsx` — layout view:
  - Top row: executor metrics summary cards (fill_count, reject_count, fill_rate %, slippage_avg_bps, retry_count). Fetch `GET /api/executor/metrics` every 10s.
  - Bottom row (two columns): `<ExitReasonPieChart />` left, `<WeightHistoryChart />` right.
  - Dark monospace styling matching LatencyView (use CSS vars: `var(--bg-primary)`, etc.).

- `tests/unit/test_observability_endpoints.py` — unit tests (use FastAPI TestClient + dependency override for redis_ops via fakeredis):
  - Seed fakeredis with `risk:events` sorted set, `signal:narrative:mkt1` hash, `executor:metrics` hash.
  - Assert `GET /api/risk/events` returns `{"events": [...], "count": N}` with correct ts/market_id/reason fields.
  - Assert `GET /api/risk/events` returns `{"events": [], "count": 0}` when key missing (not 500).
  - Assert `GET /api/signal/narrative/mkt1` returns hash fields.
  - Assert `GET /api/signal/narrative/unknown` returns 404.
  - Assert `GET /api/executor/metrics` returns correct parsed fill_rate, slippage_avg_bps.
  - Assert `GET /api/executor/metrics` returns zeros (not 500) when key missing.

- `tests/unit/test_learner_weight_history.py` — unit tests:
  - Create `DatabaseManager(":memory:")`, initialize, insert row via modified `_append_history`.
  - Assert row exists in `learner_weight_history` with correct `ts` and parseable `weights_json`.
  - Assert `GET /api/learner/weights/history` returns `weights` as a `dict` not a raw JSON string.

- `tests/integration/test_strategist_decisions_api.py` — integration test:
  - Use `tmp_path` fixture to create temp SQLite; `DatabaseManager(str(tmp_path/"test.db")).initialize()`.
  - Seed with 2 rows via `insert_strategist_decision()`.
  - Assert `GET /api/strategist/decisions` returns both rows with `ts`, `decisions`, `model` keys.

---

## New interfaces

```
GET /api/risk/events?limit=100&since_ts=<float>
  → {"events": [{"ts": float, "market_id": str, "reason": str, "portfolio_exposure_pct": float}], "count": int}

GET /api/signal/narrative/{market_id}
  → {"bias": str, "confidence": float, "summary": str, "source": str}  |  404

GET /api/learner/weights/history?limit=50
  → {"history": [{"ts": float, "weights": {"ta": float, "narrative": float, "learner": float}, "trigger": str}], "count": int}

GET /api/executor/metrics
  → {"fill_count": int, "reject_count": int, "fill_rate": float, "slippage_avg_bps": float, "retry_count": int, "last_updated_ts": float | null}

GET /api/strategist/decisions?limit=50
  → {"decisions": [{"ts": float, "model": str, "decisions": list[dict], "review_type": str, "cost_usd": float}], "count": int}

risk_events() → "risk:events"            [keys.py — sorted set, score=ts]
executor_metrics() → "executor:metrics"  [keys.py — hash]
```

---

## Test plan

- unit: `tests/unit/test_observability_endpoints.py` — mock Redis via fakeredis; TestClient dependency override; assert each endpoint shape + empty-key graceful handling
- unit: `tests/unit/test_learner_weight_history.py` — in-memory SQLite; call modified `_append_history`; assert DB row + API response parsing
- integration: `tests/integration/test_strategist_decisions_api.py` — real SQLite (tmp_path); seed data; assert API returns correct rows
- regression: `make test green`

---

## Do not touch

- `src/executor/` modules (fusion, consumption_rule, slippage_check, trade_log_writer, clob_adapter) — no changes
- `src/risk/evaluator.py` and related risk modules — no changes
- `src/learner/weight_updater.py` — no changes (weight compute logic unchanged; only write-path in agent changes)
- `src/narrative/` modules — no changes
- `src/data_pipeline/` — no changes
- `tests/e2e/` — do not touch (use `make test`, not `make test-slow`)
- Existing frontend views (`CommandCenter`, `PolymarketView`, `ChartsView`, `LatencyView`) — only `App.tsx` gains a new tab entry

---

## Pre-conditions / notes

1. **`risk:events` sorted set design** — using sorted set (ZADD with ts as score) rather than a list allows `since_ts` range filtering and natural time-ordered retrieval. Keep last 500 entries: after ZADD call `sorted_set_trim(risk_events(), 0, 498)` (trim from rank 0 to 498 drops oldest, keeping rank -1 to rank -(500) = newest 500). Note: `sorted_set_trim` in operations.py may only support `sorted_set_trim(key, max_count)` form — check signature and use `sorted_set_trim(risk_events(), 500)` if that's the only form.

2. **`_write_veto` market_id scope** — currently `_write_veto` has no market_id param. The call in `run_cycle()` at line 101 (`self._write_veto("stale", now_ts)`) and line 112 etc. don't have market context. Pass `market_id=""` as default so event logging still works. Where market_id IS known (inside the `for market_id in cycle_market_ids` loop), pass it explicitly — but `_write_veto` is called before that loop for stale/no_markets. Accept empty string for those.

3. **Executor metrics persistence** — `_metrics` is in-memory. In `_initialize()`, read `executor:metrics` hash from Redis and populate `_metrics` to survive hot restarts. Use `int(existing.get("fill_count", "0"))` with try/except for safety.

4. **`_flush_metrics` placement** — call at the END of `run_cycle()` after the `for market_id in cycle_market_ids` loop completes (so all increments for the cycle are captured before writing). Include `last_updated_ts` field in the hash.

5. **`learner_weight_history` init** — adding to `ALL_TABLES` means `DatabaseManager.initialize()` creates it automatically (`CREATE TABLE IF NOT EXISTS`). Agents that call `self._latency_db.initialize()` will create this table too (harmless). SQLite write in `_append_history` should use `self._storage_db` (the trades DB passed into `__init__`), not `self._latency_db`.

6. **Strategist decisions API shape** — existing `strategist_decisions` SQLite table has: `id, prompt_tokens, completion_tokens, model, cost_usd, prompt_summary, response_raw, decisions_json, review_type, timestamp`. The `get_recent_decisions()` function already parses `decisions_json` → `decisions` key. Return these fields directly. The spec mentions `action/reason` — these are INSIDE each element of the `decisions` list (the format written by the strategist agent). No mapping needed; return the raw parsed list.

7. **No charting library** — `package.json` has only React 19 + Vite. Both charts MUST use pure SVG. ExitReasonPieChart: donut using `<path d="M...A...Z">` with `Math.cos`/`Math.sin`. WeightHistoryChart: `<polyline points="...">` with linear scale. The colors match existing UI: ta=`#10b981`, narrative=`#f59e0b`, learner=`#58a6ff`.

8. **`GET /api/signal/narrative/{market_id}` vs existing `/api/signal/current`** — the existing `/api/signal/current` aggregated endpoint reads `signal:narrative:{market_id}` for the first active market. The new dedicated endpoint reads for ANY requested market_id. No conflict — different paths. Add it to the same `signal.py` router; no new file needed.

9. **`GET /api/risk/events` vs existing `/api/risk`** — existing `risk_state.py` router registers `GET /api/risk` (returns risk:portfolio). New `risk.py` registers `GET /api/risk/events` (returns events list). Different paths; no conflict. Both registered under `prefix="/api"`.

10. **Test client pattern** — for endpoint tests, create a minimal FastAPI app with the router under test, override `get_redis_ops` dependency to return `RedisOperations(redis_client)` backed by fakeredis. See existing test patterns in the codebase for how to use `app.dependency_overrides`.
