> **OUTCOME 2026-07-16 — ANSWERED NULL. Do not re-run this brief.** Both mechanisms measured to a clean
> negative (DOC-004 [2026-07-16], memory `project_hl_daily_edge_two_runner_concentration`): entry
> selectivity (rejection wick) lifts in-sample but flips sign OOS; every scoped exit knob is a wash. The
> edge is structurally ~2 runners; scoped entry/exit levers can't manufacture medium winners. Code reverted,
> tree clean. **Next lever = shared target-geometry/planner surgery (its own brief) or the keystone redirect
> to Structural-Edge Pivot (350) / Mechanism Edges (400).** The brief below is retained for context only.

# Brief: Lift daily-strategy per-trade Sharpe above the DSR bar (the binding lever)
**Date:** 2026-07-16 (refreshed from 2026-07-08 to fold in the 07-09 two-runner diagnosis)
**Verify:** `make test-hl` + `make lint`   (STRATEGY/EDGE brief — the real acceptance is the harness read below)
**Harness:** `python scripts/run_backtest.py --strategy hl_range_reversion --source hl|yahoo --symbols <SYM> --start <D> --end <D> --slippage-bps 3.5 --variant bt_<name>`
**Track:** HL — strategy code is live-track (`src/strategy/`), edge measured via the backtest harness. **Isolation:** branch. **Slug:** htf-strategy-quality-lift
**Decision context:** ADR-008 (Lever 2 — the *binding* lever). Baseline diagnosis: memory `project_hl_daily_edge_two_runner_concentration` (2026-07-09).

## Why (two paragraphs — the 07-09 diagnosis is the whole point)
The §5 gate read (DOC-004 2026-07-08) is unambiguous about *what* fails: **per-trade risk-adjusted
return.** `hl_range_reversion` has a strong profit factor (2.16 BTC / 2.69 ETH) but a per-trade Sharpe of
only **0.143 BTC / 0.271 ETH**, far under the ~0.56 deflated benchmark (and the promotion gate's
DSR-implied Sharpe >1). More data, more statistical rigor, and order-book microstructure cannot promote a
0.14-vs-0.56 gap — the only lever that can is **making the trades themselves better**.

The 07-09 R-distribution read tells us *why* the Sharpe is low, and it is not thin data — it is
**dispersion**. On BTC 2023→2026 (`--source hl`, gates-off, 12 bps): **84 trades, +42.99R, mean_R 0.512,
std_R 3.566 → Sharpe 0.512/3.566 = 0.143.** Mean R is *healthy*; the std is the problem, and the std is
**~2 outliers**: two `runner_trail_stop` trades contribute **+33.8R (79% of all P&L)**; the top-5 winners
are ~90%; the other **77 of 84 trades are break-even ±1R `stop_hit` scalps.** Effective winner-N ≈ 2. So
the two — and only two — mechanistic levers that can raise Sharpe are: **(a) an exit model that captures
runners systematically** (more *medium* winners raises mean AND cuts dispersion), and **(b) entry
selectivity that removes the ~77 flat scalps** (fewer near-zero trades tightens the distribution). This
brief attacks exactly those two, measured honestly net of 12 bps on the free daily harness, on a
**held-out span**.

## Acceptance criteria (behavioural — WHAT, not HOW)
1. **A measured Sharpe lift on `hl_range_reversion` (or a deliberate variant), net of 12 bps**, over the
   gate-read window class (multi-year 1d, BTC + ETH), reported via `run_backtest.py` and computed as the
   **gate metric `mean_R / std_R` over trades** (NOT the harness headline equity-curve `Sharpe:` line — a
   different, non-gate number). Report per-trade Sharpe, PF, net P&L, trade count, total R **against the
   baseline (BTC 0.143 / ETH 0.271).** "Lift" = higher `mean_R/std_R` achieved by *raising mean_R and/or
   cutting std_R*, without gutting PF or dropping trade count into under-power.
2. **The lift is delivered through one (or both) of the two named mechanisms, each a hypothesis with a
   before/after number:**
   - **(a) Exit model — systematise the runners.** Today the strategy emits only `TP1 = range_mid`;
     runner capture is downstream in the exit/management path (`--exit-style ratchet`, the management
     profile, target geometry beyond mid). Hypothesis: a runner-aware exit turns some of the 77 flat
     scalps into *medium* winners → mean_R up, std_R down. Measure the change in the R-histogram, not just
     the summary.
   - **(b) Entry selectivity — cut the flat scalps.** Skip the low-quality range touches that produce the
     ±1R churn. The plugin docstring names a concrete, DoopieCash-motivated candidate: the **rejection-wick
     ("afwijzing") confirmation** — a bar that pierces the range extreme intrabar but *closes back inside*
     is a stronger fade than a plain touch. Other candidates: a tighter `range_pct` band, or regime/ATR
     gating. Each filter is justified by what it does to the net-R distribution.
3. **No overfitting theatre — measure on a HELD-OUT span.** Train/tune on one span, confirm on another
   (e.g. train 2020–2024 via `--source yahoo` BTC-USD/ETH-USD 1d, confirm 2025–2026; or split the HL
   window). A lift that evaporates out-of-sample is a **null result, recorded as such** in DOC-004.
4. **NO broad parameter/entry sweep.** With effective winner-N ≈ 2, a grid search *overfits ~2 data
   points* and pays the multiple-testing tax (every trial raises the DSR bar for the whole registry). Run
   a small number of *pre-registered, mechanistically-motivated* hypotheses (AC #2), not a sweep. This is a
   hard constraint, not a preference.
5. **Candidate for a re-gate.** If a change pushes a config's per-trade Sharpe near/over the bar, hand it
   to `daily-strategy-cpcv-gate-read` (Lever 1) for a definitive §5 read. That handoff — not a
   self-declared "it works" — is the only promotion path.
6. **Track hygiene:** existing tests stay green; new/changed strategy behaviour is unit-tested;
   `--variant bt_*` on every run, never `live`; canonical `data/hl_trading.db` untouched (write to a
   throwaway `--db`). `make test-hl` + `make lint` green. Also run `make test-unit` once (fast; catches
   registry / empty-DB skew per memory `project_worktree_empty_db_test_skew`).

## Files likely in play (starting points, not a mandate — this is WHAT, the implementer chooses HOW)
- `src/strategy/plugins/hl_range_reversion.py` — the entry band (`range_reversion_long_max/short_min`),
  the initial stop (`_stop_px`), and `TP1 = range_mid`. Entry-selectivity lever (b) lives here. The
  rejection-wick confirmation needs bar high/low — available in the OHLC harness bars, **not** in the live
  1m snapshot today (docstring gap): see the parity caveat in Notes.
- The **exit / management path** for runner capture (lever a): `--exit-style ratchet` in
  `scripts/run_backtest.py`, the management profile keyed by `SETUP_ID`, and the target-geometry / ratchet
  work (briefs `hl-target-geometry-3r-vs-reachable.md`, `hl-ratchet-frozen-ab-run.md`; memory
  `project_hl_trade_analysis_20260615` warns the ratchet early-return can make the Chandelier trail dead
  code — verify the trail is actually live before crediting it with the runners).
- `src/features/*` — if a new entry filter needs a feature (e.g. bar rejection-wick geometry), add it to
  the **shared** feature library so live and research call the same pure fn (RESEARCH-001 parity contract).
- Reference method: DoopieCash S/R (`reference_doopiecash_traden_method`, `project_doopiecash_structural_features`).

## Out of scope / do not touch
- **No 1m strategy work** — the 1m book is paused (ADR-008 / 2026-06-20 pivot). Daily only.
- No L2 / microstructure / archive / 1m-synthesis (shelved, ADR-008).
- No live enablement, no allocator change, no promotion-gate threshold change — this brief *measures*
  edge; enabling anything is gated on a clean §5 PASS via Lever 1.
- **Do not touch the allocator** — PR #50 (per-symbol weights, weight-0 trap) is merged; its only remaining
  step is deploy, tracked separately.

## Notes / preconditions
- **Precondition: start from an up-to-date master.** PR #50 merged into master today; the current branch
  `hl-allocator-per-symbol-weights` is merged. `/implement` must branch off a synced master (`git fetch`
  + fast-forward) so this work sits on top of the allocator fix.
- **Parity caveat (train-serve skew — the #1 prod risk):** the harness has full OHLC bars (high/low/close)
  that the *live 1m feature snapshot does not expose per-bar today.* An entry filter that only works with
  bar geometry (e.g. rejection-wick) can lift the *backtest* without being live-wireable yet. That is
  acceptable for **measuring** edge (this brief's job), but flag any such lever explicitly — its live
  path is a follow-up (wire the bar-geometry feature into the shared `src/features/*` lib). Prefer levers
  expressible in features the live engine already has where possible.
- **Lever sequencing (ADR-008), for orientation:** Lever 2 (this brief) is the *binding* lever — run it
  first. Lever 3 `ohlc-meta-veto-on-daily-strategies` can run *in parallel* as a fast read on the current
  `range_reversion` baseline (most informative once Lever 2 yields a survivor to veto). Lever 1
  `daily-strategy-cpcv-gate-read` is last — it adds rigor/selection but cannot manufacture edge; it only
  matters once a candidate is genuinely close to the bar. Any candidate this brief pushes near the bar
  hands off to Lever 1 (AC #5).
- **Honest framing to hold onto (the negative is a first-class outcome):** if a runner-capturing exit
  model does NOT produce more medium winners with a *held-out* Sharpe lift, and entry selectivity does NOT
  tighten the distribution, then Lever 2 is answered **NO** — "no daily `range_reversion` edge clears
  fees" — and that clean negative is the keystone's answer. It redirects to the Structural-Edge Pivot /
  Mechanism-Edges track (Notion roadmap 350/400), not to another sweep. Record it as such in DOC-004.
- This is an open-ended research brief, not a one-shot spec: expect several harness runs. Timebox, and
  report negative results as first-class outcomes.
