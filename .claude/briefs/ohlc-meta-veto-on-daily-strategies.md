# Brief: Apply the OHLC meta-label veto to the daily strategies
**Date:** 2026-07-08   **Verify:** `make test-hl` + `make test` + `make lint`
**Track:** HL — research-only (`src/research/`, isolation wall holds). **Isolation:** branch. **Slug:** ohlc-meta-veto-on-daily-strategies
**Decision context:** ADR-008 (Lever 3). Re-points existing H2 infra at the daily book.

## Why (one paragraph)
The meta-labeler is a strategy-agnostic **veto layer**: it predicts which of a primary strategy's
entries won't clear fees and SKIPs them, so the surviving trades have higher expectancy. H2 tested it on
the **1m** strategy against OHLC features and read only +0.007 R (noise). But the binding constraint on
the *daily* book is per-trade Sharpe (0.14–0.27 vs ~0.56) — exactly what a good veto lifts, by removing
the low/negative-R tail. This brief runs the **existing** meta-labeler (OHLC features only, gates OFF —
no L2, no AWS) against the daily candidates to test: does vetoing predicted losers lift daily per-trade
Sharpe toward the DSR bar? It reuses `research/meta_labeler.py`, `meta_label_eval.py`,
`evaluate_meta_label.py`, `meta_features.py` — no new modelling infra.

## Acceptance criteria
1. **Daily labeled datasets** for the daily candidates (`range_reversion`, `v_reversal`, and any Lever-2
   survivor) on BTC + ETH, generated via the OHLC label path (`generate_labels --source hl-candle|binance`,
   gates OFF, 12 bps) over the gate-read window class. Variant-tagged as daily meta-label inputs.
2. **Meta-veto evaluated CPCV-honestly** (reuse the H2 evaluation path): report, per candidate, the
   pre-veto vs post-veto **per-trade Sharpe, PF, trade count, and net total R**, with the CPCV/purged
   split the meta-labeler already uses — no in-sample-only lift claims.
3. **The decision metric is Sharpe lift toward the DSR bar**, not raw R: a veto that raises net R but
   also raises variance (or starves the trade count into under-power) is reported as such, not as a win.
4. **Honest verdict, either sign.** If the veto gives a real, out-of-sample Sharpe lift that moves a
   candidate near/over the bar → hand it to `daily-strategy-cpcv-gate-read` for a definitive §5 read.
   If it reads like H2 (within noise) → record "OHLC meta-veto does not rescue the daily book" and close
   the hypothesis. Both outcomes are deliverables; recorded in DOC-004.
5. **Isolation + hygiene:** research-only; `test_hl_research_isolation.py` green; canonical DB untouched;
   `data/research/*` gitignored; `variant=bt_*` only. `make test-hl` + `make test` + `make lint` green.

## Out of scope / do not touch
- **No L2 / microstructure meta-features** — this is the OHLC-only veto (ADR-008 keeps the
  L2-microstructure version dormant). If OHLC vetoing works on daily, that's the win; if only L2 could
  help, that reopens a shelved question deliberately, not by drift.
- No 1m strategy work; no live enablement; no allocator/risk change; no promotion-gate threshold change.
- No new meta-model architecture — reuse the H2 meta-labeler as-is; only the *primary* and the *feature
  set (OHLC)* change.

## Notes / preconditions
- **Sequencing:** most informative *after* Lever 2 has a survivor to veto — vetoing a strategy whose raw
  Sharpe is already hopeless just trims a hopeless distribution. Reasonable to run in parallel with
  Lever 2 on the current `range_reversion` baseline as a fast first read.
- Ground the reuse in the H2 brief (`research-001-spike-h2-trackb-verdict.md`) and the memory note
  `project_research_h2_first_read` so the daily run is a like-for-like re-point, not a re-derivation.
- Watch the multiple-testing tax: each meta-veto configuration tried is a trial. Keep the search small
  and pre-registered where possible (RESEARCH-001 §K preregistration doc).
