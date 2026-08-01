# Phase A2 — Per-timeframe calibration + go/no-go (HTF re-basing epic)

> **Epic:** `.claude/briefs/hl-htf-rebasing-epic.md`. This is the second of five phases.
> **Gate in:** A1 (HTF run loop) is shipped — a strategy can declare `bar_interval` and the engine
> evaluates it on that interval's bar close against that interval's features. A2 does **not** deploy
> anything live; it decides *which* timeframe (if any) each candidate should run on, and fixes the two
> known geometry bugs so the candidates are testable at all.

## Why (context)

The epic thesis is that the live 1m book is fee-dominated (~1.8–2.0 bps gross captured vs ~12 bps
round-trip cost) and the only lever that flips the sign is a **bigger gross move per trade**, bought
with a **longer holding horizon**. A1 made it *possible* to run a setup on a higher timeframe; A2 is
where we earn the right to do so with evidence. The Phase-1/Track-B exercise already surfaced three
setups with adequate N and positive 1d expectancy — `hl_range_reversion`, `hl_onderbreking`,
`hl_v_reversal` — and already produced one NO-GO (`hl_trend_continuation`, Sharpe-flattered bull-only,
1d-2022 bear net-negative) whose *method* is the template here. A2 runs that same honest-cost
multi-regime go/no-go on the three candidates, per timeframe, and records a verdict + winning interval
for each. It is research-only: nothing here touches the live book.

## Approach (WHAT — implementer owns the code)

**Fix the two known geometry bugs first** (a candidate that can't fire can't be calibrated):

1. **`hl_range_reversion` HTF stop-hint geometry.** At daily bars the `range_low ± buffer` stop hint
   lands on the wrong side for SHORT entries — the session range adapts slower than the day's move, so
   the hint sits inside the move, spams side-violation warnings, and falls back to the ATR planner.
   Make the hint **side-correct and interval-aware**: anchor to the structural level relevant to the
   *entry side* (resistance-side for SHORT, support-side for LONG), or drop the hint entirely at HTF
   and rely on the interval-aware ATR plan. Decide which via the harness — whichever gives the cleaner
   net-of-cost result is the keeper.
2. **`hl_abrupte_ontsnapping` testability.** The ATR-fraction retest band shipped in `16e4ffc` was the
   half-fix; confirm the setup now fires **>0 trades** at 1h and 1d in the harness. If it fires but is
   net-negative after cost at every interval, it is a **prune** candidate (hand it to Phase P), not a
   calibration candidate — flag it, don't tune it further.

**Then calibrate each of the three candidates per timeframe:**

- **Per-interval retune through the `timeframe_params` overlay only.** Sweep each candidate's
  thresholds — ADX/ATR regime gates, retest bands, rel-volume minimums, lookbacks — **per interval**
  via the overlay. Never hardcode a per-interval constant: the `16e4ffc` lesson is that a brief's
  recommended `rel_volume_min=2.2` *starved* the daily setup where 1.8 was correct, so the right value
  is interval-specific and must be discovered, not assumed.
- **Tune on one symbol, validate out-of-sample on the other.** Tune on BTC, validate on ETH; then
  reverse. A parameter set that only survives on its tuning symbol is overfit and does not count as GO.
- **Honest-cost multi-regime go/no-go** (the `bf8a361` template). Net of the 12 bps round-trip cost.
  A candidate is **GO** at an interval only if it clears all three:
  1. **Plausible Sharpe** — below ~3. Sharpe 4+ is directional flattery / tiny-sizing inflation;
     reject it even if dollars look positive. Cross-check that position sizes are realistic.
  2. **Regime robustness** — not net-negative in the only reachable bear proxy, **1d 2022**. Note the
     yfinance window cap: 1h/15m data is limited to ~730 days, so 2022 is **1d-only** — a 1h or 15m GO
     is *provisional* and must be labelled as such (pending the Phase-2/Track-A HL-archive replay,
     which is a separate epic).
  3. **Positive net dollars** after cost — not just positive R. R can be positive while dollars bleed.
- **Record the verdict.** Write a GO/NO-GO + winning `bar_interval` for each of the three candidates
  into `DOC-004` (the *NEXT — HTF re-basing* section), with the evidence (interval, regime windows,
  net $, Sharpe, N).

## Files to modify

- `src/strategy/plugins/` (the `hl_range_reversion` plugin — stop-hint geometry fix)
- `src/strategy/plugins/` (the `hl_abrupte_ontsnapping` plugin — only if the testability confirm needs
  a touch; the retest band already shipped)
- `src/strategy/timeframe_params.py` (per-interval overlay rows for the three candidates)
- `Docs/DOC-004-Development_Plan.md` (record per-candidate verdict + winning interval)

## Files to create

- None required (research uses the existing harness + overlay). If a calibration sweep helper is
  warranted, add it under `scripts/` as a research-only tool writing `variant=bt_*`.

## TDD (`make test-hl`)

- **`hl_range_reversion` SHORT stop hint is side-correct at HTF:** given a daily bar with a SHORT entry
  near the range high, the emitted `stop_px` sits **above** entry (loss direction), not below — no
  side-violation, no fallback warning.
- **`hl_range_reversion` LONG mirror:** SHORT-fix must not break the LONG case — LONG hint stays below
  entry.
- **`hl_range_reversion` hint is interval-aware:** the 1m hint geometry is unchanged (regression); the
  HTF hint resolves to the side-relevant structural level (or is absent and falls back to ATR cleanly).
- **`hl_abrupte_ontsnapping` fires at HTF:** given an HTF window with a qualifying breakout+retest, the
  setup emits ≥1 signal (proves testability); given a window with none, it emits zero (no false fire).
- **Honest-cost verdict reproducibility:** a fixed candidate + fixed interval + fixed seed window
  through the harness yields a deterministic net-$/Sharpe/N tuple so the recorded verdict is auditable.
- **Research isolation guard:** every trade the calibration writes carries `variant=bt_*`; a query
  filtered to `variant='live'` returns none of them.

## Exit criteria

- A written **GO/NO-GO + winning `bar_interval`** recorded in `DOC-004` for each of the three
  candidates (`hl_range_reversion`, `hl_onderbreking`, `hl_v_reversal`).
- `hl_range_reversion` HTF stop-hint geometry fixed (side-correct, interval-aware) and proven by test.
- `hl_abrupte_ontsnapping` either confirmed testable-and-kept, or explicitly flagged **prune** and
  handed to Phase P.
- Every backtest trade is `variant=bt_*`, never mixed with `variant='live'`; honest cost = 12 bps
  round trip. **No live deploy** — A2 changes nothing in the running book.
- `make test-hl` green. (No live-path/e2e change here, so full `make test` is not gating for A2 —
  but run `make lint`.)

## Constraints (epic cross-cutting rules — honour verbatim)

- **HL-isolated:** no `contracts` import, no Polymarket / shared `config.risk.*` change.
- **Both config homes:** any HL risk/strategy knob → `src/risk/hl_default_risk_config.py` AND
  `scripts/run_hl.py`.
- **Research isolation:** backtest trades `variant=bt_*`, never mixed with `variant='live'`.
- **Honest cost model:** 12 bps round trip (taker + slippage).
- **Failure-safe:** every HTF path falls back to 1m on warmup / absent features.
