# Diagnosis: Five system warnings — SQLite gap, missing HL routes, narrative SLA, frozen learner, e2e format
**Track:** Polymarket + Hyperliquid  **Date:** 2026-03-15
**Reported symptom:** Issues 2–6 from /e2e output: SQLite trade gap, 404 HL routes, narrative SLA breach, learner permanently frozen, trade-log format mismatch in e2e script.

---

## Issue 2 — SQLite trade persistence gap (Redis=25, SQLite=5)

### Root cause
Two separate code paths, one missing `storage_db`.

**Path A (correct — 5 trades):** `run_agent.py:79-84` conditionally creates `storage_db`:
```python
storage_db = None
if getattr(config.storage, "enabled", True):
    storage_db = DatabaseManager(config.storage.sqlite_path)
    storage_db.initialize()
return ExecutorAgent(config, redis_client, storage_db=storage_db)
```
When `enabled=True` and path resolves correctly → `storage_db` is set → trades go to both Redis and SQLite.

**Path B (broken — 20 trades):** When `storage_db=None`, executor logs the warning at `executor_agent.py:158-160` and only writes to Redis. Most likely cause: a prior run where Docker WORKDIR mismatch caused the SQLite init to fail silently, OR `config.storage.enabled` was False, OR the executor was run directly (not via Docker) with a CWD where `data/` wasn't pre-created.

**Secondary bug — learner never gets storage_db:** `run_agent.py:90-91`:
```python
if name == "learner":
    return MetaLearnerAgent(config, redis_client)  # no storage_db passed!
```
`MetaLearnerAgent` accepts `storage_db=None` and uses it for `learner_weight_history` table writes. Because it's never passed, SQLite learner weight history is never written regardless of `config.storage.enabled`.

**Tertiary risk — Docker path mismatch:** SQLite path is `"data/polyscalper.db"` (relative, `config/defaults.yaml:192`). `executor_agent` Docker service mounts `sqlite_data:/workspace/data` but has no explicit `COMPOSE_CWD` env var (unlike `dashboard_api` which sets `COMPOSE_CWD: /workspace`). If the container's WORKDIR is `/app` instead of `/workspace`, the executor writes to `/app/data/polyscalper.db` which is NOT on the shared volume. Dashboard reads from `/workspace/data/polyscalper.db` → sees 0 rows.

### Data flow trace
```
Executor settle_paper_trade()
  → write_trade_log_to_redis()  (always)   [25 Redis entries = WORKING]
  → write_trade_log_to_sqlite() (only if storage_db is not None) [5 SQLite = storage_db was None for 20 trades]
Dashboard API /api/trade-log
  → _get_storage_db() uses config.storage.sqlite_path = "data/polyscalper.db"
  → If Docker path mismatch: reads different file than executor wrote → sees 0 rows
```

### Affected files
- `scripts/run_agent.py:90-91` — learner_agent never receives `storage_db`
- `scripts/run_agent.py:79-84` — executor conditional ok, but no error handling if init fails partially
- `docker-compose.yml:57-71` — `executor_agent` missing `COMPOSE_CWD: /workspace` env var

### Suggested fix
1. **`run_agent.py`** — pass `storage_db` to learner_agent (same pattern as executor):
   ```python
   if name == "learner":
       from agents.learner_agent import MetaLearnerAgent
       storage_db = None
       if getattr(config.storage, "enabled", True):
           storage_db = DatabaseManager(config.storage.sqlite_path)
           storage_db.initialize()
       return MetaLearnerAgent(config, redis_client, storage_db=storage_db)
   ```
2. **`docker-compose.yml`** — add `COMPOSE_CWD: /workspace` (and `PYTHONPATH: /workspace/src`) to `executor_agent` and `learner_agent` services to ensure relative paths resolve consistently with `dashboard_api`.

### Regression test
- `tests/integration/test_executor_agent.py` — add test asserting SQLite write count == Redis write count when `storage_db` is provided
- `tests/integration/test_dual_write.py` — verify learner agent writes weight history to SQLite when passed `storage_db`

---

## Issue 3 — /api/hl/status and /api/hl/meta return 404

### Root cause
Routes are simply not registered. `src/dashboard_api/routes/hyperliquid.py` registers 10 routes (`/hl/bootstrap`, `/hl/market/{symbol}/candles`, `/hl/account`, `/hl/open-orders`, `/hl/event-log`, `/hl/orders`, `/hl/orders/{order_id}/cancel`, `/hl/fills`, `/hl/fills/summary`, `/hl/stream`) but NOT `/hl/status` or `/hl/meta`.

The e2e check script (`.claude/commands/e2e.md:92-93`) explicitly calls both:
```bash
curl -sf http://localhost:8000/api/hl/status | python3 -m json.tool
curl -sf http://localhost:8000/api/hl/meta | ...
```

### Data flow trace
```
GET /api/hl/status  → FastAPI router → no matching route → 404 NOT FOUND
GET /api/hl/meta    → FastAPI router → no matching route → 404 NOT FOUND
```
Both `/hl/bootstrap` and `/hl/stream` work fine — they're registered.

### Affected files
- `src/dashboard_api/routes/hyperliquid.py` — missing two route handlers

### Suggested fix
Add two GET endpoints after the existing routes (before `_hl_db_instance` block, around line 839):

```python
@router.get("/hl/status")
def get_hl_status(symbol: str | None = Query(default=None)) -> dict[str, Any]:
    """System status: halted/active, circuit breaker, feed latency."""
    ops = _get_redis_ops()
    feature_snapshot = _latest_feature_snapshot(ops, _ensure_symbol(symbol) if symbol else _load_symbols()[0])
    return _system_status(ops, feature_snapshot)


@router.get("/hl/meta")
def get_hl_meta() -> dict[str, Any]:
    """Asset metadata: tracked symbols, supported timeframes, config."""
    return {
        "symbols": _load_symbols(),
        "timeframes": list(_DEFAULT_TIMEFRAMES),
        "paperMode": True,
        "liveModeEnabled": False,
    }
```

These reuse existing helpers (`_system_status`, `_load_symbols`) — no new logic.

### Regression test
- `tests/unit/test_hl_dashboard_api.py` — add tests for `GET /hl/status` (200 with `automationStatus` field) and `GET /hl/meta` (200 with `symbols` field)

---

## Issue 4 — Narrative SLA breach 88.2% (p50=771ms vs 500ms SLA)

### Root cause
The configured latency budget does not match the documented SLA.

`config/defaults.yaml:128`:
```yaml
narrative_agent:
  max_analysis_latency_ms: 5000   # skip/neutral if over (NFR-01)
```

`narrative/sentiment.py:127-132` uses this value:
```python
if elapsed > config.max_analysis_latency_ms:
    return _neutral_signal(...)   # skip to fallback
```

Since `5000ms >> 771ms`, the latency check never triggers. The `llm.llm_timeout_sec = 3` (3000ms) is the HTTP timeout — separate from this application-level budget. LLM calls consistently take 771ms (p50) to 2662ms (p99) but are never short-circuited.

**Narrative IS async and off the critical path** (confirmed by CLAUDE.md architecture notes). No trade blocking occurs. The 500ms SLA in the reported breaches is the *system critical path* SLA, not the narrative-specific SLA. The narrative NFR-01 budget is correctly set at 5000ms in code — but the monitoring/e2e check is comparing it against the wrong SLA threshold.

### Affected files
- `.claude/commands/e2e.md` (or monitoring script) — using wrong SLA threshold for narrative
- `config/defaults.yaml:128` — `max_analysis_latency_ms: 5000` is correct for async path; should add clarifying comment

### Suggested fix
1. Update `config/defaults.yaml` comment to clarify:
   ```yaml
   max_analysis_latency_ms: 5000   # async SLA (not critical-path 500ms); neutral fallback if exceeded
   ```
2. Update monitoring/e2e to use narrative-specific SLA threshold (5000ms) not system SLA (500ms) when reporting narrative breach rate. The 88.2% figure is misleading — narrative calls are well within their own 5s budget.

No code change needed. Documentation/monitoring fix only.

---

## Issue 5 — Learner permanently frozen (circuit_breaker=frozen, last_update_trade_count=221)

### Root cause
`learner_agent.py:231-235`:
```python
def _check_resume(self, logs: list, health: dict) -> bool:
    n_required = self._learning.circuit_breaker_stable_trades_to_resume
    last_update = health.get("last_update_trade_count", 0)
    return len(logs) - last_update >= n_required
```

**The bug:** `last_update_trade_count=221` is persisted in the `learner:health` Redis key from a previous long-running session. In the current session, the 7-day lookback (line 108: `since = now_timestamp() - LOOKBACK_SEC`) yields only 25 trades. The resume check computes `25 - 221 = -196 >= 20` → `False` — the learner is permanently frozen and never resumes.

This is a counter-regression: the `last_update_trade_count` was designed to track "how many trades existed at last update" (relative to the current window), but it persists across restarts. After a restart, the trade window may contain far fewer trades than `last_update_trade_count`, making the delta permanently negative.

The frozen state is written to Redis and survives restarts. `_initialize()` only writes cold-start weights when the weights key is EMPTY — it does NOT reset the health/frozen state.

### Data flow trace
```
Previous session: 221 trades → circuit breaker triggers → health={frozen:True, last_update_trade_count:221} → Redis persist
System restart
Current session: 7-day window = 25 trades
  → run_cycle() → health.frozen=True → _check_resume(25 logs, {last_update=221})
  → 25 - 221 = -196 >= 20? → False → return (never updates weights)
```

### Affected files
- `src/agents/learner_agent.py:231-235` — `_check_resume` doesn't handle restart/window-slide case
- `src/agents/learner_agent.py:55-67` — `_initialize` doesn't reset stale frozen state on startup

### Suggested fix
Fix `_check_resume` to handle counter-regression (restart case):
```python
def _check_resume(self, logs: list, health: dict) -> bool:
    n_required = self._learning.circuit_breaker_stable_trades_to_resume
    last_update = health.get("last_update_trade_count", 0)
    current_count = len(logs)
    # Trade count regressed (restart or 7-day window slide): allow resume if we have N stable trades
    if current_count < last_update:
        return current_count >= n_required
    return current_count - last_update >= n_required
```

Optionally, also reset frozen state in `_initialize` when `last_update_trade_count > len(current_logs)`:
```python
def _initialize(self) -> None:
    ...
    # Reset stale frozen state if trade count has regressed (restart/window-slide)
    health = self._read_health()
    if health.get("frozen") and health.get("last_update_trade_count", 0) > 0:
        since = now_timestamp() - LOOKBACK_SEC
        try:
            from risk.trade_log_reader import get_trade_logs_since
            logs = get_trade_logs_since(self.redis_ops, since, max_keys=100)
            if len(logs) < health.get("last_update_trade_count", 0):
                logger.info("[learner] Resetting stale frozen state (trade count regressed at restart)")
                self._write_health(
                    baseline_win_rate=health.get("baseline_win_rate", 0.53),
                    frozen=False,
                    last_update_trade_count=len(logs),
                )
        except Exception:
            pass
```

### Regression test
- `tests/unit/test_executor_consumption_rule.py` → new: `tests/unit/test_learner_circuit_breaker.py::test_resume_after_restart_regression` — assert that `_check_resume` returns `True` when `len(logs)=25 < last_update=221` and `25 >= n_required=20`.

---

## Issue 6 — /api/trade-log format vs e2e check script (INFO)

### Root cause
`src/dashboard_api/routes/trade_log.py:116` returns `dict[str, Any]` with shape `{items: [...], total: N, offset: 0, limit: 50}` (paginated). The e2e check script (`.claude/commands/e2e.md:72`) expects a plain list:
```bash
python3 -c "import sys,json; d=json.load(sys.stdin); print(f'trades: {len(d) if isinstance(d,list) else \"error\"}')"
```
Since `isinstance(dict, list)` is `False`, this prints `"trades: error"` instead of the trade count. System is working; this is a script cosmetic issue only.

### Affected files
- `.claude/commands/e2e.md:72` — check script uses old list-format assumption

### Suggested fix
Update line 72 in `.claude/commands/e2e.md`:
```bash
curl -sf http://localhost:8000/api/trade-log | python3 -c "import sys,json; d=json.load(sys.stdin); items=d.get('items',[]) if isinstance(d,dict) else d; print(f'trades: {len(items)} total={d.get(\"total\",\"?\")}' if isinstance(d,dict) else f'trades: {len(d)}')"
```

No API change required — the paginated format is correct.

---

## Related concerns (→ DOC-010)
- `run_agent.py` for `strategist` agent also lacks explicit `storage_db` — check if `StrategistAgent` uses SQLite
- `executor_agent` has `.cursor/debug-bf3ced.log` debug logging enabled (line 13-25) — this writes to disk on every cycle; should be gated more tightly or removed in production
- `learner:health` Redis key is never TTLd — stale frozen state survives indefinitely across restarts
