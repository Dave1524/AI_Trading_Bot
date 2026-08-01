# Brief: HL-PR-12 Decision Ledger (Backtest Run Storage)
**Spec:** N/A  **Date:** 2026-03-09

## Acceptance criteria
1. `runs` table schema: `id INTEGER PRIMARY KEY, started_at REAL, config_json TEXT, code_version TEXT, data_hash TEXT, metrics_json TEXT, equity_csv_path TEXT, trade_ledger_csv_path TEXT, status TEXT`.
2. `start_run(config_dict, code_version, data_hash) → int` inserts a row with `status='running'`; returns `run_id`.
3. `end_run(run_id, metrics_dict, equity_csv_path, trade_ledger_csv_path=None)` updates row: `status='complete'`, populates `metrics_json` and paths.
4. `get_run(run_id) → dict` returns all fields with `config_json` and `metrics_json` deserialized to Python dicts.
5. `list_runs(limit=20) → list[dict]` returns most recent runs descending by `started_at`.
6. SQLite WAL mode enabled via `PRAGMA journal_mode=WAL` on `initialize()`.
7. `tests/unit/test_hl_run_store.py` passes with an in-memory SQLite DB (`:memory:`).

## Files to modify
_(none — no existing files need changes)_

## Files to create
- `src/storage/run_store.py` — `RunStore(db_path: str)` standalone class; `initialize()`, `start_run()`, `end_run()`, `get_run()`, `list_runs()`. Uses its own `sqlite3.connect()` — does NOT use `DatabaseManager` or `schema.py` (keeps backtest storage separate from agent storage). WAL + WAL-synchronous=NORMAL. Sanitizes config_dict before JSON serialize (drops keys matching `*key*`, `*secret*`, `*token*` case-insensitive).
- `tests/unit/test_hl_run_store.py` — in-memory DB; full CRUD round-trip per AC test plan below.

## New interfaces
```
RunStore(db_path: str)
  .initialize() → None
    # CREATE TABLE IF NOT EXISTS runs (...); PRAGMA journal_mode=WAL
  .start_run(config_dict: dict, code_version: str, data_hash: str) → int
    # sanitize config_dict; json.dumps; INSERT; returns lastrowid; status='running'
  .end_run(run_id: int, metrics_dict: dict, equity_csv_path: str, trade_ledger_csv_path: str | None = None) → None
    # UPDATE runs SET status='complete', metrics_json=?, equity_csv_path=?, trade_ledger_csv_path=? WHERE id=?
  .get_run(run_id: int) → dict
    # SELECT *; raises KeyError if not found; deserialize config_json → dict, metrics_json → dict | None
  .list_runs(limit: int = 20) → list[dict]
    # SELECT * ORDER BY started_at DESC LIMIT ?; deserializes config_json + metrics_json
```

## Test plan
- `test_start_run_returns_positive_int` — assert run_id is int > 0; get_run shows status='running'
- `test_end_run_sets_complete` — end_run; get_run → status='complete', metrics dict round-trips
- `test_get_run_config_is_dict` — config_json returned as dict (not string)
- `test_list_runs_limit` — insert 5 runs; list_runs(limit=3) → exactly 3 items, most recent first
- `test_wal_mode_enabled` — PRAGMA journal_mode after initialize() → 'wal'
- `test_get_run_missing_raises_key_error` — get_run(99999) raises KeyError
- `test_config_sanitized` — pass config with 'api_key', 'secret', 'token' keys → get_run config dict lacks those keys
- `test_end_run_without_trade_ledger` — trade_ledger_csv_path=None → field is None in get_run

## Do not touch
- `src/storage/database.py` — RunStore is standalone, not a DatabaseManager subclass
- `src/storage/schema.py` — runs table DDL lives only in run_store.py
- `src/storage/trade_repo.py`, `strategist_repo.py`, `raw_writer.py` — unrelated
- All Polymarket agent files (no cross-track changes)
- `config/` files — no config schema changes needed

## Pre-conditions / notes
- `src/storage/__init__.py` exists; no changes needed unless it needs a re-export (unlikely — callers can import directly from `storage.run_store`).
- `DatabaseManager` uses `PRAGMA journal_mode=WAL` per-connection in `_get_connection()`; `RunStore` must do the same on `initialize()` (and again on each new connection if using thread-local, but for simplicity a single-thread model is fine for backtest use).
- `started_at` should be `time.time()` (UNIX float), matching convention of other SQLite tables in the project.
- `data_hash` field stores a free-text SHA-256 string (or comma-joined list of manifest SHA-256s from HL-PR-04 raw writer). Just store as TEXT — no validation in RunStore.
- Key sanitisation: before json.dumps(config_dict), filter out any key where `any(word in k.lower() for word in ("key", "secret", "token"))`. Operate on a shallow copy to avoid mutating caller's dict.
- `metrics_json` may be NULL (before `end_run` is called); `get_run` should return `None` for `metrics` if column is NULL.
- Tests use `:memory:` — pass directly to `RunStore(":memory:")`.
