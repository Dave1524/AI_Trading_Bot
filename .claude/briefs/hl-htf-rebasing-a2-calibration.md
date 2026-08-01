# Phase A2 — Per-timeframe calibration + go/no-go (HTF re-basing epic)

> Promoted from `.claude/briefs/hl-htf-rebasing-epic.md` (Phase A2). **A1 is DONE** (HTF run-loop
> substrate: `StrategyMeta.bar_interval`, `hl_features_interval()` per-interval snapshots, 4h in
> `CandleAggregator`, per-interval TA-agent evaluation). A2 is **research only — no deploy.** Its
> output is a written GO/NO-GO + winning `bar_interval` per candidate, plus two strategy-geometry
> fixes that make the candidates testable at HTF.

## Why (context)

The live 1m book is fee-dominated (gross ~2 bps/trade < ~12 bps round-trip cost). A2 decides which of
the three positive-at-1d setups actually clear cost at a longer horizon, using the honest-cost harness
— so A3 only ever deploys a setup that passed a real multi-regime test. The method is the
`hl_trend_continuation` go/no-go template (`bf8a361`): net-of-12bps, reject Sharpe-flattery, demand
bear-regime survival. trend_continuation already failed it (stays paused) — A2 may legitimately
NO-GO every candidate too, in which case (A) collapses into the prune phase (P).

## Candidates (Phase-1 signal — adequate N, positive 1d expectancy)

- `hl_range_reversion` — fade range extremes. Positive 1d across BTC & ETH.
- `hl_onderbreking` — trend-interruption. Positive 1d across BTC & ETH.
- `hl_v_reversal` — V-reversal. Positive at 1d, **split at 1h**.

Out of scope as candidates: `hl_trend_continuation` (NO-GO, paused); `hl_abrupte_ontsnapping`
(prune candidate — A2 only makes it *testable*, see below; if still net-negative once testable it
goes to P, not A3).

## The precise finding (VERIFIED against code — confirm, do not re-derive)

- **Harness CLI is ready.** `scripts/run_backtest.py`:
  `--strategy <setup_id> --source yahoo --symbols <ticker> --start <ISO> --end <ISO> --interval <1d|1h|15m> --capital --taker-fee-bps --slippage-bps --variant <bt_*> --db --report`.
  It loads the registered strategy, replays through the **real** risk+exit+fee pipeline over yfinance
  OHLC, and writes R-tagged trades to `hl_trade_journal`. `default_backtest_config(bar_interval=...)`
  already carries the `timeframe_params` overlay (`_TIMEFRAME_PARAMS`, `pipeline_backtester.py:103`).
- **Honest cost = 12 bps round trip.** Pass `--taker-fee-bps 5 --slippage-bps 1` per leg (charged
  symmetrically entry+exit → ~12 bps). Default is back-compat 0.0 — A2 must pass the cost flags.
- **yfinance window caps (HARD — `bf8a361` lesson).** `1h` AND `15m` are both capped at **730 days**
  (≈ Jun 2024→now, a bull window). `1d` reaches multi-year. ⇒ **the only reachable bear proxy is
  `1d` 2022** (e.g. ETH `--interval 1d --start 2022-01-01 --end 2022-12-31`). There is no 1h/15m
  2022. State this in every verdict.
- **`timeframe_params` overlay is the ONLY tuning surface — never hardcode a per-interval constant**
  (`16e4ffc` lesson: the recommended daily `rel_volume_min=2.2` *starved* the setup to 0 trades;
  1.8 was right). Tune via `config["timeframe_params"][interval][setup_id] = {...}`; live 1m is the
  no-op identity fallback. Rows live in `src/backtest/pipeline_backtester.py` (`_TIMEFRAME_PARAMS`)
  for research; promote a winning row into BOTH live config homes only in **A3**, not here.
- **`hl_range_reversion` stop geometry — verify before "fixing".** The hint itself is side-correct
  (`hl_range_reversion.py:20-22`: LONG → `range_low*(1−buf)`, SHORT → `range_high*(1+buf)`). The
  reported HTF breakage is upstream: range levels come from `range_levels.py`
  (`RANGE_WINDOW_BARS_DEFAULT = 1440` ≈ 24h **of 1m bars**). On a per-interval snapshot (A1), 1440
  *HTF* bars is a 240-day window at 4h — so the structural extreme is stale vs. the day's move and the
  stop lands on the wrong side of entry. **First confirm whether A1's per-interval range already
  resolved this**; if not, the fix is an **interval-aware range window** (scale `RANGE_WINDOW_BARS`
  by interval, or express the window in wall-clock hours), NOT the buffer sign.
- **`hl_abrupte_ontsnapping` testability** is half-done (`16e4ffc`: ATR-fraction retest band +
  per-interval `rel_volume_min`). A2 only confirms it now fires >0 trades at 1h/1d. If it does and is
  still net-negative → prune (P). If it fires 0, finish the band tuning enough to be testable.
- **Variant isolation.** Every A2 run uses a `bt_*` variant (e.g. `bt_a2_{setup}_{sym}_{interval}`),
  never `variant='live'`. No metric may mix them.

## Goal

For each of the three candidates: a written **GO / NO-GO + winning `bar_interval`**, backed by
honest-cost backtests across BTC & ETH at 15m/1h/1d, plus the bear proxy (1d 2022). Plus: the two
geometry fixes that make `hl_range_reversion` and `hl_abrupte_ontsnapping` testable at HTF.

## Approach (WHAT — implementer owns code)

**Code prep (sequential — must precede the sweep).**
1. **`hl_range_reversion` HTF range window** — confirm/fix per the finding above (interval-aware
   range window if A1 didn't already cover it). TDD the window scaling.
2. **`hl_abrupte_ontsnapping`** — confirm >0 trades at 1h/1d via the harness; minimal band tuning if
   not, enough to be testable.
3. **Tuning surface** — ensure each candidate's HTF-relevant thresholds are reachable through
   `timeframe_params` (add the keys to each strategy's config read + `_TIMEFRAME_PARAMS` rows if a
   knob isn't yet overlay-routed). No hardcoded per-interval constants.

**Calibration sweep (the fan-out).** For each candidate × {BTC-USD, ETH-USD} × {15m, 1h, 1d}: run
`run_backtest.py` net-of-12bps over the max reachable window; sweep the candidate's key thresholds
through `timeframe_params`; **tune on BTC, validate out-of-sample on ETH** (and cross-check the
reverse). Plus the bear proxy run: each candidate, `1d`, 2022, BTC + ETH.

**Synthesis (go/no-go judgment — Opus).** Per candidate, decide GO only if it clears ALL three bars:
1. **Plausible Sharpe** — `< ~3`. Sharpe 4+ = directional flattery / tiny-sizing inflation → reject.
   Cross-check that position sizes are realistic (not near-zero equity variance).
2. **Regime robustness** — NOT net-negative net-of-cost in the 1d-2022 bear proxy.
3. **Net dollars** — positive net $/trade after 12 bps, not just positive R, with adequate N.
   A 1h GO is **provisional** (bull-flattered ~1yr window) pending Phase-2 Track-A HL-archive replay.
   Record the winning interval, N, WR, net-R, net-$, Sharpe, and the bear-proxy result.

## Fan-out matrix (for the workflow)

```
candidates × symbols × intervals   = 3 × 2 × 3 = 18 calibration runs
bear proxy                          = 3 × 2 × {1d-2022} = 6 runs
                                      ─────────────────────────────
                                      24 honest-cost backtests → 3 per-candidate verdicts
```

Each run is independent (different strategy/symbol/interval/variant) → genuine parallel fan-out.
Synthesis is one judgment per candidate over its own runs.

## TDD / verification

- Range-window scaling (if fixed): a 4h per-interval snapshot yields a structural extreme on the
  correct side of a SHORT entry; LONG mirror; 1m path byte-identical (regression).
- `hl_abrupte_ontsnapping` fires >0 trades at 1d on a known window.
- `timeframe_params` rows resolve per interval (extend `test_timeframe_params.py` if new keys added).
- Every backtest run records a `bt_*` variant; assert no `variant='live'` rows written.
- `make test-hl` + `make test-unit` (geometry/param changes) + `make lint`. **`make test` (full)**
  only if the change touches the integration e2e (the range-window fix might).
- **No deploy. No live config change.** Promotion of winning `timeframe_params` rows into the live
  config homes is **A3**.

## Output / record

- A per-candidate verdict block appended to `DOC-004` under the NEXT section: GO/NO-GO, winning
  `bar_interval`, the metrics table, the bear-proxy result, and the 1h-provisional caveat.
- Update the epic brief's A2 exit-criteria line with the verdicts.
- Memory: extend `project_backtest_harness_epic` / `project_hl_no_trade_zone_entry_gap` with the
  calibration outcomes (which setups graduate to A3, which fall to P).

## Exit criteria

Three written GO/NO-GO verdicts with winning intervals; `hl_range_reversion` + `hl_abrupte_ontsnapping`
testable at HTF; all runs `bt_*`-isolated; tests + lint green; nothing deployed. → If ≥1 GO, **A3**
(deploy the GO candidates on their winning interval). If all NO-GO, skip A3 → **P** (prune).

## References

- Epic: `.claude/briefs/hl-htf-rebasing-epic.md`. Method template: `bf8a361` (trend_continuation
  go/no-go), `16e4ffc` (timeframe_params / interval stops — DON'T re-derive), `c1ecd37` (harness).
- Key files: `scripts/run_backtest.py`, `src/backtest/pipeline_backtester.py` (`_TIMEFRAME_PARAMS`
  :103), `src/strategy/timeframe_params.py`, `src/strategy/plugins/hl_range_reversion.py` (20-22, 93),
  `src/strategy/plugins/abrupte_ontsnapping.py`, `src/features/range_levels.py`
  (`RANGE_WINDOW_BARS_DEFAULT` 26), `Docs/DOC-004` NEXT section.
</content>
