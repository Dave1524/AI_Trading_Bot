# Brief: Target geometry — 3R-minimum vs reachable-next-level (Track-B screen)

**Date:** 2026-06-28   **Verify:** `make test-hl` + `make lint` (research runner; no engine behaviour change)
**Spec / boundary:** `Docs/Research_Specs/RESEARCH-001-meta-labeling-research-factory.md` (§5 promotion-weight boundary) · harness = `src/backtest/`, `scripts/run_backtest.py`

> **What this is.** The cheapest possible test of one open strategy question: **does forcing a
> higher-asymmetry take-profit (a ≥3R-minimum first target) beat the currently-shipped "nearest
> reachable structural level, low net-R floor" rule?** It runs the EXISTING Yahoo/Track-B harness
> twice per cell — once per target-geometry rule — at honest cost, and outputs a paired triage table.
> **Binding ruling (RESEARCH-001 §5): Yahoo data is a THESIS SCREEN ONLY — zero promotion weight.**
> Nothing here promotes or deploys anything; the survivor (if 3R wins) becomes a *separate*
> `target_planner` config-change brief.

## Why (the open question, in one paragraph)

The keystone is "can any strategy clear ~12–16 bps fees net?" — and the only thing that flips the sign
is a **bigger gross move per trade**. Dave's trading thesis (DoopieCash) is HTF bottom-of-range entry
with **asymmetric, longer targets (he wants ~3R)**. The structural-R Phase-1 work shipped a *different*
asymmetry: the first target is the **nearest** published structural level that clears a **low** net-R
floor (`min_net_r` default **0.5**), with an arithmetic `min_r=1.5` / `min_r_range=2.0` fallback. That
is "take the close, reachable level," the **opposite** of "force 3R." A flat 3R arithmetic target was
historically rejected because far targets never fill (`target_hit ≈ 0` was a big share of the original
bleed). So the honest question is empirical, not philosophical: **on the GO candidates at HTF, does a
3R-minimum first target capture more net P&L, or does its lower fill rate make it worse?** This brief
makes the harness answer it.

## The precise finding (VERIFIED against code — confirm, do not re-derive)

- **The two rules are pure config presets — ZERO live-code change.** `compute_target_plan` reads
  `min_net_r` (default 0.5), `min_r` (1.5), `min_r_range` (2.0), `structure_target` (True), `k_trail`
  (3.0) straight from the config dict (`src/exits/target_planner.py:253,247,249,276,308`).
  `PipelineBacktester` passes its `self._config` wholesale to `compute_target_plan`
  (`src/backtest/pipeline_backtester.py:324-325`). And `default_backtest_config`
  (`pipeline_backtester.py:96-124`) **deliberately omits** `min_net_r`/`min_r`/`min_r_range` — so the
  calculator defaults ARE the shipped control. Overlaying those three keys onto the config dict flips
  the rule. No edit to `target_planner.py` or any live file.
- **Rule A (control = shipped behaviour):** config as-is → structural **nearest** level clearing
  `min_net_r=0.5`, arithmetic fallback `min_r=1.5` / `min_r_range=2.0`
  (`_structural_net_target` picks the nearest qualifying level, `target_planner.py:282-303`).
- **Rule B (3R-minimum):** overlay `{"min_net_r": 3.0, "min_r": 3.0, "min_r_range": 3.0}` → the
  structural selector now accepts only a level whose net R ≥ 3.0 (still the **nearest such** — i.e.
  "nearest real level beyond 3R," not a blind arithmetic 3R), and when no structural level qualifies
  it falls to an arithmetic 3R target. This is exactly the geometry whose fill-rate cost we want to
  measure.
- **Backtester exit mechanics decide which lever bites (`pipeline_backtester.py:374`):** *"TRENDING
  (trailing multiplier set) trails the runner with no fixed TP; RANGE exits at the fixed first
  target. Partial scale-out is a Phase-1 non-goal."* So:
  - **`hl_range_reversion` (RANGE)** exits at the **fixed first target** → first-target geometry is
    THE lever; this is the primary subject (and the most direct match to Dave's "bottom-of-range +
    longer TP").
  - **`hl_v_reversal`** lands its regime from the classifier at signal time; in TRENDING it **trails
    the runner** (Chandelier `k_trail`), so the first-target rule matters less and `k_trail` is the
    runner lever. Report the per-trade regime mix so each cell is interpretable.
- **Cost is already injectable** via `config["taker_fee_bps"]` / `config["slippage_bps"]`
  (`run_backtest.py:122-125`); 12 bps = 2.5 fee + 3.5 slip per leg; 16 bps = 4.5 + 3.5 (SME base-tier,
  per the Tier-0 brief). Yahoo default slip is 0 — this screen sets it explicitly.
- **No Tier-0 sweep runner exists yet** (`scripts/run_tier0_screen.py` absent; `data/research/` absent).
  This brief writes its own small, self-contained runner rather than depending on it.

## Acceptance criteria

1. **A research-only sweep runner** (`scripts/run_target_geometry_screen.py`) drives the existing
   `PipelineBacktester` over the run matrix **twice per cell** (Rule A and Rule B), collecting per cell:
   net P&L (USD), Profit Factor, trade count `N`, win rate, **target-hit rate**, **avg realized R/trade**
   (`total_r / closed_trades`), and max DD. It REUSES `PipelineBacktester`, `YahooDataSource`,
   `default_backtest_config`, and `src/backtest/reports.compute_metrics` — it does not re-implement the
   backtester.
2. **The two rules are config-preset overlays** (verified seam above), zero edit to `target_planner.py`:
   - `reachable` (control) = `{}` (no overlay; calculator defaults).
   - `runner_3r` = `{"min_net_r": 3.0, "min_r": 3.0, "min_r_range": 3.0}`.
3. **Run matrix:**
   - **Strategies:** `hl_range_reversion`, `hl_v_reversal` (the HTF GO candidates).
   - **Timeframes:** `1d` (the multi-year control row) and `4h`.
   - **Cost scenarios:** `12bps` (`taker 2.5 / slip 3.5` per leg) and `16bps` (`taker 4.5 / slip 3.5`).
   - **Symbols:** `BTC-USD`, `ETH-USD` (pooled report; per-symbol retained). Source = `yahoo`,
     gates-OFF. **Window:** longest Yahoo history available per interval (state the actual start/end;
     note the ~730-day yfinance ceiling on 4h and that it is a bull-flattered window).
4. **Triage table — the deliverable.** One row per `(strategy × timeframe × cost × rule)` plus a
   **paired Δ(B−A)** summary row per `(strategy × timeframe × cost)` with the verdict flag:
   `KEEP-3R` (B net P&L beats A by a stated margin), `NO-DIFF` (within tolerance), or `WORSE`. Written
   as CSV under `data/research/target_geometry/` **and** printed as a readable summary. The paired
   Δ is the actual answer to the question.
5. **Honesty annotations on the output** (so it can never be mis-read as promotion evidence):
   - Header banner: `THESIS SCREEN — Yahoo gates-OFF — ZERO promotion weight. Promotion requires Tier 2
     (CPCV + L2 archive + VPIN). See RESEARCH-001 §5.`
   - Flag every cell where `N < 3000` (the quant min sample) as `UNDERPOWERED` — most HTF/Yahoo cells
     will be; that is expected for a screen.
   - For each cell, also print the **regime mix** (% RANGE vs TRENDING trades) so the reader knows
     whether the fixed-target lever or the runner-trail dominated.
6. **Research isolation (HARD).** The runner writes its journal to a **research DB under
   `data/research/target_geometry/` (e.g. `journal.db`)** — NEVER the canonical `data/hl_trading.db`.
   All trades `variant=bt_*`. The module imports nothing from `agents.`, `executor.`, or
   `scripts.run_hl`. `make test-hl` + `make lint` stay green.

## Files to create

- `scripts/run_target_geometry_screen.py` — the sweep runner. Pure-function core (testable) +
  thin `main()`:
  - `TARGET_PRESETS = {"reachable": {}, "runner_3r": {"min_net_r": 3.0, "min_r": 3.0, "min_r_range": 3.0}}`.
  - `apply_target_preset(name, base_config) -> dict` — returns a copy of `base_config` with the preset
    keys overlaid (and cost keys if passed); never mutates the input.
  - `COST_SCENARIOS = {"12bps": (2.5, 3.5), "16bps": (4.5, 3.5)}` (fee/leg, slip/leg).
  - A matrix loop building config via `default_backtest_config(interval)` → overlay cost → overlay
    preset, instantiate `PipelineBacktester` against `YahooDataSource`, run, and harvest metrics.
  - `target_hit_rate(closed_trades)` / equivalent — share of trades whose exit reason is the take-profit
    target vs stop / `runner_trail_stop` / time-stop (derive from the backtester's per-trade exit
    reasons or the journal rows; reuse whatever the harness already records — do not invent a new exit
    taxonomy).
  - `build_triage_row(...)` and `paired_verdict(row_a, row_b, margin)` — pure, return dict rows;
    `paired_verdict` emits `KEEP-3R | NO-DIFF | WORSE`.
  - CSV writer to `data/research/target_geometry/<timestamp-or-fixed>.csv` + printed summary with the
    honesty banner. (Pass any timestamp in from `main()`/args — do not call `Date.now()`-style clocks
    inside pure helpers.)
- `tests/unit/test_hl_target_geometry_screen.py` — co-located-equivalent unit tests (named `test_hl_*`
  so `make test-hl` picks them up; the `-k` HL subset skips non-`test_hl_*`).

## Files to modify

- **None in live code.** The experiment is entirely a new research script. (If a single-cell CLI rerun
  is wanted later, a thin additive `--target-preset` passthrough on `run_backtest.py` is a *possible*
  follow-up, but it is **out of scope here** — keep blast radius zero.)

## Test plan (TDD; all pure, no network)

- `apply_target_preset("runner_3r", base)` sets `min_net_r=3.0`, `min_r=3.0`, `min_r_range=3.0` and
  leaves every other key of `base` byte-identical; `apply_target_preset("reachable", base)` returns an
  equal-but-not-same dict (no mutation, no preset keys added).
- `paired_verdict`: B net > A net by > margin → `KEEP-3R`; |Δ| ≤ margin → `NO-DIFF`; B net < A net −
  margin → `WORSE`.
- `build_triage_row` carries through net P&L / PF / N / win rate / target-hit rate / avg R / max DD and
  sets `UNDERPOWERED` when `N < 3000`.
- `target_hit_rate` on a hand-built set of closed trades with mixed exit reasons returns the correct
  target-vs-other fraction (and 0.0 on an empty set, no divide-by-zero).
- **Isolation test:** importing the runner module pulls in nothing from `agents.` / `executor.` /
  `scripts.run_hl` (mirror the existing research-isolation assertion pattern).
- Gate: `make test-hl` + `make lint` green. **No `make test` (full) needed** — research-only, no live
  `target_planner`/integration-e2e surface is touched (this is why the gate is the lighter HL subset,
  not the full suite the Phase-1 brief required).
- **The run itself is the real deliverable** (not a unit test): execute the full matrix and paste the
  triage table + paired Δ into `DOC-004` / the RESEARCH-001 registry. Record the exact Yahoo windows.

## Out of scope / do not touch

- **The banked-partial + scale-out ladder is NOT testable in Track-B and must NOT be faked.** The
  backtester treats partial scale-out as a non-goal (`pipeline_backtester.py:374`): TRENDING trails a
  single runner, RANGE exits one fixed target. So "bank 1:2, let a runner go to 3R+" cannot be
  faithfully simulated here. This screen tests **first-target geometry** (Rule A vs B). The closest
  proxy for the runner half is an **optional** `k_trail` sweep (e.g. 3.0 vs 4.0/5.0) on the TRENDING
  cells — include it only if cheap; otherwise note it as the follow-up. The faithful partial-ladder
  test is a live paper soak or a separate harness-fidelity upgrade.
- **No promotion, no deploy, no live config change.** If `runner_3r` wins net, the `target_planner`
  config change (committed into both HL config homes) is a SEPARATE brief gated on a Tier-2 verdict.
- **No CPCV / DSR / MC ruin / GARCH / archive / VPIN** — Tier-2 promotion machinery, not this screen.
- **No parameter tuning** beyond the two declared presets (+ optional `k_trail`). No new strategy, no
  edit to `target_planner.py` / `stop_engine.py` / `run_backtest.py`.
- **Canonical `data/hl_trading.db` is untouched.** Research DB only.
- Track boundary: HL-only, zero `contracts` / Polymarket / shared `config.risk.*` change.

## Notes / preconditions (confirmed this session)

- VERIFIED seams (line refs above): `target_planner` reads the four target knobs from `self._config`;
  `default_backtest_config` omits them so defaults = control; cost is injectable; backtester regime
  exit mechanics. Re-confirm before coding only if the files have moved.
- `hl_range_reversion` is the primary subject (RANGE → fixed first target → geometry bites cleanest)
  and the most direct match to Dave's bottom-of-range thesis; `hl_v_reversal` is the secondary,
  regime-mixed row.
- Research deps already present (the harness ships); no `requirements-research.txt` change.
- Expected shape of the result (state it, then let the data rule): `runner_3r` likely shows **higher
  avg R per win but lower target-hit rate** — the open question is whether net P&L/PF rises or falls
  once the unfilled 3R targets stop out. A `WORSE` verdict is a perfectly valid, useful outcome (it
  confirms "reachable" was right and closes the question).
- References: `.claude/briefs/research-tier0-htf-sanity-screen.md` (sweep-runner + honesty-banner
  template), `.claude/briefs/hl-structural-r-phase1-structural-stops-targets.md` (the shipped target
  rule being challenged), `Docs/Research_Specs/RESEARCH-001-meta-labeling-research-factory.md` (§5
  promotion boundary). Memory: `project_hl_r_structure_root_cause`, `project_hl_trade_analysis_20260615`
  (the runner-trail dead-code / premature-breakeven history), `project_backtest_harness_epic`.
</content>
</invoke>
