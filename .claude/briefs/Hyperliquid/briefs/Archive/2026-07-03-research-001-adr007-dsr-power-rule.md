# Brief: ADR-007 §3 — DSR-power sample-sufficiency rule (replace the LOCKED 3,000-trade floor)

**Spec:** RESEARCH-001 (ADR-007 decision #3)  **Date:** 2026-07-03
**Track:** HL / research-only (`src/research/`) — gate is `make test-hl`, then `make test` for cross-track regressions
**Slug:** research-001-adr007-dsr-power-rule
**Isolation:** branch

## Goal (1–3 sentences)
Replace the cadence-blind `_LOCKED_MIN_TRADES = 3000` floor in `src/research/generate_labels.py` with a **DSR-power sufficiency rule sized to each candidate's bar cadence** (ADR-007 decision #3): a Minimum Track Record Length (MinTRL, Bailey & López de Prado) derived from a per-trade Sharpe target that annualises to the §5 promotion bar, with the **stationary block bootstrap** supplying serial-correlation-robust return moments and the **CPCV path count** (S=16/k=8) recorded as the resampling geometry that furnishes the §5 deflation downstream. Then amend RESEARCH-001 §8/§12 (and the §10 parenthetical for the same concept) to cross-reference ADR-007. **Out of scope:** the Track-A label-generation run itself, DEV-C sizing, DEV-D robustness — this changes only the sample-count *gate that feeds* the (unchanged) §5 promotion bar.

## Acceptance criteria
- **AC1** — `src/research/generate_labels.py` no longer hardcodes a `3000` sufficiency floor; `_LOCKED_MIN_TRADES` is removed and the summary reports a **cadence-sized DSR-power floor** with provenance (bar interval, trades/yr, per-trade Sharpe target, CPCV path count).
- **AC2** — A new pure, research-only module computes the floor: the floor for a **1d** cadence is materially **smaller** than for **1m** (monotone decreasing in bar length), landing 1d in the ADR's "~150–300 well-separated trades" ballpark rather than a flat 3,000.
- **AC3** — The MinTRL primitive is the analytic **inverse of the PSR** already in `deflated_sharpe.py` (round-trips: for the returned `n`, `probabilistic_sharpe_ratio(sr, n, …, benchmark) ≈ confidence`); it returns `None` (under-powered) when the target Sharpe does not exceed the deflated benchmark.
- **AC4** — The **stationary block bootstrap** produces deterministic (seeded) serial-correlation-robust `(skew, kurtosis)` from the net-R series, with a stated normal fallback `(0.0, 3.0)` for degenerate/tiny samples; it feeds the non-normal Sharpe SE the promotion gate already uses.
- **AC5** — The CPCV path count is honored literally: `n_trials` defaults to `num_paths(16, 8) == 12_870` and is surfaced in the result; an optional `trial_sharpe_variance` deflates the benchmark (default `0.0` ⇒ no deflation at the single-config spike stage, so the floor is the un-deflated MinTRL — deflation is applied at §5 where CPCV actually runs).
- **AC6** — `generate_labels` CLI end-to-end (Track-A archive + Track-B binance) still returns `0` and writes the same row schema; the summary string contains the DSR-power floor line and no longer contains a `>= 3000 locked min` line.
- **AC7** — Research isolation holds: the new module imports only `research.*` + stdlib (no `contracts`, no live import); `test_hl_research_isolation` stays green.
- **AC8** — RESEARCH-001 §8 line "Min training/promotion sample … **3,000 trades**", §12 "Archive scope: weeks" + "Sample sufficiency … (locked min = 3,000 trades)", and the §10 spike parenthetical "≥3–5k trades" all cross-reference ADR-007 instead of the superseded language.

## Verification checklist (for human + /review)
- [ ] AC1/AC6 → `test_hl_research_track_b_generate.py`, `test_hl_research_label_generator.py` (CLI still green) + new summary assertion
- [ ] AC2/AC3/AC4/AC5 → new `test_hl_research_sample_sufficiency.py`
- [ ] AC7 → `test_hl_research_isolation.py` (unchanged, must stay green)
- [ ] Track boundary: research-only; no `contracts`, no live-path import (isolation test enforces)

## Files to modify
- `src/research/deflated_sharpe.py` — add `min_track_record_length(sr, skew, kurt, *, benchmark=0.0, confidence=0.95) -> float | None` (analytic inverse-PSR MinTRL); export it. DRY: reuse the existing `_sharpe_se_factor`.
- `src/research/generate_labels.py` — drop `_LOCKED_MIN_TRADES`; `_summary` computes the floor from `args.interval` + the complete rows' `net_r`/`bars_held` and reports it. Update the module docstring's ">= 3000" language.
- `Docs/Research_Specs/RESEARCH-001-meta-labeling-research-factory.md` — §8 line 175, §12 lines 237–240, §10 line 207 parenthetical → cross-reference ADR-007.

## Files to create
- `src/research/sample_sufficiency.py` — pure, stdlib-only (+ `research.deflated_sharpe`, `research.cpcv`). `bar_minutes`, `trades_per_year`, `block_bootstrap_moments` (stationary block bootstrap), `min_sufficient_trades(...) -> SufficiencyFloor`. Sized to cadence: `SR* = ann_target / sqrt(trades_per_year)`.
- `tests/unit/test_hl_research_sample_sufficiency.py` — AC2–AC5 coverage.

## Files to delete (if any)
- none

## New interfaces
- `research.deflated_sharpe.min_track_record_length(sr, skew, kurt, *, benchmark=0.0, confidence=0.95) -> float | None`
- `research.sample_sufficiency.SufficiencyFloor` (frozen dataclass) + `min_sufficient_trades(...)`, `trades_per_year(...)`, `bar_minutes(...)`, `block_bootstrap_moments(...)`

## Test plan
1. MinTRL round-trips against PSR at the returned n; `None` when `sr <= benchmark`.
2. Cadence monotonicity: floor(1m) > floor(15m) > floor(1h) > floor(1d); 1d in a sane band (~150–500).
3. `trades_per_year`: decreasing in bar length; decreasing in `mean_bars_held`.
4. Block bootstrap: deterministic under a fixed seed; normal fallback for n<min; near-normal series ⇒ skew≈0, kurt≈3.
5. Deflation: `trial_sharpe_variance>0` raises the benchmark/floor (or ⇒ None); default ⇒ benchmark 0. `cpcv_num_paths == 12_870`, default `n_trials == 12_870`.
6. `_summary` contains "DSR-power" + the cadence; no "3000".

## Do not touch
- The §5 promotion bar (DSR>1@95% · PF≥1.5 · ruin≤1%) — unchanged.
- `LabelGenerator`, `label_row`, CPCV geometry, the canonical `data/hl_trading.db`.
- Any live (`src/agents`, `src/executor`, `scripts/run_hl.py`) code.

## Pre-conditions / notes
- `deflated_sharpe.py` already has PSR/`expected_max_sharpe`/`_sharpe_se_factor`; `cpcv.num_paths(16,8)==12_870`. Reuse, don't reimplement.
- The floor uses realized `mean_bars_held` from the run (the ADR's "well-separated trades"), fallback `1.0` (max frequency ⇒ conservative) when no complete rows.
- ADR-007 explicitly authorizes amending the §8 **LOCKED** parameter ("recorded here as the authority for that change").
