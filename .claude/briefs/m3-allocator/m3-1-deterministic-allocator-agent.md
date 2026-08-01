# Brief: M3.1 — Rules-first allocator agent (regime/metrics → active set + weights)
**Track:** Hyperliquid  **Date:** 2026-06-15  **Type:** North Star M3 — core (the writer)
**Epic:** [M3](https://app.notion.com/p/37b8d7681ede816fa55ee7db45296de2) · story [M3.1](https://app.notion.com/p/37b8d7681ede817888fce09f7ee12df9) · plan: [`README.md`](README.md)
**Depends on:** m3-0 (merged). **Parallel-safe with:** m3-3 (disjoint files). **Files are disjoint from the m3-4/m3-2 track.**

## Why
> *As the operator, I want a deterministic allocator that picks the active strategy set + capital weights from regime/metrics, so that I run a real portfolio with no AI yet.* — M3.1

Today strategies are a hardcoded list (`HLTAAgent._strategies`, `src/agents/hl_ta_agent.py:106`) all competing for one capital pool with no notion of "which has edge right now." M3.1 adds the **portfolio manager**: a slow-loop agent that reads each symbol's regime and recent per-strategy expectancy and publishes an **active set + capital weights** the kernel consumes. Rules-first, **fully deterministic and auditable** (Vision §4.1, §6). It is the permanent **fallback floor** beneath the future AI allocator.

## What (the task)
1. **Pure allocation function** — `src/allocator/deterministic.py`:
   `compute_allocation(regime_by_symbol: dict[str, str], metrics: dict[str, dict], config: dict) -> AllocationConfig`
   - **Step 1 — active set from the regime floor.** Pick the dominant regime across symbols (or per-portfolio; see fork) and look it up in `allocator_regime_rules` (from m3-0 config). That regime's `setup_id` list is the **base active set**. `VOLATILE → []` (no entries), `unknown`/missing → all three (floor).
   - **Step 2 — weights from metrics (the tilt).** For each active `setup_id`, start at base weight 1.0 and **tilt by recent expectancy** — a deterministic monotonic function of the per-(setup_id, regime) scorecard metric (use `avg_realized_R`, or `risk_score` normalized to a multiplier). Clamp the multiplier to a bounded band (e.g. `[0.5, 1.5]`). Strategies with `count < min_sample` get the neutral multiplier 1.0 (don't chase low-sample luck — Vision §10).
   - **Step 3 — normalize + floors.** Apply `allocator_min_weight_floor`: drop any strategy whose normalized weight falls below the floor (deactivate it rather than starve it — guards fragmentation), then renormalize. Enforce `allocator_max_concurrent_strategies` by keeping the top-N by weight. Emit `active`, `weights`, `families` (via `resolve_families`), `regime_by_symbol`, `source="deterministic"`.
   - Pure: no Redis, no DB, no clock. `ts_ms` is passed in. Deterministic — same inputs, same output.
2. **The agent** — `src/agents/hl_allocator_agent.py` (extends `BaseAgent`, slow loop):
   - Mirror `RegimeClassifierAgent` (`src/agents/regime_classifier_agent.py`): `_get_cycle_interval_sec()` returns `allocator_interval_sec` (default 300); `run_cycle()` is the unit of work; heartbeat handled by `BaseAgent`.
   - `run_cycle()`: if `allocator_enabled` is False → publish a **floor config** (so the key always reflects intended state) and return. Else: read `hl:regime:current:{symbol}` per symbol (reuse the parse shape from `HLRiskAgent._read_regime`, `src/agents/hl_risk_agent.py:570`), read per-strategy metrics from the journal (see Where), call `compute_allocation`, publish `AllocationConfig.to_json()` to `hl_allocator_config()`.
   - **Auditable:** log each cycle's `(regime_by_symbol, metrics summary, chosen active set + weights)` at INFO, and optionally push to a decisions stream (out of scope unless cheap — a structured log line is enough for M3).
   - Data-staleness aware: if `is_data_fresh` is False, skip (mirror `RegimeClassifierAgent.run_cycle`).
3. **Wire into `run_hl.py`** — after the executor (`scripts/run_hl.py:236`+, beside `RegimeClassifierAgent`), construct `HLAllocatorAgent` with `risk_config=_DEFAULT_RISK_CONFIG` + the SQLite db handle + redis client, and spawn its daemon thread in `_run_decomposed_stack`. Construct only when the stack runs (not in `--pipeline-only`).

## Where (integration points — verified)
- **Slow-loop template:** `src/agents/regime_classifier_agent.py` (cadence via `_get_cycle_interval_sec`, publish-only, `is_data_fresh` guard, `BaseAgent` heartbeat). Copy this shape.
- **Regime read:** key `hl:regime:current:{symbol}` via `regime_current(symbol)`; shape `{"regime":"TRENDING"|"RANGE"|"VOLATILE", "adx","atr_pct","atr_percentile","confidence","symbol","ts_ms"}`. Parse like `HLRiskAgent._read_regime` (`src/agents/hl_risk_agent.py:570`).
- **Metrics read (non-HTTP, takes a db handle):** `from storage import journal_repo` →
  `journal_repo.get_scorecard_rows(db, since_ts=None, min_hold_sec=30, variant="live")` returns per-(setup_id, regime) pillars incl. `win_rate`, `rr`, `count`, `equity_R`; or `journal_repo.get_expectancy_by_setup(db, ...)` for `avg_realized_R` per setup. Both are FastAPI-independent (`src/storage/journal_repo.py:93,149`). DB path: `HL_SQLITE_PATH` env or `data/hl_trading.db` (`scripts/run_hl.py:160`, `_hl_sqlite_path()`).
- **Publish:** `hl_allocator_config()` (from m3-0), `redis_ops.string_set(...)`.
- **Symbols:** `self._hl_config.symbols` (as `RegimeClassifierAgent` uses).
- **`BaseAgent`:** `src/agents/base.py` — heartbeats automatic; don't reinvent the loop (project Iron Law #5).

## Design fork (implementer picks — recommend `portfolio`)
**Regime scope for the active-set lookup:** the allocator is portfolio-level but regime is per-symbol.
- **`portfolio`** (recommended): reduce per-symbol regimes to one (majority / highest-confidence) and pick one active set + weight vector for the portfolio. Simplest; matches "a portfolio" framing; one config blob.
- **`per_symbol`**: emit per-(symbol, setup_id) weights. More precise but bloats the config and the m3-4 lookup. Defer to a later milestone.
Keep the WHAT fixed (regime/metrics → active set + weights); the scope is the choice. Recommend `portfolio` for M3.

## Tests (TDD) — `tests/unit/test_hl_allocator.py`
Pure function (`test_allocator_deterministic.py` if you prefer to split):
- TRENDING → active set = {trend_continuation, breakout}, mean_reversion inactive.
- RANGE → active = {mean_reversion}.
- VOLATILE → empty active set (no strategies).
- missing/`unknown` regime → all three active, weights 1.0 (floor).
- Expectancy tilt: a setup with higher `avg_realized_R` gets a higher (clamped) weight; identical metrics → equal weights; `count < min_sample` → neutral 1.0.
- `min_weight_floor` deactivates a sub-floor strategy and renormalizes; `max_concurrent` keeps top-N.
- **Determinism:** same inputs twice → identical `AllocationConfig` (compare `to_json`).
- No journal data → floor-by-regime still works (tilt is neutral).
Agent wiring (`tests/unit/test_hl_allocator_agent.py`, fakeredis + tmp sqlite):
- `allocator_enabled=False` → publishes a `source="floor"` config and does not read the journal.
- `allocator_enabled=True` with a seeded regime key + journal rows → publishes a `source="deterministic"` config with the expected active set.
- Stale data → no publish (or last config retained); never raises.
- Gate: `make test-hl` + `make lint`.

## Caveats
- **Low-sample noise** (Vision §10, 4th pillar): the tilt must not chase a 5-trade streak — the `min_sample` neutral band is mandatory, not optional.
- Live regime is the **entry-time** classifier (`TRENDING/RANGE/VOLATILE`); the journal's `regime` column is **close-time** (M2 "regime fork B", known debt). When joining metrics to the live regime, match on the same vocabulary; if they diverge, prefer the live key for the active-set decision and treat journal metrics as the expectancy prior only.
- This brief only **publishes** the config. Nothing consumes it until m3-4 — so on its own it changes no trades (safe to merge independently).

## Out of scope / don't
- No sizing changes, no risk-gate changes (m3-4 / m3-2). Don't touch `hl_risk_agent.py` here.
- No AI/LLM (M4). No per-symbol weights unless the fork chooses `per_symbol`.
- Don't modify the strategies or `HLTAAgent`.

## Ops
Restart `run_hl.py` after merge to start the allocator thread (`pgrep -f run_hl.py` **and** `docker ps` for `hl_engine` first — engine-lock rules apply). With `allocator_enabled=False` (default) it publishes a floor config and changes nothing.
