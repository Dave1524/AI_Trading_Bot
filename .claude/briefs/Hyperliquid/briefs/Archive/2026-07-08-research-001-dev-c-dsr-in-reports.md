# Brief: RESEARCH-001 DEV-C — §5 promotion gate surfaced on every backtest run (DSR · PF · MC ruin)
**Spec:** RESEARCH-001 §5 (Promotion gate), §10 Phase 2 ("DSR wired into reports")  **Track:** HL — research-only (`src/research/`)  **Date:** 2026-07-05
**Notion:** N/A
**Isolation:** branch  **Slug:** research-001-dev-c-dsr-in-reports
**Depends-on:** `research-001-dev-c-experiment-registry.md` (the honest `N` source — build it first)

> **Build-ahead gate note (roadmap):** DEV-C is sequenced BEHIND a positive Track-A H2 read
> (roadmap: "Do NOT start before Track-A confirms"). This brief is written ahead of that gate on
> purpose. Research-only; nothing is promoted to the live book until Track-A returns a positive H2
> read AND the gate this brief surfaces actually passes.

## Problem

The §5 promotion gate (DSR-implied Sharpe > 1 @ 95% · Profit Factor ≥ 1.5 net of 12 bps · MC
trade-shuffle ruin ≤ 1% of breaching the 5% DD breaker) is the only path out of `bt_*`, but no run
ever prints it. `src/backtest/reports.py::BacktestMetrics` has exactly 7 fields
(sharpe/sortino/max_dd/win_rate/expectancy/turnover/capacity_proxy) — no PF, no DSR, no ruin — and
`scripts/run_backtest.py`'s summary prints the same subset. The pieces exist but are unwired:
DSR primitives in `src/research/deflated_sharpe.py`, and only a **parametric** Bernoulli MC
(`src/validation/monte_carlo.py`, summary-stat inputs) — no empirical trade-shuffle anywhere.
`profit_factor` has zero implementation under `src/`.

**Design constraint — RESOLVED (2026-07-05):** `tests/unit/test_hl_research_isolation.py`
defines the banned-importer set as ALL of `src/` except `src/research/`, PLUS `scripts/`
(`_live_files()`, lines 38–43, no carve-outs). So `src/backtest/reports.py` and
`scripts/run_backtest.py` **may not** import `src/research/`. The reverse direction is the
established pattern (`generate_labels.py`/`labeling.py`/`label_generator.py` already import
`backtest.*`). And the DSR verdict needs the §7 registry (research-only) for honest `N` regardless.
**Therefore the gate report lives on the research side** — a research module + CLI (the
`evaluate_meta_label.py` pattern: `python -m research.<name>`) that consumes a completed run's
per-trade output **as data**. `src/backtest/` and `scripts/run_backtest.py` are not modified, and
the isolation test stays green untouched.

## Expected behaviour (acceptance criteria)

1. **One research-side command** turns a completed harness run into the §5 gate report. Input: the
   run's per-trade net series — `hl_trade_journal` rows selected by `variant` tag (+ db path;
   `ClosedTrade.realized_R` is net-of-fee by construction) — plus the experiment-registry ledger
   path and the strategy's `bar_interval`.
2. **Three metrics, each with a computed boolean verdict, plus an overall boolean** (`AND` of the
   three) — booleans in a dataclass/dict, not prose:
   - **DSR:** per-trade Sharpe of the run's net-R series, deflated against the registry's real
     `n_trials` + cross-trial Sharpe variance, using `deflated_sharpe.py` primitives only. Pass iff
     "DSR-implied Sharpe > 1 @ 95% confidence" per §5(1): the run's annualized Sharpe (per-trade
     Sharpe annualized at the strategy's realized trade cadence — reuse the
     `sample_sufficiency.trades_per_year` convention) clears 1.0 with 95% confidence after
     deflation. Which primitive combination instantiates that is the implementer's call, with two
     hard constraints: deflation inputs come ONLY from the registry reader (never caller-invented,
     never the CPCV-path-count placeholder), and the chosen definition is pinned in the module
     docstring + a fixture test.
   - **Profit Factor:** gross profit / gross loss over the net per-trade series; pass iff ≥ 1.5.
     Edge cases pinned: zero losing trades → PF = `inf` (passes, flagged in the report); zero
     trades or zero winning trades → fail.
   - **MC trade-shuffle ruin:** a NEW empirical shuffle — resample/permute the run's ACTUAL trade
     sequence (fixed seed, deterministic; path count an implementer default ≥ 2,000), equity path
     per shuffle, ruin = fraction of paths breaching the 5% drawdown circuit breaker; pass iff
     ≤ 1%. Explicitly NOT `src/validation/monte_carlo.py` (parametric Bernoulli over summary
     stats — it discards the actual trade distribution the §5 test is about).
3. **Fail-closed:** registry missing/empty (`n_trials` unknown) → DSR verdict `False` with an
   explicit reason ("no experiment registry — N unknown"), never a silently un-deflated pass. Zero
   trades → all three fail with reasons.
4. **Output:** a frozen report dataclass with `to_dict()` (JSON-able; the three metrics, the three
   booleans, overall verdict, reasons, and provenance: variant, n_trades, n_trials, cost basis) +
   a rendered text block, mirroring the `VetoReport` pattern.
5. **Cost honesty:** the consumed series is net-of-fee by construction (journal `realized_R` /
   the 12 bps label convention); the report states its cost basis rather than re-deducting.
6. **Boundary:** zero changes under `src/backtest/` and `scripts/`;
   `test_hl_research_isolation.py` green with no allowlist edit; new module imports no `contracts`.

## Test scenarios

- **Known-series fixture:** a hand-built net-R series with hand-computable PF (e.g. wins/losses
  chosen so PF = 2.0) → exact PF value and `pf_pass=True`; a mirrored losing series → PF < 1,
  `pf_pass=False`.
- **DSR direction:** a strong synthetic edge + a K-config registry (from the registry brief's
  writer) → DSR pass; the same series against a registry whose trials are many/high-variance →
  deflation drags it to fail (deflation demonstrably active, monotone in registry inputs).
- **Ruin:** a series containing a guaranteed-ruin ordering-independent loss mass (every permutation
  breaches 5% DD) → ruin = 1.0, fail; a low-variance profitable series → ruin ≈ 0, pass; same seed
  → identical ruin to the last decimal (determinism).
- **Gate verdict is computed:** overall = AND of the three booleans; `to_dict()` exposes all four
  booleans; no string-parsing needed to read the verdict.
- **Fail-closed:** absent/empty registry → DSR fail + reason; empty trade set → overall fail.
- **Isolation boundary:** `make test-hl` (which includes `test_hl_research_isolation.py`) green with
  the new module in place and zero edits to the isolation test — the "respects the allowlist" proof.
- Edge cases: zero-loss series → PF inf + pass + flag; n < 2 trades → DSR fail (matches
  `deflated_sharpe` guards), no crash.
- Test file named `test_hl_research_*` so `make test-hl` collects it.

## SOLID mapping

| Principle | How satisfied | Key file |
|---|---|---|
| S — SRP | gate computation (pure: series + registry inputs → report) separate from the CLI (I/O: journal query, ledger read, print) | gate module vs CLI module |
| O — OCP | thresholds (1.0 Sharpe, 1.5 PF, 1% ruin, 5% DD) are named constants sourced from §5/§8 — a future re-ratification is a constants change, not a logic change | gate module |
| D — DIP | gate consumes plain sequences + registry-reader outputs, not journal/DB handles — CLI adapts storage to data | gate module |

## Files to modify
- None in `src/backtest/` or `scripts/` (hard constraint — see Problem).

## Files to create
- `src/research/promotion_gate.py` — the §5 gate computation + report dataclass (incl. the empirical trade-shuffle ruin — new code).
- `src/research/evaluate_promotion_gate.py` — thin CLI (`python -m research.evaluate_promotion_gate --db … --variant … --registry … --bar-interval …`), the `evaluate_meta_label.py` pattern.
- `tests/unit/test_hl_research_promotion_gate.py` — scenarios above.

## New interfaces
- `PromotionGateReport` (frozen dataclass, `to_dict()`, per-check booleans + overall + reasons) and
  a pure `evaluate_gate(net_r, *, registry_rows/trial inputs, bar_interval, …) -> PromotionGateReport`.
  Exact names implementer's call; the contract is §5's three checks as computed booleans.

## Verification
- verify: `make test-hl`
- extra-gates: `make lint`
- harness: N/A as a code brief (this ships the measuring stick, not a strategy). Its first real
  use is the Track-A read: harness run (`scripts/run_backtest.py --source archive`) → this gate
  report on the resulting `bt_*` variant. No live enablement follows from this brief.
- retries: 0 — stop on first red.

## Do not touch
- `src/backtest/reports.py`, `scripts/run_backtest.py`, `tests/unit/test_hl_research_isolation.py`
  (no carve-outs — if you feel the need to edit the isolation test, the design is wrong).
- `src/validation/monte_carlo.py` (live-importable validation stack; leave it as-is for its
  existing consumers). No `contracts` import; no new deps; canonical `data/hl_trading.db`
  untouched by tests (`tmp_path` SQLite fixtures).

## Pre-conditions / notes
- **Depends on the experiment-registry brief** for `n_trials`/`trial_sharpes`; until real registry
  history exists, the gate correctly fail-closes on DSR — that is the honest state, not a bug.
- §5/§8 constants to encode (LOCKED — cite, don't re-derive): DSR confidence 95%; PF floor 1.5
  (raised from 1.3, 2026-06-26); ruin ε = 1% of breaching the 5% DD breaker; cost 12 bps.
- ADR-007 context: `min_track_record_length` / `sample_sufficiency` govern whether a sample is big
  enough to evaluate; this gate governs whether an evaluable config passes. Don't conflate them —
  the report may surface the MinTRL floor as provenance, but sufficiency is not one of the three
  §5 checks.
- SWAP OPTION (not exercised): the slot's alternative was Clock-TZ Phase 2
  (`fix-clock-tz-consistency.md`). This brief implements the primary option; the swap remains
  available if priorities shift.
