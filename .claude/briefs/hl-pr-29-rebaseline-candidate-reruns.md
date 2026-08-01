# Brief: Re-baseline — re-run every candidate into a post-P0 database
**Spec:** RESEARCH-001 §5 / HL PR-25 acceptance criterion 8  **Track:** HL  **Date:** 2026-07-20
**Notion:** N/A  **Isolation:** branch  **Slug:** hl-pr-29-rebaseline-candidate-reruns
**Phase:** 4 of 4  **Depends on:** PR-26, PR-27, PR-28 — ALL merged. Do not start early.

## Why this cannot start early

A re-baseline executed on a harness with a known optimistic path in its
highest-value trades would have to be thrown away and redone. PR-27 is expected
to SHRINK measured edge on laddered/HTF strategies; PR-28 changes which runs are
even admissible. Running the candidates before both land wastes the exercise and,
worse, produces numbers that look authoritative because they carry a manifest.

## The situation this closes

Every existing research database predates P0 — not merely the v1 fill model:

| database | `run_id` | `net_pnl_usd` | `backtest_runs` |
|---|---|---|---|
| `data/research/backtest_a1.db` | absent | absent | absent |
| `data/research/promo_1h/journal.db` | absent | absent | absent |
| `data/research/target_geometry/journal.db` | absent | absent | absent |
| `data/research/lever2_baseline.db` | absent | absent | absent |
| `data/backtest_eval.db` | absent | absent | absent |

The gate refuses them outright:
`ERROR: run <id>: no backtest_runs table — pre-P0 db, not eligible` (exit 1).

So the A1 `hl_range_reversion` headline (+43R BTC / +46R ETH) and every
`promo_1h` / `target_geometry` figure **cannot enter the promotion pipeline at
all**. These are not results to re-interpret under stricter rules; they are
results that no longer exist as evidence. Re-run from source or drop the claim.

## Acceptance criteria

1. **Each candidate is replayed from fresh source data into a post-P0 research
   DB**, one `run_id` per strategy × symbol × source × window, recorded with:
   run_id, config SHA-256, source/event digest, execution-model version, code
   revision (CLEAN — the gate refuses dirty), and the gate output verbatim.

2. **Every trial is logged to the §7 experiment registry BEFORE its result is
   read.** `scripts/run_backtest.py` does NOT append — only the seeder scripts
   do — so an unlogged run silently understates N and optimistically biases every
   subsequent DSR verdict. The repo already states this
   (`a1_registry_seed.py`: *"§7 population discipline requires each logged, or
   its trial silently does not count toward N"*). N currently stands at 16.
   Consider whether this brief should also make the append automatic; if it does
   not, say why.

3. **Cost honesty on every run.** OHLC presets ship `slippage_bps = 0`, so
   yahoo/hl runs need explicit `--slippage-bps 3.5` to reach the 12 bps floor.
   A run without it is not a candidate.

4. **The DSR deflation caveat is stated, not silently inherited.** The 16
   registry entries log FULL-SAMPLE per-trade Sharpe as a stand-in for OOS folds
   — the seeder itself calls this *"an honest caveat, not a true CPCV OOS
   fold… directional/first-pass, not a deflated verdict."* Either fix it with
   real CPCV folds or state plainly that the resulting DSR read is first-pass.
   Do not present a first-pass number as a deflated verdict.

5. **DOC-004 records the supersession** with the evidence table, and any prior
   promotion claim in the docs, Notion, or memory that rests on a pre-P0 number
   is corrected or withdrawn — including `[[project_hl_track_a_a1_result]]`.

6. **A passing test suite is not an edge.** The brief's own words: *"A passing
   test suite validates the mechanism; it does not establish a trading edge."*
   The deliverable here is an honest verdict, which may well be "still not
   promotable."

## Scope notes

- Archive fidelity runs are bounded: only ~22 partial days of L2 exist, +1/day.
  Track-A conclusions stay correspondingly narrow.
- Expect PR-27 to move the numbers DOWN on laddered/HTF strategies. Record the
  v1→v2 delta per candidate; it is the measurement of how much of the prior
  "edge" was fill optimism.

## Verification

- verify: `make test-unit`  ·  extra-gates: `make lint`
- harness: `python scripts/run_backtest.py --strategy <id> --source <src> …`
  then `python -m research.evaluate_promotion_gate --run-id <that run>`
- Runs MUST execute from a clean tree — a dirty `code_revision` is refused.
