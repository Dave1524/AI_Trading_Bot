# Brief: MAE/MFE + R-multiple post-trade instrumentation

**Spec:** SPEC-009 S2, S7  **Track:** HL  **Date:** 2026-06-08  **Story:** 01  **Depends on:** none

## Goal

Capture, for every closed HL trade: Maximum Adverse Excursion (MAE), Maximum Favorable Excursion (MFE), realized R-multiple, exit reason, and time-in-trade. Computed by sampling the mark/oracle price path against entry while the position is open and persisted at close. Compute per-setup and per-regime expectancy in R-multiples. This story ships FIRST because it creates the dataset every later exit-tuning story (03 through 08) depends on, and it works on current paper trades even before real stop levels exist (R-unit = configured risk% × capital until Story 03 supplies a true stop distance). Closes: EXIT_ENGINE_REVIEW.md §2 ("most important omission") and hl_exit_engine_feedback.md §4 (deeper net expectancy math).

## Acceptance criteria

- `TradeJournal.open(trade_id, symbol, side, entry_px, entry_ts_ms, capital_usd, risk_pct)` records a new open trade and returns the `JournalEntry`.
- `TradeJournal.sample(trade_id, mark_px)` updates MAE and MFE in-memory (call every executor cycle while position is open); no-ops on unknown `trade_id`.
- `TradeJournal.close(trade_id, exit_px, exit_ts_ms, exit_reason)` computes `realized_R`, `mae_R`, `mfe_R`, `time_in_trade_sec` and persists to SQLite `hl_trade_journal` table; raises `ValueError` if `trade_id` not open.
- R-unit is `entry_px * risk_pct` (USD per unit) when no true stop distance is available; formula is documented in the `JournalEntry` docstring and cites SPEC-009 §S2.
- `mae_R` is always <= 0 (adverse direction); `mfe_R` is always >= 0 (favorable direction); both are normalised by R-unit, not raw USD.
- Schema migration: `hl_fills_repo.initialize` gains an `hl_trade_journal` migration entry; idempotent.
- `get_expectancy_by_setup(db, since_ts)` returns `{setup_id: {count, avg_realized_R, avg_mae_R, avg_mfe_R, win_rate}}`.
- `get_expectancy_by_regime(db, since_ts)` returns `{regime: {count, avg_realized_R, avg_mae_R, avg_mfe_R}}`.
- `GET /hl/journal/summary` API endpoint returns both aggregations (setup + regime) from SQLite; no Redis dependency.
- During ATR warmup when `risk_pct` is the only signal, functions still produce valid (approximate) R values and do not return `None` or crash.
- If `sample()` is called with `mark_px=None` or 0, it is a no-op (fail-safe).
- `TradeJournal` state is in-process; Redis is not used for the live price path (mark_px is read from `hl:features:{symbol}:latest` by the executor, not inside the journal).
- All new columns added via `HL_JOURNAL_MIGRATIONS` (same pattern as `HL_FILLS_MIGRATIONS` — each is a `(col_name, ALTER TABLE)` tuple).

## Files to modify

- `src/storage/schema.py` — add `HL_TRADE_JOURNAL_TABLE` DDL string, `HL_TRADE_JOURNAL_INDEXES`, `HL_JOURNAL_MIGRATIONS` list; export from module.
- `src/storage/hl_fills_repo.py` — add `initialize_journal(db: DatabaseManager) -> None` (creates table + indexes, runs migrations, commits); extend module-level `initialize(db)` to also call `initialize_journal(db)` so startup is one call.
- `src/agents/hl_executor_agent.py` — inject `TradeJournal` instance; call `journal.open()` inside `_apply_fill()` when a NEW position is opened (not a close); call `journal.sample(sym, mark_px)` in `run_cycle()` after `_publish_state()`; call `journal.close()` inside `_apply_fill()` when an EXISTING position is closed (before overwriting `_open_positions`). Read `mark_px` from `features` dict already fetched in `_consume_and_execute`. Pass `exit_reason="reversal_signal"` for signal-driven closes (the only current close path); future stories will pass `"stop_hit"`, `"target_hit"`, etc.
- `src/redis_layer/keys.py` — add helper `hl_journal_summary() -> str` returning `"hl:journal:summary"` (for optional Redis caching in a future story; registered in `KEY_REGISTRY` as `"string"`).
- `src/dashboard_api/routes/hyperliquid.py` — add `GET /hl/journal/summary` route calling `journal_service.get_summary(db, since_ts)`.
- `src/storage/schema.py` — add `HL_TRADE_JOURNAL_TABLE` to `ALL_TABLES` so shared `initialize_all` picks it up.

## Files to create

- `src/exits/__init__.py` — empty package init (the `exits/` package for pure exit-calculation modules; shared with Stories 02/04, which also create this `__init__.py` — idempotent).
- `src/exits/trade_journal.py` — `JournalEntry` dataclass + `TradeJournal` class (see New interfaces).
- `src/storage/journal_repo.py` — thin CRUD layer over `hl_trade_journal` (mirrors style of `hl_fills_repo.py`): `insert_journal_entry`, `get_expectancy_by_setup`, `get_expectancy_by_regime`, `get_journal_entries`.
- `src/dashboard_api/services/hl/journal_service.py` — `get_summary(db, since_ts) -> JournalSummary`; calls both `get_expectancy_by_setup` and `get_expectancy_by_regime`; fail-safe (returns empty on DB error).
- `src/dashboard_api/models/hl_journal_models.py` — `SetupExpectancy`, `RegimeExpectancy`, `JournalSummary` Pydantic models.
- `tests/unit/test_trade_journal.py` — unit tests for `TradeJournal` (see Test plan).
- `tests/unit/test_journal_repo.py` — unit tests for `journal_repo` CRUD (see Test plan).

## New interfaces

```python
# src/exits/trade_journal.py

from __future__ import annotations
from dataclasses import dataclass, field
from domain.types import Side

@dataclass
class JournalEntry:
    """Live state for one open trade.

    R-unit (SPEC-009 §S2): when no hard stop distance is known, R = entry_px * risk_pct.
    This is an approximation that is replaced by the true entry-to-stop distance in Story 03.
    MAE/MFE are measured from entry in R-multiples: excursion_R = (px - entry_px) / r_unit,
    sign-adjusted so MAE <= 0 (adverse) and MFE >= 0 (favorable) regardless of side.
    """
    trade_id: str
    symbol: str
    side: Side
    entry_px: float
    entry_ts_ms: int
    capital_usd: float
    risk_pct: float          # e.g. 0.01 = 1%
    r_unit: float            # = entry_px * risk_pct (USD per unit of base asset)
    mae_px: float = 0.0      # worst unrealized loss in price terms (always <= 0 from entry for LONG)
    mfe_px: float = 0.0      # best unrealized gain in price terms (always >= 0 from entry for LONG)
    sample_count: int = 0

    @property
    def mae_R(self) -> float:
        """SPEC-009 §S2 — MAE in R-multiples; always <= 0."""
        if self.r_unit == 0:
            return 0.0
        raw = (self.mae_px - self.entry_px) if self.side == Side.LONG else (self.entry_px - self.mae_px)
        return min(raw / self.r_unit, 0.0)

    @property
    def mfe_R(self) -> float:
        """SPEC-009 §S2 — MFE in R-multiples; always >= 0."""
        if self.r_unit == 0:
            return 0.0
        raw = (self.mfe_px - self.entry_px) if self.side == Side.LONG else (self.entry_px - self.mfe_px)
        return max(raw / self.r_unit, 0.0)


@dataclass
class ClosedTrade:
    """Immutable record written to hl_trade_journal at close. SPEC-009 §S2, §S7."""
    trade_id: str
    symbol: str
    side: str               # "LONG" | "SHORT" (stored as string for SQLite)
    entry_px: float
    exit_px: float
    entry_ts_ms: int
    exit_ts_ms: int
    time_in_trade_sec: float
    capital_usd: float
    risk_pct: float
    r_unit: float
    realized_R: float       # (exit_px - entry_px) / r_unit, sign-adjusted; SPEC-009 §S2
    mae_R: float            # always <= 0; SPEC-009 §S2
    mfe_R: float            # always >= 0; SPEC-009 §S2
    exit_reason: str        # "reversal_signal" | "stop_hit" | "target_hit" | "time_stop" | "flatten"
    regime: str | None      # from hl:regime:current:{symbol} at close time; None if unavailable
    setup_id: str | None


class TradeJournal:
    """In-process MAE/MFE sampler. Thread-safe via per-symbol lock not required
    (executor is single-threaded per symbol). SPEC-009 §S2.

    Usage:
        journal = TradeJournal(risk_pct=0.01)
        entry = journal.open("t1", "BTC", Side.LONG, entry_px=50000, entry_ts_ms=..., capital_usd=10000)
        journal.sample("t1", mark_px=49000)   # called every cycle
        closed = journal.close("t1", exit_px=51000, exit_ts_ms=..., exit_reason="reversal_signal")
    """
    def __init__(self, risk_pct: float = 0.01) -> None: ...

    def open(
        self,
        trade_id: str,
        symbol: str,
        side: Side,
        entry_px: float,
        entry_ts_ms: int,
        capital_usd: float,
        risk_pct: float | None = None,   # override instance default
        setup_id: str | None = None,
    ) -> JournalEntry: ...

    def sample(self, trade_id: str, mark_px: float | None) -> None:
        """Update MAE/MFE in-place. No-op if trade_id unknown or mark_px invalid."""
        ...

    def close(
        self,
        trade_id: str,
        exit_px: float,
        exit_ts_ms: int,
        exit_reason: str,
        regime: str | None = None,
    ) -> ClosedTrade:
        """Remove from open set; compute realized_R; raise ValueError if trade_id not open."""
        ...

    def open_trade_ids(self) -> list[str]: ...
    def is_open(self, trade_id: str) -> bool: ...
```

```python
# src/storage/journal_repo.py

def insert_journal_entry(db: DatabaseManager, trade: ClosedTrade) -> None:
    """INSERT OR IGNORE into hl_trade_journal; does NOT commit."""
    ...

def get_expectancy_by_setup(
    db: DatabaseManager,
    since_ts: int | None = None,
) -> list[dict]:
    """SELECT setup_id, COUNT(*), AVG(realized_R), AVG(mae_R), AVG(mfe_R),
    SUM(CASE WHEN realized_R > 0 THEN 1 ELSE 0 END)*1.0/COUNT(*) AS win_rate
    FROM hl_trade_journal GROUP BY setup_id; optional WHERE exit_ts_ms >= since_ts."""
    ...

def get_expectancy_by_regime(
    db: DatabaseManager,
    since_ts: int | None = None,
) -> list[dict]:
    """Same aggregation grouped by regime."""
    ...

def get_journal_entries(
    db: DatabaseManager,
    since_ts: int | None = None,
    limit: int = 200,
) -> list[dict]:
    """SELECT * FROM hl_trade_journal ORDER BY exit_ts_ms DESC LIMIT ?"""
    ...
```

```
# SQLite table — add to schema.py as HL_TRADE_JOURNAL_TABLE

CREATE TABLE IF NOT EXISTS hl_trade_journal (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    trade_id        TEXT UNIQUE NOT NULL,
    symbol          TEXT NOT NULL,
    side            TEXT NOT NULL,         -- "LONG" | "SHORT"
    entry_px        REAL NOT NULL,
    exit_px         REAL NOT NULL,
    entry_ts_ms     INTEGER NOT NULL,
    exit_ts_ms      INTEGER NOT NULL,
    time_in_trade_sec REAL NOT NULL,
    capital_usd     REAL NOT NULL,
    risk_pct        REAL NOT NULL,
    r_unit          REAL NOT NULL,
    realized_R      REAL NOT NULL,
    mae_R           REAL NOT NULL,
    mfe_R           REAL NOT NULL,
    exit_reason     TEXT NOT NULL,
    regime          TEXT,                  -- NULL when unavailable
    setup_id        TEXT,
    created_at      REAL NOT NULL
);
```

```
# HL_TRADE_JOURNAL_INDEXES

CREATE INDEX IF NOT EXISTS idx_hl_journal_exit_ts ON hl_trade_journal(exit_ts_ms);
CREATE INDEX IF NOT EXISTS idx_hl_journal_symbol ON hl_trade_journal(symbol);
CREATE INDEX IF NOT EXISTS idx_hl_journal_setup ON hl_trade_journal(setup_id);
CREATE INDEX IF NOT EXISTS idx_hl_journal_regime ON hl_trade_journal(regime);
```

```python
# GET /hl/journal/summary response shape
# src/dashboard_api/models/hl_journal_models.py

class SetupExpectancy(BaseModel):
    setup_id: str
    count: int
    avg_realized_R: float
    avg_mae_R: float
    avg_mfe_R: float
    win_rate: float    # 0..1

class RegimeExpectancy(BaseModel):
    regime: str
    count: int
    avg_realized_R: float
    avg_mae_R: float
    avg_mfe_R: float

class JournalSummary(BaseModel):
    by_setup: list[SetupExpectancy]
    by_regime: list[RegimeExpectancy]
    total_trades: int
    since_ts: int | None

# Route: GET /hl/journal/summary?since_ts=<int_ms>
# Registered in src/dashboard_api/routes/hyperliquid.py
```

## Design notes (rule-based + cited)

**R-unit definition (SPEC-009 §S2):**
Until Story 03 supplies a true entry-to-stop distance, R is approximated as:
```
r_unit = entry_px * risk_pct   # USD per unit of the base asset
```
This means 1R ≈ the dollar loss if price moves `risk_pct` against us from entry.
Documented in `JournalEntry` docstring. Replace with `|entry_px - stop_px|` in Story 03.

**MAE/MFE formulas (EXIT_ENGINE_REVIEW.md §2; SPEC-009 §S2):**
```
# For LONG:
excursion = mark_px - entry_px
MAE_px = min(MAE_px, excursion)   # running minimum (worst adverse)
MFE_px = max(MFE_px, excursion)   # running maximum (best favorable)
mae_R = MAE_px / r_unit           # always <= 0
mfe_R = MFE_px / r_unit           # always >= 0

# For SHORT: flip sign of excursion before applying above
excursion = entry_px - mark_px
```
Initialized: `MAE_px = MFE_px = 0.0` at open (no excursion yet).

**Realized R (SPEC-009 §S2):**
```
realized_R = (exit_px - entry_px) / r_unit    # LONG
realized_R = (entry_px - exit_px) / r_unit    # SHORT
```
Positive = winner in R-terms. Net-of-costs realized_R is computed by Story 04/05 (slippage
and funding deduction); Story 01 stores gross realized_R only. Mark in docstring.

**Expectancy formula (SPEC-009 §S7; EXIT_ENGINE_REVIEW.md §10):**
```
E[R] = avg(realized_R over N trades)
     = Win% × avg_win_R - Loss% × avg_loss_R
```
Positive E[R] is the goal; the 2:1 RR heuristic is NOT used as a gate (replaced by
net expectancy per EXIT_ENGINE_REVIEW.md §10). Story 04 adds cost deductions.

**Regime field (SPEC-009 §S3.1):**
`regime` is read from `hl:regime:current:{symbol}` (JSON, `regime` field; one of
`TRENDING` / `RANGE` / `VOLATILE` from `RegimeClassifierAgent`). Read by the executor
at close time via `redis_ops.string_get(regime_current(symbol))`; parse JSON, extract
`regime` field. Store as string; `None` if key missing or parse error (fail-safe).
This makes the just-shipped Story 231 output the FIRST consumer of `hl:regime:current`.

**Sampling cadence:**
`TradeJournal.sample()` is called once per executor cycle (1s) for every open position,
using `mark_px` already fetched in `_consume_and_execute` (from `hl:features:{symbol}:latest`).
No extra Redis reads needed.

**Failure-safe (SPEC-009 §S9):**
- `sample()` with `None` or `<= 0` mark_px: no-op, no exception.
- `journal.close()` error (e.g. trade_id not found): logged, does NOT crash the executor.
- `insert_journal_entry()` exception: logged, does NOT prevent the executor cycle continuing.
- If `r_unit == 0` (entry_px=0 or risk_pct=0): return 0.0 for all R values; log a warning.

**[VERIFY] items:**
- HL funding interval: confirmed hourly (8h rate paid every 1h per hl_exit_engine_feedback.md §4). Story 04 will model funding deduction from realized_R; Story 01 stores gross only.
- `risk_pct` default (0.01 = 1%) comes from `src/risk/hl_sizing.py` config key `risk_pct`. `GlobalConfig.risk` does NOT have `risk_per_trade_pct`; inject via `hl_config` or a new `risk_config` dict key. [VERIFY before hardcoding: read `config/defaults.yaml` and `HLConfig` — add `risk_pct` key if absent.]
- `max_position_pct` (0.3% per SPEC-000 / 5% in sizing config) is a NOTIONAL cap, orthogonal to `risk_per_trade_pct`. Story 03 reconciles these (SPEC-009 §S4). Story 01 uses `risk_pct` from sizing config only.

## Test plan

### unit: `tests/unit/test_trade_journal.py`

- `test_open_creates_entry`: `journal.open()` returns a `JournalEntry` with correct `r_unit = entry_px * risk_pct`; `is_open()` returns True.
- `test_sample_updates_mae_long`: open LONG at 50000; sample at 49000 (adverse); `mae_R` == -1.0 / r_unit_factor (verify formula).
- `test_sample_updates_mfe_long`: open LONG at 50000; sample at 51000 (favorable); `mfe_R` > 0.
- `test_sample_updates_mae_short`: open SHORT at 50000; sample at 51000 (adverse for short); `mae_R` <= 0.
- `test_sample_noop_on_none_mark`: `sample(trade_id, None)` does not raise; entry unchanged.
- `test_sample_noop_on_zero_mark`: `sample(trade_id, 0.0)` does not raise.
- `test_sample_unknown_trade_id`: does not raise.
- `test_close_computes_realized_R_long`: open LONG at 50000, close at 51000; `realized_R` == positive value; entry removed from `open_trade_ids()`.
- `test_close_computes_realized_R_short`: open SHORT at 50000, close at 49000; `realized_R` > 0.
- `test_close_preserves_mae_mfe`: sample adverse then favorable; close; check `mae_R <= 0`, `mfe_R >= 0`, both on `ClosedTrade`.
- `test_close_unknown_raises`: `journal.close("nonexistent", ...)` raises `ValueError`.
- `test_time_in_trade_sec`: entry_ts_ms and exit_ts_ms 5000ms apart → `time_in_trade_sec == 5.0`.
- `test_r_unit_zero_guard`: `entry_px=0` → r values all 0.0; no exception.
- `test_multiple_symbols_independent`: open BTC and ETH simultaneously; sampling one does not affect the other.

### unit: `tests/unit/test_journal_repo.py`

Fixture pattern: `DatabaseManager(":memory:")` + `initialize_journal(db)` (same as `test_hl_fills_repo.py`).

- `test_initialize_creates_table`: `PRAGMA table_info(hl_trade_journal)` returns all expected columns.
- `test_initialize_idempotent`: call twice, no exception.
- `test_insert_and_get`: insert one `ClosedTrade`; `get_journal_entries` returns it with correct field values.
- `test_insert_idempotent`: same `trade_id` twice → exactly one row (`INSERT OR IGNORE`).
- `test_expectancy_by_setup_empty`: returns `[]` when table empty.
- `test_expectancy_by_setup_win_rate`: insert 2 winners + 1 loser for `"trend_continuation"`; `win_rate == 2/3`.
- `test_expectancy_by_setup_avg_R`: verify `avg_realized_R` arithmetic with known values.
- `test_expectancy_by_regime_groups`: insert TRENDING and RANGE trades; two groups returned.
- `test_since_ts_filter`: insert old and new trades; `since_ts` filters correctly (uses `exit_ts_ms`).
- `test_regime_none_stored_as_null`: `regime=None` stored as SQL NULL; returned as `None` in dict.

### unit: executor integration (add to `tests/unit/test_hl_executor_agent.py`)

- `test_executor_opens_journal_on_fill`: after a successful fill, `journal.is_open(trade_id)` is True.
- `test_executor_samples_journal_each_cycle`: spy on `journal.sample`; after N cycles with open position, called N times.
- `test_executor_closes_journal_on_reversal`: first fill opens LONG; second fill opens SHORT → journal entry closed for the LONG position.

## Do not touch

- `src/contracts/` and any Polymarket agent (HL track boundary).
- `src/risk/hl_limits.py`, `src/risk/hl_sizing.py` (untouched; no R-based portfolio heat until Story 07).
- `src/pre_trade/context.py` — `PreTradeContext.stop_loss` stays 0.0 (Snag #36 is closed in Story 03, not here).
- `src/execution/paper_sim.py` and `src/execution/oms.py` — not modified.
- `src/venues/` — no changes.

## Pre-conditions / notes

- **Story 231 shipped**: `src/agents/regime_classifier_agent.py` writes `hl:regime:current:{symbol}` JSON every 60s. Story 01 is the first consumer of this key (read at `journal.close()` time).
- **Current open-position tracking**: `HLExecutorAgent._open_positions` is a `dict[str, _OpenPosition]` (symbol → `_OpenPosition(symbol, side, size, entry_px)`). A new fill for an existing symbol closes the old position (realized_pnl computed in `_apply_fill` lines 298-301). Story 01 inserts `journal.open()` after `_open_positions[sym]` is set and `journal.close()` in the `if old:` branch before the existing PnL calculation.
- **`mark_px` source**: already fetched as `features = json.loads(raw_features)` in `_consume_and_execute`. Pass into `journal.sample()` directly; no extra Redis read.
- **Trade ID**: `trade_id = f"hl_{sym}_{time.time_ns()}"` (executor line 316). Same ID must be passed to `journal.open()` before `_write_trade_log()`.
- **`risk_pct` injection**: `HLExecutorAgent.__init__` receives `risk_config: dict`. Add `risk_pct = float(risk_config.get("risk_pct", 0.01))` and pass to `TradeJournal(risk_pct=...)`. This matches the existing `hl_sizing.py` config key.
- **`exits/` package**: pure exit-calculation modules live at `src/exits/` (Story 01 trade_journal; Stories 02/04 stop_engine, target_planner, chandelier — they also create `__init__.py`, which is idempotent). Risk gates (Stories 05/07) live in `src/risk/`, execution (06) in `src/execution/`, the journal SQLite repo in `src/storage/`, validation (08) in `src/validation/`. Do not create subpackages beyond `__init__.py` in this story.
- **[VERIFY before hardcoding]**: confirm `risk_pct` key in `config/defaults.yaml` under HL risk section; if absent, add with default `0.01`.
