# Brief: HL Fills SQLite Persistence
**Spec:** N/A  **Date:** 2026-03-15

## Acceptance criteria
1. Every OMS paper fill is written to SQLite `hl_fills` table (in addition to existing Redis write).
2. Fills survive agent restart — no data lost to Redis eviction.
3. `DatabaseManager` instance is created in `run_hl.py`, pointed at `data/hl_trading.db` (separate from Polymarket's DB), and passed through to OMS.
4. `hl_fills_repo.initialize(db)` creates the `hl_fills` table idempotently.
5. `GET /api/hl/fills` returns persisted fills (paginated, filterable by since_ts).
6. `GET /api/hl/fills/summary` returns aggregate stats (total fills, by symbol, by setup, avg slippage_bps).
7. All new code is fail-safe: a SQLite write error must never block or crash the OMS gate chain.
8. Unit tests cover: table creation, insert, get_hl_fills (filter + limit), by_symbol, by_setup, summary, OMS-with-db path.

## Files to modify
- `src/storage/schema.py` — Add `HL_FILLS_TABLE` DDL string and `HL_FILLS_INDEXES` list as module-level exports (do NOT add to `ALL_TABLES` / `ALL_INDEXES` — HL uses its own init)
- `src/execution/oms.py` — Add `db: DatabaseManager | None = None` to `__init__`; store as `self._db`; call `hl_fills_repo.insert_hl_fill(self._db, ...)` + `self._db.commit()` inside the existing `_write_trade_log()` try/except (after Redis write)
- `src/agents/hl_agent.py` — Add `db: DatabaseManager | None = None` to `__init__`; store and pass to `OrderManagementSystem(... db=db)`
- `scripts/run_hl.py` — Import `DatabaseManager` + `hl_fills_repo`; after Redis init, create `DatabaseManager("data/hl_trading.db")`, call `hl_fills_repo.initialize(db)`, pass `db=db` to `HLTradingAgent`
- `src/dashboard_api/routes/hyperliquid.py` — Add two new GET routes (`/api/hl/fills`, `/api/hl/fills/summary`); import `hl_fills_repo` + `DatabaseManager`; use `_get_hl_db()` helper (same pattern as `_get_storage_db()` in routes/trade_log.py)

## Files to create
- `src/storage/hl_fills_repo.py` — HL fills CRUD + table init (see New interfaces below)
- `tests/unit/test_hl_fills_repo.py` — Unit tests for all repo functions + OMS-with-db integration

## New interfaces

```python
# src/storage/schema.py (additions — module-level exports only)
HL_FILLS_TABLE: str    # CREATE TABLE IF NOT EXISTS hl_fills (...)
HL_FILLS_INDEXES: list[str]

# hl_fills table columns:
#   id           INTEGER PRIMARY KEY AUTOINCREMENT
#   trade_id     TEXT UNIQUE NOT NULL
#   ts           INTEGER NOT NULL          -- filled_ts unix ms
#   symbol       TEXT NOT NULL
#   side         TEXT NOT NULL             -- "LONG" / "SHORT"
#   size         REAL NOT NULL
#   fill_px      REAL NOT NULL
#   slippage_bps REAL NOT NULL DEFAULT 0.0
#   setup_id     TEXT NOT NULL
#   confidence   REAL NOT NULL
#   exchange_ts  INTEGER NOT NULL
#   capital_usd  REAL NOT NULL
#   pnl_usd      REAL                      -- NULL until position closes
#   created_at   REAL NOT NULL             -- time.time() at insert

# src/storage/hl_fills_repo.py
initialize(db: DatabaseManager) → None
    # Creates hl_fills table + indexes idempotently; safe to call on every startup.

insert_hl_fill(db: DatabaseManager, fill_dict: dict) → None
    # INSERT OR IGNORE; fill_dict keys match hl:trade_log hash fields from OMS:
    #   trade_id, symbol, side, size, fill_px, slippage_bps, setup_id,
    #   confidence, exchange_ts, filled_ts (→ ts), capital_usd
    # Does NOT call db.commit() — caller is responsible.

get_hl_fills(db: DatabaseManager, since_ts: int | None = None, limit: int = 100) → list[dict]
    # SELECT * ORDER BY ts DESC LIMIT limit; optional WHERE ts >= since_ts
    # Returns list of row dicts (all column names as keys).

get_hl_fills_by_symbol(db: DatabaseManager, since_ts: int | None = None) → list[dict]
    # SELECT symbol, COUNT(*) fills, AVG(slippage_bps) avg_slip, SUM(pnl_usd) pnl
    # GROUP BY symbol; optional since_ts filter.

get_hl_fills_by_setup(db: DatabaseManager, since_ts: int | None = None) → list[dict]
    # SELECT setup_id, COUNT(*) fills, AVG(slippage_bps) avg_slip, SUM(pnl_usd) pnl
    # GROUP BY setup_id; optional since_ts filter.

get_hl_performance_summary(db: DatabaseManager, since_ts: int | None = None) → dict
    # Returns {total_fills, avg_slippage_bps, total_pnl_usd, by_symbol, by_setup}
    # by_symbol = get_hl_fills_by_symbol(); by_setup = get_hl_fills_by_setup()

# src/dashboard_api/routes/hyperliquid.py additions
GET /api/hl/fills?since_ts=<int>&limit=<int>  → list[dict]
    # Calls get_hl_fills(db, since_ts, limit). Returns [] if db unavailable.
GET /api/hl/fills/summary?since_ts=<int>       → dict
    # Calls get_hl_performance_summary(db, since_ts). Returns empty summary if db unavailable.
```

## Test plan
- `tests/unit/test_hl_fills_repo.py`:
  - `test_initialize_creates_table` — create in-memory DB, call initialize(), verify table exists via PRAGMA
  - `test_insert_and_get` — insert one fill_dict, get_hl_fills(), assert all fields round-trip
  - `test_insert_idempotent` — insert same trade_id twice, assert only one row (INSERT OR IGNORE)
  - `test_get_since_ts_filter` — insert two fills at different ts, assert filter works
  - `test_get_limit` — insert 5 fills, get with limit=2, assert len==2
  - `test_by_symbol_grouping` — insert fills for BTC and ETH, assert by_symbol returns two groups
  - `test_by_setup_grouping` — insert fills for two setup_ids, verify aggregation
  - `test_performance_summary_structure` — assert top-level keys present
  - `test_oms_writes_to_sqlite` — construct OMS with in-memory DB, call _write_trade_log via submit() with a real PaperFillResult mock; assert fill appears in get_hl_fills()
  - `test_oms_sqlite_error_doesnt_crash` — construct OMS with a DB pointing at read-only path; verify submit() still returns FillResult (fail-safe)

## Do not touch
- `src/storage/trade_repo.py` — Polymarket fills repo; HL fills are in a separate module
- `src/storage/database.py` — No changes; DatabaseManager is used as-is
- `ALL_TABLES` / `ALL_INDEXES` in schema.py — HL tables are NOT added here; initialized separately via `hl_fills_repo.initialize()`
- `src/backtest/` — backtest is out of scope
- `src/venues/hyperliquid/exchange_client.py` — live order path not touched
- Any Polymarket agent or dashboard route

## Pre-conditions / notes
- OMS._write_trade_log() currently writes these Redis hash fields: trade_id, symbol, side, size, fill_px, slippage_bps, reject_reason, setup_id, confidence, exchange_ts, filled_ts, capital_usd — all 12 fields map directly to hl_fills columns (reject_reason is not stored; filled_ts → ts).
- `DatabaseManager` uses thread-local connections + WAL mode — safe for async agent (single thread) and concurrent dashboard reads from separate thread.
- DB path `data/hl_trading.db`: `DatabaseManager._ensure_directory()` already creates the parent dir — no mkdir needed in run_hl.py.
- The `_get_hl_db()` helper in the dashboard route should follow the same guard pattern as `_get_storage_db()` in `routes/trade_log.py` (path-guard, no lru_cache).
- Import pattern in storage: `from storage.hl_fills_repo import initialize, insert_hl_fill, ...` (PYTHONPATH=src).
- Import in oms.py: use `TYPE_CHECKING` guard if needed to avoid circular import, but `storage.database` does not import from `execution` so a direct import is safe.
- `pnl_usd` is NULL at insert time (position not yet closed); a future PR will add a position-close event that updates this column.
