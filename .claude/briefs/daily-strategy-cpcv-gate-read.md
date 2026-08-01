# Brief: Definitive daily-strategy promotion-gate read (real CPCV OOS folds, deepest window)
**Date:** 2026-07-08   **Verify:** `make test-hl` + `make test` + `make lint`
**Track:** HL — research-only (`src/research/`, isolation wall holds). **Isolation:** branch. **Slug:** daily-strategy-cpcv-gate-read
**Decision context:** ADR-008 (Lever 1). Builds on the committed first-pass read (`bc386be`) on branch `research-001-a1-promotion-gate-read`.

## Why (one paragraph)
The 2026-07-08 §5 read (DOC-004) found the daily candidates NOT promotable, with **DSR the binding
constraint** (per-trade Sharpe 0.14–0.27 vs a ~0.56 deflated bar), PF strong (2.16/2.69). But it carried
a **loud caveat**: the A1 runs had no IS/OOS split, so the registry's `trial_sharpes` are *full-sample*
figures used as single-fold proxies — the read is directional, not a true deflated verdict. This brief
converts it into a **definitive** verdict without any L2/AWS: (a) extend the window to the deepest free
data, and (b) log **real CPCV out-of-sample fold Sharpes** to the registry, then re-run the gate.

## Acceptance criteria
1. **Deepest-window daily journals** for `range_reversion`, `v_reversal`, `ewmac` on BTC + ETH:
   - HL perp OHLC via `run_backtest.py --source hl` over its full 1d reach (~2023→now), honest 12 bps
     (`--slippage-bps 3.5`), gates OFF — as A1 did.
   - A **pre-HL bear/bull proxy** via `--source yahoo` back to ~2020 (the only pre-2023 touchpoint), same
     cost basis, clearly variant-tagged so it is never merged with the perp series without intent.
2. **Real CPCV fold Sharpes** logged to the §7 registry per traded config, replacing the full-sample
   proxy: from each config's labeled entries (`t0_ms`/`t1_ms` windows from the label path) build
   `cpcv_splits(...)` folds and compute `fold_sharpe(net_r, fold)` per fold (both already exist:
   `research/cpcv.py`, `research/fold_sharpe.py`). `oos_fold_sharpes` = the list of per-fold OOS Sharpes;
   `<2`-trade configs stay empty-fold (honest, counts toward `N`). The registry seeder is upgraded (or a
   sibling added) so the trial Sharpes are OOS, not in-sample.
3. **Re-run `python -m research.evaluate_promotion_gate`** per candidate with the honest
   `--mean-bars-held`; record the DSR · PF · MC-ruin verdict table in DOC-004, alongside the first-pass
   table, with a one-line delta ("proxy → real-fold: verdict held / flipped").
4. **Verdict is fail-closed and honest.** Expectation is the FAIL holds (heavier deflation over real
   folds, unchanged raw Sharpe). Recording a robust definitive FAIL **is** a valid deliverable — it
   redirects effort to Lever 2. A surprise PASS on any config is flagged loudly, not celebrated.
5. **Isolation + hygiene:** research-only; `test_hl_research_isolation.py` green; canonical
   `data/hl_trading.db` untouched; `data/research/*` artifacts gitignored; all trades `variant=bt_*`,
   never `variant='live'`. `make test-hl` + `make test` + `make lint` green.

## Files to modify / create (implementer's call — indicative)
- `src/research/a1_registry_seed.py` (or a sibling `cpcv_registry_seed.py`) — swap the full-sample
  Sharpe for real CPCV OOS fold Sharpes; keep idempotency + the empty-fold treatment for `<2`-trade
  configs. One concept per file — prefer a sibling if the seam gets muddy.
- `tests/unit/test_hl_*` — folds computed from known windows; OOS (not IS) Sharpes logged; idempotency;
  empty-fold configs; deterministic git_sha/timestamp; all I/O under `tmp_path`.
- `Docs/DOC-004-Development_Plan.md` — the definitive §5 table + proxy-vs-real-fold delta.

## Out of scope / do not touch
- No live enablement, allocator, risk, `src/backtest/`/`scripts/` behavioural change (consume the
  harness/gate as-is; a read-only `--source`/window run is fine).
- No L2 / gates-ON / archive / synthesis — that's the shelved 1m Track-A path (ADR-008).
- No new promotion-gate thresholds; DSR 95% / PF ≥ 1.5 / ruin ≤ 1% stay LOCKED.

## Notes / preconditions
- The first-pass read is already committed on this branch (`bc386be`: `a1_registry_seed.py` + tests
  GREEN, first-pass verdict in DOC-004). This brief layers real CPCV OOS folds on top of that state.
- CPCV needs enough separated trades for non-trivial folds — daily configs are trade-starved (63–84).
  If a config has too few trades for a valid fold count, log it as under-powered (empty-fold), don't
  fabricate folds. This under-power is itself evidence for Lever 2.
- **Sequencing (be honest with Dave):** the first-pass FAIL is already robust (N=6 and holding-1
  sensitivities both hold). This brief adds rigor, which is *decision-relevant only once a candidate is
  close to the bar.* Today nothing is close, so this ranks **last** — behind Lever 2
  (`htf-strategy-quality-lift`, binding) and Lever 3 (`ohlc-meta-veto-on-daily-strategies`, parallel
  read). Pick it up only when a strategy change pushes a config near the bar.
