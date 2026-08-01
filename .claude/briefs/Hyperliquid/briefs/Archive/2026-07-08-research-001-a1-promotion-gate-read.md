# Brief: §5 promotion-gate read on the A1 real-perp journal (range_reversion first)
**Spec:** RESEARCH-001 §5/§7 · DOC-004 "[2026-07-08] — Track-A A1"  **Date:** 2026-07-08
**Track:** HL — research-only analysis run (new code is a research-only seed util, isolated from live)
**Isolation:** branch  **Slug:** research-001-a1-promotion-gate-read

## Goal (1–3 sentences)
Run the first formal §5 promotion-gate read on a real-perp candidate. Seed the §7 experiment
registry (`data/research/experiments.jsonl`, gitignored) reproducibly from the A1 journal — the
12 configs actually tried in the A1 session (3 strategies × 2 symbols × 2 sources → honest N=12,
one full-sample per-trade Sharpe each as the single-fold OOS proxy) — then feed
`variant=bt_hl_range_reversion_btc` and `_eth` (journal `data/research/backtest_a1.db`) through
`python -m research.evaluate_promotion_gate`. **Out of scope:** any live enablement, any
`src/backtest/`/`scripts/` change, CPCV re-runs, or promoting anything — this read only *reports*
the §5 verdict; promotion additionally needs the gates-ON Track-A confirmation.

## Context / expected honest outcome
`realized_R` in the journal is net-of-12-bps by construction. Per-trade Sharpes (mean/std of
net-R): range_reversion BTC 0.143 (n=84), ETH 0.271 (n=63); v_reversal BTC 0.155 (n=12), ETH
−0.261 (n=11). At 1d cadence with realized holding ~12–15 bars, the per-trade §5 hurdle
`1/√trades_per_year` ≈ 0.18–0.20 **before** multiple-testing deflation. So the honest expectation
is **DSR FAIL for both** range_reversion candidates (BTC sits below the bare hurdle; ETH clears
the point estimate but not at 95% confidence after deflating over N=12 with only 63 trades). PF
and MC-ruin verdicts are reported as computed. **Nothing is promoted.** Recording this fail-closed
verdict IS the deliverable — it is the state of evidence.

## Registry-seed honesty caveats (must be documented, not hidden)
1. **Full-sample, not OOS.** The A1 runs had no IS/OOS split and no CPCV folds. The single
   per-trade Sharpe is a *full-sample in-sample* figure used as a single-fold stand-in so the DSR
   deflation has non-empty `trial_sharpes`. This under-states cross-trial variance → the DSR read
   is directional/first-pass, not a true deflated verdict.
2. **N=12 includes yahoo controls.** More trials ⇒ heavier deflation ⇒ the conservative choice
   (brief-directed). The N=6 (HL-only) sensitivity is noted in the report.
3. **0-trade ewmac configs count toward N but carry no trial Sharpe** (`oos_fold_sharpes=[]`) —
   they contribute to the multiple-testing burden without adding OOS evidence, the honest treatment.

## Acceptance criteria
- [ ] `src/research/a1_registry_seed.py` enumerates the 12 A1 configs deterministically
      (`bt_{source}_{strategy}_{symbol}`, source ∈ {hl, yahoo_cmp}, strategy ∈ {range_reversion,
      v_reversal, ewmac}, symbol ∈ {btc, eth}) with identity params derived from the variant +
      shared A1 constants (window 2023-01-01→2026-07-08, 1d, 12 bps, slippage 3.5, gates off).
- [ ] `seed(db, registry)` reads each config's net-R from `hl_trade_journal` (read-only), computes
      its full-sample per-trade Sharpe via `deflated_sharpe.sharpe_ratio`, and appends idempotently
      through `experiment_registry.append`. Traded configs → `oos_fold_sharpes=[sr]`,
      `in_sample_sharpe=sr`; <2-trade configs → `oos_fold_sharpes=[]`, `in_sample_sharpe=None`.
- [ ] After a seed, `experiment_registry.n_trials(read(registry)) == 12` and
      `len(trial_sharpes(...)) == 8` (the 4 ewmac configs excluded).
- [ ] Re-running `seed` is a no-op (idempotent on `config_hash`) — the ledger stays 12 rows.
- [ ] Runnable as `python -m research.a1_registry_seed --db … --registry …` (exit 0 on success).
- [ ] The gate CLI produces a §5 report JSON for `bt_hl_range_reversion_btc` and `_eth` with the
      honest `--mean-bars-held` per variant; the DSR/PF/ruin verdict is recorded verbatim in DOC-004.
- [ ] Isolation wall holds: `src/research/` imports nothing live; `test_hl_research_isolation.py`
      stays green.

## Verification checklist (for human + /review)
- [ ] N=12 / trial_sharpes=8 → `test_hl_a1_seed_logs_twelve_distinct_configs`,
      `test_hl_a1_seed_trial_sharpes_only_traded_configs`
- [ ] Idempotency → `test_hl_a1_seed_idempotent`
- [ ] Sharpe = `sharpe_ratio(net_r)` → `test_hl_a1_seed_sharpe_matches_deflated_sharpe`
- [ ] ewmac empty-fold treatment → `test_hl_a1_seed_zero_trade_configs_empty_folds`
- [ ] CLI smoke → `test_hl_a1_seed_cli_writes_registry`
- [ ] §5 read → manual: gate CLI output pasted into DOC-004 + `data/research/a1_gate_*.json`
- [ ] Track boundary: research-only, no `contracts`/live imports (isolation test)

## Files to create
- `src/research/a1_registry_seed.py`
- `tests/unit/test_hl_research_a1_registry_seed.py`

## Files to modify (Phase 3 / finish)
- `Docs/DOC-004-Development_Plan.md` — session entry + §5 verdict table
- `memory/interfaces.md` — new `a1_registry_seed` interface
- `Docs/DOC-009-Lessons_Learned.md`

## Files (gitignored artifacts — regenerable, NOT committed)
- `data/research/experiments.jsonl` — the seeded 12-row registry
- `data/research/a1_gate_range_reversion_btc.json`, `a1_gate_range_reversion_eth.json`

## New interfaces
`a1_registry_seed`: `A1_STRATEGIES`, `A1_SYMBOLS`, `A1_SOURCES`, `A1_WINDOW`, `a1_variant(source,
strategy, symbol) → str`, `a1_params(source, strategy, symbol) → dict`, `a1_configs() →
list[tuple[str, dict]]`, `net_r_for_variant(db, variant) → list[float]`, `seed(db, registry, *,
git_sha=None, git_dirty=None, timestamp=None) → list[ExperimentRow]`, `main(argv=None) → int`.

## Test plan
Co-located style deviation: `tests/unit/` (repo convention). Build a tmp `hl_trade_journal` with
a couple of known-R variants; assert enumeration/idempotency/Sharpe/empty-fold/CLI. All I/O under
`tmp_path`; deterministic git_sha/timestamp passed in. Named `test_hl_*` so `make test-hl` collects.

## Do not touch
`src/backtest/`, `scripts/`, live agents/executor, `data/hl_trading.db`, `promotion_gate.py`,
`evaluate_promotion_gate.py`, `experiment_registry.py` (consume as-is).

## Pre-conditions / notes
- PR #39 (registry + gate CLI) and PR #40 (`bt_hl_*` journal) are both MERGED to master.
- `.claude/state/roadmap.md` is dirty pre-run → stash before `start_brief.sh`, pop onto the branch.
- Gate is deterministic (fixed MC seed 20260705); reports are reproducible.
