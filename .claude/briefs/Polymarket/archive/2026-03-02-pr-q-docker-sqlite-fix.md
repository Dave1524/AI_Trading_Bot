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

- `docker-compose.yml` — Add `- sqlite_data:/workspace/data` to `dashboard_api` volumes
- `src/dashboard_api/routes/trade_log.py` — Replace lru_cache with path-guard
- `frontend/views/CommandCenter.tsx` — Add debug banner (DEV only)
- `frontend/index.css` — Add .debug-strip styles

## Files to create

- `tests/unit/test_db_handle_guard.py`

---

## Do not touch

- `src/agents/executor_agent.py`, `config/defaults.yaml`, `frontend/api/client.ts`, `vite.config.ts`
- `src/storage/database.py`, `src/storage/trade_repo.py`

---

## Implementation order

1. docker-compose.yml — add volume mount
2. src/dashboard_api/routes/trade_log.py — replace lru_cache with path-guard
3. tests/unit/test_db_handle_guard.py
4. frontend/views/CommandCenter.tsx — add debug banner
5. frontend/index.css — add .debug-strip styles
6. make test
