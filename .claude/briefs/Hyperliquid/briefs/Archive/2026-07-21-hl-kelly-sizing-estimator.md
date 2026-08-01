# Brief: Live rolling-Kelly position-size estimator (SPEC-009 S4.3 "the learner")
**Spec:** SPEC-009 §4.3 ("Fractional Kelly as an optional cap")  **Track:** HL  **Date:** 2026-07-21
**Notion:** N/A
**Isolation:** branch  **Slug:** hl-kelly-sizing-estimator

## Context (why this brief exists)

SPEC-009 S4.3 already specifies the fractional-Kelly **cap** formula and ships it —
`risk/hl_sizing.py::compute_size_from_stop` has a working `_apply_kelly_cap` /
`_kelly_units` implementation, gated by `fractional_kelly_enabled` /
`kelly_win_rate` / `kelly_avg_win_r` / `kelly_avg_loss_r` in the sizing config
dict. The spec text is explicit that this is only half the feature:

> "Kelly sizing requires statistically significant win/loss data (minimum 100
> trades per setup [VERIFY]). Before that data exists, `fractional_Kelly_cap = ∞`
> (disabled). **Story 03 provides the infrastructure; the learner enables Kelly
> when the data gate passes.**" (SPEC-009 §4.3)

"The learner" was never built — `kelly_win_rate` / `kelly_avg_win_r` /
`kelly_avg_loss_r` are static YAML values today (absent, so the cap stays
disabled forever). This brief builds the missing piece: a component that
estimates those three values from the strategy's own recent realized trades
and feeds them into the existing, already-tested formula. No changes to
`hl_sizing.py`'s math — verified algebraically identical to the spec formula:

```
b = avg_win_R / avg_loss_R
kelly_f = (b*p - (1-p)) / b  ==  (p*avg_win_R - (1-p)*avg_loss_R) / avg_win_R
```

(External grounding: QuantConnect's "Kelly Criterion SMA Crossover" strategy —
1Y Sharpe 1.26, 27% 5Y drawdown — uses the identical pattern: size from a
Kelly fraction estimated from the strategy's own last-40-trades win rate /
avg win-loss. This brief adapts that pattern to the codebase's existing
per-setup `kelly_min_trades` gate rather than importing anything external.)

## Acceptance criteria

1. A new pure function turns an ordered list of `realized_R` values into
   `KellyStats(win_rate, avg_win_r, avg_loss_r, count)` — `avg_loss_r` is a
   **positive magnitude** (the sign convention `compute_size_from_stop`
   requires; do NOT reuse `journal_repo.get_scorecard_rows`'s `avg_loss_R`
   column as-is — that one is signed negative and would silently invert the
   Kelly fraction if fed straight in).
2. Returns `None` (not zero/NaN) when: fewer than `kelly_min_trades` samples
   are available, OR there are zero winners, OR there are zero losers (the
   `b = avg_win/avg_loss` ratio is undefined) — matching `hl_sizing.py`'s
   existing "`None` disables" contract, so an under-sampled setup is
   observably inert, not silently wrong.
3. The estimator uses a **rolling window**: only the most recent
   `kelly_min_trades` closed trades for that `setup_id` (not all-time
   history) — so the estimate adapts as a strategy's edge drifts, rather than
   being diluted forever by its earliest (often worst) trades.
4. Only `variant='live'` rows count (excludes `shadow_trail` and any
   backtest `run_id`-tagged rows — matches the existing convention in
   `journal_repo.py`), and the same churn filter every other attribution
   query in this file already applies (`_CHURN_EXIT_REASON` /
   `DEFAULT_CHURN_MIN_HOLD_SEC`) is reused, not reimplemented.
5. `HLRiskAgent._sizing_config` populates `fractional_kelly_enabled=True` +
   the three `kelly_*` keys **only when** (a) a new config toggle
   `kelly_estimation_enabled` is `True`, AND (b) the estimator returns
   non-`None` stats for that signal's `setup_id`. In every other case the
   sizing config is byte-identical to today's output — this is a strict
   opt-in addition, zero behavior change while `kelly_estimation_enabled`
   stays at its default (`False`).
6. The SQLite read is throttled per `setup_id` (config
   `kelly_refresh_interval_sec`, default 60s) and wrapped fail-safe — a query
   exception logs a warning and yields `None` (falls back to today's
   fixed-fractional sizing), never raises, never blocks the 1s risk-agent
   cycle on every tick.
7. `HLRiskAgent` accepts an optional `db: DatabaseManager | None = None`
   constructor param (default `None` — no behavior change, no DB access,
   feature inert) so it can read `hl_trade_journal`; `scripts/run_hl.py`
   passes the already-constructed `db` instance through (mirrors how
   `HLExecutorAgent(db=db)` is already wired one call site above).

## SOLID mapping

| Principle | How satisfied | Key file |
|---|---|---|
| S — SRP | `hl_kelly_estimator.py` does one thing: series → `KellyStats`/`None`. `journal_repo.get_recent_realized_r` does one thing: fetch the ordered series. `HLRiskAgent` only orchestrates (delegates, doesn't compute). | `src/risk/hl_kelly_estimator.py`, `src/storage/journal_repo.py` |
| O — OCP | `hl_sizing.py`'s Kelly-cap formula is untouched; this brief only supplies better *inputs* to an existing extension point (`kelly_win_rate`/`kelly_avg_win_r`/`kelly_avg_loss_r`) it was already designed to accept. | `src/risk/hl_sizing.py` (unmodified) |
| L — LSP | N/A — no new subtype/hierarchy introduced. | — |
| I — ISP | `KellyStats` exposes exactly the 3 fields `compute_size_from_stop` consumes, nothing more. | `src/risk/hl_kelly_estimator.py` |
| D — DIP | `HLRiskAgent` depends on `journal_repo`'s module-level functions over the `DatabaseManager` abstraction (same pattern as `hl_fills_repo` elsewhere), never on `sqlite3` directly; `db` is an optional dependency so the agent stays constructible/testable without one. | `src/agents/hl_risk_agent.py` |

## Architecture layer map

| File | Layer | Depends on |
|---|---|---|
| `src/risk/hl_kelly_estimator.py` | domain/policy (risk) | nothing (pure function + dataclass) |
| `src/storage/journal_repo.py` (new fn) | adapter (persistence) | `storage.database.DatabaseManager` |
| `src/agents/hl_risk_agent.py` | agent (orchestration) | `risk.hl_kelly_estimator`, `storage.journal_repo` |
| `config/defaults.yaml` | config | — |
| `scripts/run_hl.py` | entrypoint/wiring | `agents.hl_risk_agent` |

## Files to modify

- `src/storage/journal_repo.py` — add `get_recent_realized_r(db, setup_id, n, variant="live", min_hold_sec=DEFAULT_CHURN_MIN_HOLD_SEC) -> list[float]`: `SELECT realized_R FROM hl_trade_journal WHERE setup_id = ? AND variant = ? AND NOT (churn filter) ORDER BY exit_ts_ms DESC LIMIT ?`. Compose the WHERE by extending `_attribution_where`'s output with an explicit `setup_id = ?` clause (do not duplicate the churn-filter SQL fragment).
- `src/agents/hl_risk_agent.py` —
  - constructor: add `db: DatabaseManager | None = None`; store `self._db`; add `self._kelly_cache: dict[str, tuple[float, KellyStats | None]] = {}`.
  - add `_kelly_stats_for(self, setup_id: str) -> KellyStats | None` (gate on `db is None` / `kelly_estimation_enabled`, throttle via `_kelly_cache`, try/except around the DB read + estimate, log at INFO on first `None → populated` transition per setup).
  - `_sizing_config(self, stop_plan: StopPlan, setup_id: str) -> dict` — add `setup_id` param; after existing `setdefault` calls, call `_kelly_stats_for` and populate the three `kelly_*` keys + `fractional_kelly_enabled=True` only when stats are non-`None` (per AC #5).
  - update the one call site in `_size_signal`: `self._sizing_config(stop_plan, signal.setup_id)`.
- `config/defaults.yaml` (`hyperliquid.exits.sizing` block) — add two keys next to the existing `kelly_min_trades`:
  ```yaml
  kelly_estimation_enabled: false   # master toggle for the live estimator (this brief); independent of
                                     # fractional_kelly_enabled, which stays the static all-off fallback
  kelly_refresh_interval_sec: 60.0  # throttle for the SQLite read off the risk agent's 1s critical path
  ```
- `scripts/run_hl.py` — pass `db=db` into the existing `HLRiskAgent(...)` construction (line ~123; `db` is already constructed at line 103, one call site above).

## Files to create

- `src/risk/hl_kelly_estimator.py` — `KellyStats` dataclass + `estimate_kelly_stats(realized_r_series: list[float], min_trades: int) -> KellyStats | None`.
- `tests/unit/test_hl_kelly_estimator.py` — pure-function tests: below-threshold → `None`; all-winners / all-losers → `None`; exact-threshold with a mix → correct `win_rate` / positive `avg_win_r` / positive `avg_loss_r`; series longer than `min_trades` uses only the most-recent window (order-dependence test).
- `tests/unit/test_hl_journal_repo_recent_r.py` — `get_recent_realized_r`: filters by `setup_id`; excludes `variant != 'live'` rows; excludes sub-floor `reversal_signal` churn; respects `ORDER BY exit_ts_ms DESC LIMIT n`.
- `tests/unit/test_hl_risk_agent_kelly.py` — `HLRiskAgent` wiring: `:memory:` DB seeded with N synthetic journal rows for one `setup_id` → `_sizing_config` returns Kelly-populated dict at `N >= kelly_min_trades`, unmodified dict at `N - 1`; `kelly_estimation_enabled=False` (the shipped default) stays unmodified even with 500 seeded rows; a second `_sizing_config` call inside the throttle window does not re-hit the DB (mock/spy `journal_repo.get_recent_realized_r` call count == 1).

## New interfaces

```python
# src/risk/hl_kelly_estimator.py
@dataclass
class KellyStats:
    win_rate: float
    avg_win_r: float    # positive
    avg_loss_r: float   # positive magnitude — NOT signed like get_scorecard_rows.avg_loss_R
    count: int

def estimate_kelly_stats(realized_r_series: list[float], min_trades: int) -> KellyStats | None: ...
```

```python
# src/storage/journal_repo.py
def get_recent_realized_r(
    db: DatabaseManager,
    setup_id: str,
    n: int,
    variant: str | None = "live",
    min_hold_sec: float | None = DEFAULT_CHURN_MIN_HOLD_SEC,
) -> list[float]: ...
```

## Implementation order

1. `hl_kelly_estimator.py` + its unit tests (pure, no DB/agent dependency — fastest feedback loop).
2. `journal_repo.get_recent_realized_r` + its unit tests (DB adapter, `:memory:` fixture matching `test_hl_journal_repo.py`'s existing pattern).
3. `config/defaults.yaml` two new keys + confirm `test_hl_sizing_config.py`-style round-trip (extend that file or note it already covers `sizing_config()` being a passthrough dict).
4. `HLRiskAgent` wiring (constructor `db` param, `_kelly_cache`, `_kelly_stats_for`, `_sizing_config` signature change, call-site update) + its unit tests.
5. `scripts/run_hl.py` one-line wiring change.

## Test plan

- unit: `make test-hl` — all four new/modified test files above, plus confirm no existing `hl_sizing`/`hl_risk_agent` test regresses from the `_sizing_config` signature change (grep call sites in tests before editing).
- integration: none required — no new Redis keys, no cross-agent contract change (schema audit below confirms zero new Redis surface).
- harness: not required to merge this brief — `kelly_estimation_enabled` ships `false`, so live/paper behavior is unchanged. Before flipping it to `true` in `config/defaults.yaml` (a separate, later change), run `python scripts/run_backtest.py --strategy <id> --source archive` with the flag on vs. off and confirm the Kelly-capped run does not reduce net-R relative to today's fixed-fractional sizing — state that comparison's result explicitly when that follow-up lands.

## Documentation updates

- `memory/interfaces.md` — append `risk/hl_kelly_estimator.py` (`KellyStats`, `estimate_kelly_stats`) and `storage/journal_repo.py::get_recent_realized_r` entries, ISO-dated.
- `Docs/Architecture_Specs/SPEC-009-HL-Exit-Engine.md` §4.3 — note that "the learner" (previously an open TODO) is now implemented, off by default pending the harness A/B above.
- DOC-004 implementation log entry on `/finish`.
- DOC-009 lessons learned — only if the harness A/B (once run) surfaces something non-obvious.
- Notion: N/A (no task linked).

## Do not touch

- `src/risk/hl_sizing.py` — the Kelly-cap formula is already correct (verified algebraically against SPEC-009 §4.3 above); this brief only supplies inputs, never touches the calculator.
- No SDK imports outside `src/venues/*/`, `src/redis_layer/`, or `src/llm/adapters/`.
- No new Redis keys/streams — this feature is entirely SQLite (`hl_trade_journal`, already-existing table) + in-process cache.
- Polymarket `risk/position_sizing.py` — a different Kelly implementation (`kelly_fraction(probability, odds_payout)`) for a different track; do not unify or cross-import.

## Pre-conditions / notes

- Confirmed via `SELECT` schema read: `hl_trade_journal` already has every column this brief needs (`realized_R`, `setup_id`, `variant`, `exit_ts_ms`, `time_in_trade_sec`, `exit_reason`) — no migration required.
- Confirmed via `config/defaults.yaml` + `tests/unit/test_hl_sizing_config.py`: `fractional_kelly_enabled` / `fractional_kelly_fraction` / `kelly_min_trades` already exist in the YAML schema and already round-trip through `HyperliquidConfig.sizing_config()` — this brief adds exactly two new keys (`kelly_estimation_enabled`, `kelly_refresh_interval_sec`) to that same block, nothing else.
- `kelly_min_trades: 100` per setup is a real bar — some lower-volume setups (e.g. `v_reversal`, `funding_carry`) may not have 100 live trades yet. It is EXPECTED that `_kelly_stats_for` returns `None` (and thus the sizing config is unchanged) for those setups for a long time; that is correct behavior per SPEC-009 §4.3, not a bug to chase.
- Schema audit: this brief introduces **zero** new Redis keys/streams and **zero** new SQLite columns/tables — only a new SELECT query against an existing table and two new YAML keys under an existing config block. Audit passes trivially.
- Rolling-vs-all-time window is an explicit design choice (AC #3) where SPEC-009 §4.3 is silent; documented rationale above. If a future review prefers all-time, that is a one-line change inside `estimate_kelly_stats`'s caller (slice the series differently), not a reopening of this brief's architecture.
