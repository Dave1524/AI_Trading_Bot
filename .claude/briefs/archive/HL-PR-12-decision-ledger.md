# PR Title
HL-PR-12: Decision Ledger (Backtest Run Storage + Trade Ledger)

## Description
Implement `src/storage/run_store.py` — SQLite-backed storage for backtest run artifacts. Each run stores a config snapshot (JSON), code version (git SHA), data hashes (manifest SHA-256 list), metric summary (JSON), equity curve CSV path, and trade ledger CSV path. WAL mode is enabled for concurrent reads during live paper runs. `RunStore` provides `start_run`, `end_run`, `get_run`, and `list_runs` operations, enabling reproducible comparison across parameter sweeps and data versions. This is the "decision ledger" that makes walk-forward backtests auditable.

## Acceptance Criteria
1. `runs` table schema: `id INTEGER PRIMARY KEY, started_at REAL, config_json TEXT, code_version TEXT, data_hash TEXT, metrics_json TEXT, equity_csv_path TEXT, trade_ledger_csv_path TEXT, status TEXT`.
2. `start_run(config_dict, code_version, data_hash) → int` inserts a row with `status='running'`; returns `run_id`.
3. `end_run(run_id, metrics_dict, equity_csv_path, trade_ledger_csv_path=None)` updates row: `status='complete'`, populates `metrics_json` and paths.
4. `get_run(run_id) → dict` returns all fields with `config_json` and `metrics_json` deserialized to Python dicts.
5. `list_runs(limit=20) → list[dict]` returns most recent runs descending by `started_at`.
6. SQLite WAL mode enabled via `PRAGMA journal_mode=WAL` on `initialize()`.
7. `tests/unit/test_hl_run_store.py` passes with an in-memory SQLite DB (`:memory:`).

## Files to Change / Create
**Create:**
- `src/storage/run_store.py` — `RunStore(db_path: str)`: `initialize()`, `start_run(...) → int`, `end_run(...)`, `get_run(run_id) → dict`, `list_runs(limit=20) → list[dict]`
- `tests/unit/test_hl_run_store.py` — in-memory DB; full CRUD round-trip

## Test Plan
- **Unit:** `tests/unit/test_hl_run_store.py`
  - `start_run()` → assert returns integer `run_id > 0`; assert `status == 'running'`
  - `end_run()` → assert `status == 'complete'`; assert `metrics_json` round-trips to dict
  - `get_run()` → assert `config_json` returned as dict (not string)
  - `list_runs(limit=3)` with 5 runs → assert returns 3 most recent
  - Assert WAL mode enabled: `PRAGMA journal_mode` returns `'wal'`
  - Assert `get_run()` on non-existent ID raises `KeyError`

## Risk Notes (§6)
- `data_hash` must include the SHA-256 from each raw file manifest (produced by HL-PR-04). Without this, a run could use stale data while appearing identical to a fresh-data run, leading to erroneous parameter snooping.
- Do not store private keys or API secrets in `config_json`. Sanitize before insert (filter keys matching `*key*`, `*secret*`, `*token*`).

## Links to Relevant PLAN Sections
- §9 Storage plan: "Backtests: Run artifacts: config, code version, data hashes, metrics, equity curve, trade ledger"
- §7 Validation requirements: "store params per run"; "no peeking" (OOS split)
- §2 Repo structure: `storage/run_store.py`
- Immediate next step: decision ledger
