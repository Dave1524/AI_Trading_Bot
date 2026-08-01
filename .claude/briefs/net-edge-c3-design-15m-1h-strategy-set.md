# Brief: C3 — Design the 15m/1h strategy set (specs, stop-floor 60–200 bps)
**Date:** 2026-07-31   **Verify:** `make lint` (docs-only) + **Dave's sign-off on the specs**
**Isolation:** inline (docs + one analysis script)   **Notion:** [C3](https://app.notion.com/p/3a58d7681ede817988ebfd00c9f004b9) (Net-Edge Reset, story 259)

> **This is a design story — the repo's `make test-hl` gate cannot prove it.** The deliverable is
> written specs plus a reproducible frequency estimate. `/implement` should NOT write strategy
> code here; C4 is blocked on Dave's sign-off. The only executable artefact is the frequency
> estimator and its test.

## Why
The middle book has to be designed, not ported blindly. Two constraints make 15m/1h viable where
1m was arithmetically dead:
1. **Stop floor 60–200 bps** → the 12 bps honest round trip is 0.06–0.20 R (vs ~0.6 R at 1m).
2. **Frequency ≥5 trades/day book-wide** → the 1d book's ~1.75 trades/day cannot reach a verdict
   in any reasonable soak; the middle book's whole reason to exist is sample size.

## Acceptance criteria
- [ ] **2–3 candidate specs written** in `Docs/Strategy_Specs/`, one file per candidate (one
      concept per file). Each states the WHAT — entry condition, stop construction, TP ladder +
      runner policy, regime gates, symbols, expected frequency — and **not** the HOW (no file
      paths, class names, or signatures; C4's implementer owns those).
- [ ] Each spec contains an explicit **fee arithmetic block**: minimum stop distance in bps,
      `fee_in_R = 12 / stop_bps`, and the assertion `stop_bps >= 60` → `fee_in_R <= 0.20`.
      This is the number the C1 guard will enforce; the spec and the guard must agree.
- [ ] Each spec names the **`stop_params_by_interval` floor its interval requires** (15m and/or
      1h `min_atr_pct` ≥ 0.0060), so C4 knows the config change is part of shipping it. Today's
      table is 15m=20 bps / 1h=50 bps — both below the 60 bps floor, so **both must be raised**.
- [ ] **Combined expected frequency ≥5 trades/day**, estimated from **real HL bar history**
      (not Yahoo, not synthetic), with the method shown: which symbols, which window, how many
      days, gate-pass rate per candidate, and the resulting trades/day per candidate and combined.
- [ ] **Trap-review section** in each spec: which entries on the 07-22 root-cause map's
      refuted/confirmed list this design avoids. At minimum it must address:
      - no structure-blind trend-chasing (the `trend_continuation` failure — long-only, bought tops);
      - runner policy consistent with the "skew book" finding that **tighter TPs LOWER gross**
        (do not spec a 40/40/20 fast-bank ladder onto a trend candidate);
      - not a compression/coil detector allocator-gated into the wrong regime (the `hl_breakout`
        failure: fires ~30% in RANGING but was only permitted in TRENDING);
      - a real short leg (the structural book lacked one until EWMAC).
- [ ] Frequency estimator is **reproducible**: a committed script + a report file, so the number
      can be re-derived rather than trusted.
- [ ] `make lint` green.

## Files to create
- `Docs/Strategy_Specs/STRAT-006-hl-15m-1h-book.md` — the **book-level** spec: why the middle
  book exists, the two constraints (stop floor, frequency), how the candidates divide the regime
  space between them (they must not all be one bet — check `allocator/families.py` correlation
  tags), and the combined frequency table.
- `Docs/Strategy_Specs/STRAT-007-<candidate-1>.md` — first candidate. Suggested starting point
  (Dave decides): **DoopieCash S/R range reversion at 15m/1h** — the only setup with a validated
  net-positive read at 1d (`hl_range_reversion`), re-based to a faster clock where the same
  structural logic still clears 60 bps.
- `Docs/Strategy_Specs/STRAT-008-<candidate-2>.md` — second candidate. Suggested: **a 1h trend /
  momentum-continuation sleeve with structure-aware entries** (must NOT reproduce
  `trend_continuation`'s structure-blindness — the entry needs a pullback/level anchor, and it
  needs a short leg).
- `Docs/Strategy_Specs/README.md` — add the three rows to the spec index table.
- `scripts/estimate_setup_frequency.py` — the frequency estimator. Reads real HL bars via
  `src/backtest/hl_source.py` (**not** `yahoo_source`), applies a candidate's *gate conditions
  only* (no order simulation), and prints/writes gate-pass count, bars evaluated, days covered,
  and trades/day per symbol. Self-inserts `src/` on path like `scripts/run_backtest.py` does.
- `tests/unit/test_estimate_setup_frequency.py` — unit test on the pure counting logic with a
  synthetic bar series (known number of gate passes over a known day count → known trades/day).
  This is the only new test; it makes the *number* trustworthy, not the design.
- `data/research/reports/2026-07-31-15m-1h-frequency-estimate.md` — the run output + the exact
  command line, symbols, and window used.

## Files to modify
- `Docs/DOC-000-PRD-Index.md` — index the three new STRAT docs.
- `Docs/DOC-004-Development_Plan.md` — dated `[2026-07-31]` entry recording the design decision
  and the sign-off status.

## Test plan
- `tests/unit/test_estimate_setup_frequency.py` only — pure counting logic:
  - N gate passes over a D-day synthetic series → `N/D` trades/day;
  - zero-bar and single-day inputs do not divide by zero;
  - the estimator counts **distinct bar-close evaluations**, not tick re-deliveries (the Snag #47
    trap: sub-interval ticks must be collapsed, or frequency is inflated by ~60×).
- `make test-hl` must stay green (this story adds one test file and touches no live code).

## Out of scope / do not touch
- **Writing strategy implementation code.** C4 owns it and is Blocked-By this spec's sign-off.
  Shipping code here is exactly the sequencing failure the 07-22 map named as costing a month.
- Changing `stop_params_by_interval` — the spec *states* the required floor; C4 *makes* the change.
- Running the backtest harness for edge verdicts — that is E1 (story 264), and it is gated on the
  repaired harness (Phase D). A frequency count is not an edge claim; do not let it become one.
- Re-litigating the 1d book or re-enabling any parked strategy.

## Notes / preconditions
- **Frequency ≠ edge.** The estimator counts gate passes, which upper-bounds trade count. State
  that limitation in the report; a candidate that only clears 5/day by loosening its gate has
  bought frequency with selectivity, which is how the 1m book died.
- The three-clock lesson (`project_hl_volatile_gate_counterfactual`): a 1m VOLATILE gate
  overriding a 15m/1h setup was tested and the gate was kept — the counterfactual ADDED
  net-of-fee losers. Each spec must state which regime key its gates read
  (`regime_adx_key` is `adx_15m` today) so the clocks stay coherent.
- Correlation: check `src/allocator/families.py` — two candidates sharing a `family` tag count
  together against `allocator_max_family_heat_R` (2.0 R). If both candidates are "trend", the
  allocator will treat them as one bet; say so in STRAT-006.
- `allocator_max_concurrent_strategies` is 4 and the roster is 2 today — adding 2 candidates fills
  it exactly. Note the interaction; do not change the knob here.
- Specs describe WHAT, not HOW (repo standard). Resist writing signatures.
- Track boundary: HL only.

## Verification
Design story. The gate is **Dave's sign-off on the specs**, plus `make lint` and the one new unit
test green. `/implement` should present the three specs and the frequency report and **stop** —
do not proceed into C4 in the same session.
