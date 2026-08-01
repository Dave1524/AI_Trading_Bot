# Brief: PR-Q — Docker SQLite Volume Fix + DB Handle Cache Hardening
**Spec:** N/A (forensic remediation)  **Date:** 2026-03-02

## Background

Forensic analysis found two storage-layer issues that prevent the dashboard from showing
trades in Docker Compose:

**Issue 1 — Volume mismatch (confirmed bug):**
`executor_agent`, `learner_agent`, and `strategist_agent` write SQLite to the Docker named
volume `sqlite_data` mounted at `/workspace/data`. The `dashboard_api` service does NOT
mount `sqlite_data` — it only mounts the host directory (`.:/workspace:ro`). So the
SQLite file written by executor lives in the named volume and is invisible to the API.
The API's SQLite always returns 0 rows in Docker → Redis fallback is the only path that
works (and only for settled trades, not pending ones).

**Issue 2 — DB handle lru_cache in trade_log route:**
`_get_storage_db()` in `trade_log.py` is decorated with `@lru_cache(maxsize=1)`. In local
mode this is fine (same process, same file). In Docker after the volume fix, if the API
starts before any trades are written, the cached `DatabaseManager` will have a connection
opened to an empty (but valid) DB — this is actually fine because SQLite connections stay
live and will see new rows. HOWEVER: if the SQLite path config ever diverges between API
restart and executor, the cached handle will silently point to a stale file. Harden by
adding a `_db_path_check` guard that re-initializes if the path has changed.

**Issue 3 — Frontend debug banner (low-hanging fruit):**
The frontend has no visual indication of whether it is seeing data. Add a minimal read-only
debug info strip to `CommandCenter` that shows: API base URL, last fetch time, trade count,
data source (redis/sqlite), and any fetch error. Only shown in `import.meta.env.DEV`.

---

## Acceptance criteria

AC-Q-01: `docker compose up -d` produces a running stack where
  `curl http://localhost:8000/api/trade-log/diagnostics` returns
  `sqlite_total >= 0` (not an error). After a smoke test run, `sqlite_total >= 1`.

AC-Q-02: `dashboard_api` service mounts `sqlite_data:/workspace/data` in `docker-compose.yml`.
  The mount is read-write (not read-only). The existing `.:/workspace:ro` mount is kept.

AC-Q-03: `_get_storage_db()` in `trade_log.py` no longer uses bare `@lru_cache`.
  Replace with a module-level `_db_instance: DatabaseManager | None = None` and a
  `_db_configured_path: str | None = None` guard that re-creates the instance if the
  configured path changed. This makes it safe across hot-reloads and test isolation.

AC-Q-04: The frontend debug banner is visible ONLY when `import.meta.env.DEV` is true.
  It shows:
  - `API: /api (→ :8000)`
  - `Trades: N (source: redis|sqlite|—)` (from `trades.data?._meta`)
  - `Diagnostics: Redis=N SQLite=N` (from `tradeLogDiagnostics.data`)
  - `Last fetch: HH:MM:SS`
  - Any fetch error in red

AC-Q-05: `make test` passes. New tests cover the DB handle guard logic (unit test).

AC-Q-06: In local (non-Docker) mode, the system continues to work as before. The volume
  change is Docker-only. The DB guard is transparent to existing tests.

---

## Files to modify

- `docker-compose.yml`
  - Add `- sqlite_data:/workspace/data` volume mount to `dashboard_api` service
  - Keep existing `- /var/run/docker.sock:/var/run/docker.sock` and `- .:/workspace:ro`

- `src/dashboard_api/routes/trade_log.py`
  - Remove `@lru_cache(maxsize=1)` from `_get_storage_db()`
  - Add module-level `_db_instance: DatabaseManager | None = None` and
    `_db_configured_path: str | None = None`
  - Replace with a `_get_storage_db()` function (no decorator) that uses the path-guard

- `frontend/views/CommandCenter.tsx`
  - Add the debug banner JSX block after the hooks section (before the main return JSX),
    visible only when `import.meta.env.DEV`
  - Source data from: `trades.data?._meta?.source`, `trades.data?.count`,
    `tradeLogDiagnostics.data?.redis_key_count`, `tradeLogDiagnostics.data?.sqlite_total`,
    `trades.error`

## Files to create

- `tests/unit/test_db_handle_guard.py`

---

## New interfaces

### src/dashboard_api/routes/trade_log.py
Replace `@lru_cache` pattern with:
```python
_db_instance: DatabaseManager | None = None
_db_configured_path: str | None = None

def _get_storage_db() -> DatabaseManager:
    global _db_instance, _db_configured_path
    config = load_config()
    path = config.storage.sqlite_path
    if _db_instance is None or _db_configured_path != path:
        _db_instance = DatabaseManager(path)
        _db_instance.initialize()
        _db_configured_path = path
    return _db_instance
```

This is functionally equivalent to lru_cache in the happy path (same path = same instance),
but re-creates if the path changes (e.g. test isolation via env override) and is easier to
reset in tests.

### docker-compose.yml (diff)
```yaml
dashboard_api:
  ...
  volumes:
    - /var/run/docker.sock:/var/run/docker.sock
    - .:/workspace:ro
    - sqlite_data:/workspace/data   # ADD THIS LINE
```

### frontend/views/CommandCenter.tsx (JSX addition)
```tsx
{/* Debug info strip — DEV only */}
{import.meta.env.DEV && (
  <div className="debug-strip">
    <span>API /api→:8000</span>
    <span>Trades: {trades.data?.count ?? '—'} ({trades.data?._meta?.source ?? '—'})</span>
    <span>Redis keys: {tradeLogDiagnostics.data?.redis_key_count ?? '—'}</span>
    <span>SQLite rows: {tradeLogDiagnostics.data?.sqlite_total ?? '—'}</span>
    <span>Fetched: {new Date().toLocaleTimeString()}</span>
    {trades.error && <span className="debug-strip-error">{String(trades.error)}</span>}
  </div>
)}
```

Add two CSS classes to `frontend/index.css`:
```css
.debug-strip {
  background: #0f172a; color: #64748b; font-size: 11px; font-family: monospace;
  padding: 3px 12px; border-bottom: 1px solid #1e293b;
  display: flex; gap: 16px; flex-wrap: wrap;
}
.debug-strip-error { color: #f87171; }
```

---

## Test plan

### tests/unit/test_db_handle_guard.py
No fakeredis needed — pure Python.

```
test_db_instance_created_on_first_call
  - patch load_config() to return a config with sqlite_path = tmp_path/"a.db"
  - call _get_storage_db() twice
  - assert both return the same object (is check)

test_db_instance_recreated_on_path_change
  - call _get_storage_db() with path A → instance_A
  - patch load_config() to return path B
  - set module-level _db_configured_path = "A" (simulate old path)
  - call _get_storage_db() again
  - assert result is NOT instance_A (new instance created)

test_db_instance_reset_between_tests
  - verify that _db_instance can be set to None manually (for test isolation)
  - call _get_storage_db() → creates fresh instance
  - assert instance is not None
```

---

## Do not touch

- `src/agents/executor_agent.py` — write path unchanged
- `src/executor/trade_log_writer.py` — write functions unchanged
- `src/contracts/` — unchanged
- `src/redis_layer/` — unchanged (Redis fallback continues to work)
- `config/defaults.yaml` — unchanged
- `frontend/api/client.ts` — API_BASE stays as `/api`
- `vite.config.ts` — proxy config unchanged
- `src/storage/database.py`, `src/storage/trade_repo.py` — unchanged
- Any agent Python files other than executor

---

## Implementation order

1. `docker-compose.yml` — add volume mount (1 line)
2. `src/dashboard_api/routes/trade_log.py` — replace lru_cache with path-guard
3. `tests/unit/test_db_handle_guard.py`
4. `frontend/views/CommandCenter.tsx` — add debug banner
5. `frontend/index.css` — add `.debug-strip` styles
6. `make test`

---

## Verification commands (post-implementation)

```bash
# Docker mode — full stack test
docker compose down -v   # clean slate
docker compose build
docker compose up -d

sleep 10  # wait for startup
curl -s http://localhost:8000/api/trade-log/diagnostics | python3 -m json.tool
# Expected: {"redis_key_count": 0, "sqlite_total": 0, "last_response": {...}}
# NOT: {"sqlite_error": "..."}

# Run smoke test inside executor container
docker compose exec executor_agent sh -c "SMOKE_TEST=1 AGENT=executor python scripts/run_agent.py" &
sleep 5
curl -s http://localhost:8000/api/trade-log/diagnostics | python3 -m json.tool
# Expected: "sqlite_total": 1

# Frontend debug banner
npm run dev
# Open http://localhost:5173
# Debug strip should appear at top: "Trades: 1 (sqlite)"  or  "Trades: 1 (redis)"

# Local mode — confirm nothing broken
PYTHONPATH=src python -m dashboard_api.main &
curl -s http://localhost:8000/api/trade-log | python3 -m json.tool | grep count
```
