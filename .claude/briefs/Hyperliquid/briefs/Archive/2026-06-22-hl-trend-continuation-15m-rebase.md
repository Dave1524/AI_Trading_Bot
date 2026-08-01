# Brief: HL trend_continuation 15m re-base — honest-cost validation (go/no-go)
**Track:** Hyperliquid  **Date:** 2026-06-22  **Type:** backtest cost-realism fix + strategy-validation experiment
**Origin:** Post-deploy review of `fix-hl-interval-aware-stop-cost-floor` (2026-06-22). `hl_trend_continuation` was PAUSED 2026-06-20 (`ec173e7`) as the dominant live loser (~89% of loss-R over n=218, on **1m**). A fresh backtest of the paused strategy across timeframes shows it is positive on **15m** (BTC +61R / ETH +61R over the last ~60d, Sharpe ~5) — but the result is confounded and CANNOT be trusted to un-pause as-is. This brief makes the backtest cost-honest and the validation regime-robust so we get a real go/no-go.

## Why (evidence — three confounds, in priority order)
1. **The sim under-charges cost by ~2×.** `PipelineBacktester` charges only `taker_fee_bps` (2.5/leg = **5 bps round-trip**) and records **`slippage_bps: 0.0`** hardcoded (`pipeline_backtester.py:445`). Real HL is **~12 bps round-trip** (≈5 bps taker + 5–15 bps slippage) — the very number the new cost floor uses (`edge_vs_cost_round_trip_bps=12.0`). At the 15m trade rate (~4/day → 238 trades/60d) that ~7 bps/trade gap is ≈1.7R of unmodeled drag — enough to flip the sign. **No verdict is meaningful until the sim charges the real round-trip.**
2. **15m yfinance is hard-capped at ~60 days** → a single recent (bull-ish) regime, no out-of-sample. The bear-window test that sank trend_continuation at 1d (ETH 2022: −1.4R, Sharpe −0.92) is impossible at 15m on yfinance. A Sharpe ~5 over 60 days is almost certainly directional flattery, the same pattern seen at 1h/1d.
3. **The live failure was on 1m; this backtest is 15m.** Positive 15m numbers argue for *re-basing the timeframe*, NOT un-pausing the 1m config. Un-pausing the toggle resumes the strategy where it actually bled.

R/trade is already sane (0.26–0.61R across timeframes) — the cost FLOOR fixed tiny-stop inflation, so the high Sharpe is window flattery, not sizing inflation. The job here is cost realism + regime robustness, not stop geometry.

## What (the task)
1. **Make the backtest cost model honest** — the single highest-leverage fix. The sim must charge a realistic round-trip (fee + slippage), configurable, so research numbers are net-of-true-cost.
2. **Re-run `hl_trend_continuation` validation** at 15m and 1h with honest cost, across every window yfinance allows, and produce a written go/no-go against an explicit success bar.
3. **Document the live-wiring follow-up as OUT OF SCOPE** — live 15m needs HTF feature aggregation / a 15m bar feed and is a separate brief gated on this passing.

## Where (integration points — verified)
- **Cost realism (the code change):** `PipelineBacktester.__init__` / `_open_position` / `_close_position` (`src/backtest/pipeline_backtester.py:145,283,381`). `self._fee_frac` is the only cost applied; `slippage_bps` is written as a literal `0.0` at `_record_row` (line 445). Add a `slippage_bps` config knob charged symmetrically on entry+exit (as a price-fraction, same shape as `_fee_frac`), and surface it in the journal row instead of the literal 0. Keep fee + slippage as **two knobs** (they have different provenance) but let the research preset sum to ~12 bps round-trip.
- **CLI surface:** `scripts/run_backtest.py` exposes neither `taker_fee_bps` nor slippage. Add `--taker-fee-bps` and `--slippage-bps` (or a single `--round-trip-bps` that splits) so a run can be made cost-honest without editing code.
- **Preset:** `default_backtest_config()` (`pipeline_backtester.py:53`) sets `taker_fee_bps=2.5`. Do NOT change the existing default (other tests assert against it via the golden e2e); add the slippage knob with a default of `0.0` (back-compat) and set the realistic value explicitly in the validation runs / a clearly-named research preset.
- **Strategy (no change):** `hl_trend_continuation` (`src/strategy/trend.py`) gates on `l2_imbalance`; price-action mode already bypasses that via `require_microstructure_gates=False`. Backtesting at 15m already works (each 15m yahoo bar → one harness candle, so the strategy's "1m" reads ARE the 15m bar). **No strategy edit in this brief.**

## Design fork (implementer picks)
- **Slippage model:** flat `slippage_bps` per leg (simplest, defensible at this altitude) vs. a spread-proportional model. Recommend **flat per-leg**; set the validation runs so fee+slippage = ~12 bps round-trip (e.g. `taker_fee_bps=2.5`/leg + `slippage_bps=3.5`/leg → 12 bps). Do NOT build a queue/impact model — premature for OHLC research.
- **Round-trip knob shape:** two separate knobs (`taker_fee_bps`, `slippage_bps`) vs. one `--round-trip-bps`. Prefer two knobs (matches the live fee/slippage split) with the CLI summing them in the printed summary.
- **Bear-window source:** since 15m yfinance can't reach 2022, use **1h as the regime-robustness proxy** (run the 2022 bear window at 1h) AND flag Phase-2 HL-archive as the faithful 15m multi-regime source. The 15m run is in-sample-only by construction — say so in the verdict.

## Tests (TDD)
- `tests/unit/test_backtest_*` (extend, non-`test_hl_*` → run via `make test-unit`): a `slippage_bps` knob reduces net P&L by exactly `2 × slippage_frac × notional` per round trip; `slippage_bps=0.0` (default) is byte-identical to today (the existing golden e2e must still pass unchanged); the journal row carries the real `slippage_bps`, not a literal 0.
- CLI: `--taker-fee-bps` / `--slippage-bps` thread into the config and into the printed cost summary.
- Gate: `make test-unit` + `make lint`. (Backtest tests are non-`test_hl_*`; `make test-hl -k` skips them.)

## Verification (the real go/no-go — this is the point of the brief)
Re-run `scripts/run_backtest.py --strategy hl_trend_continuation` with honest cost (~12 bps round-trip):
- **15m**, BTC + ETH, the full ~60-day yfinance window. Report trades, net R, Sharpe, expectancy AFTER realistic cost.
- **1h**, BTC + ETH, across BOTH a bull window AND the **2022 bear** window (1h reaches further back than 15m). This is the regime-robustness check 15m can't provide.
- **Success bar (must clear ALL to recommend a live experiment):** net-of-12bps expectancy **positive** on 15m for both symbols AND non-negative across the 1h bear window AND Sharpe in a plausible band (< ~3, not the 5–10 flattery). If it only wins in bull windows → **prune/keep-paused**, same verdict as the 1d analysis.
Write the before/after table into the PR. Do NOT treat the 5 bps-cost numbers as a baseline.

## Caveats (state in the PR)
- 15m is in-sample-only (yfinance 60-day cap) — a clean 15m result is suggestive, not validated. Phase-2 (Track A: HL candle archive) is the faithful multi-regime 15m source; final live-capital decision waits for it.
- Slippage is a flat estimate, not measured per-symbol — deliberately conservative; revisit if/when the live re-base produces real fill data.
- Backtest journal R is GROSS-of-fee in some legacy paths — read net metrics from `reports.compute_metrics`, filter `variant` to the run's tag, never raw `realized_R` sums.

## Out of scope / don't (each a separate follow-up)
- **Do NOT wire live 15m here.** The engine runs a 1m cadence; a live 15m trend_continuation needs HTF feature aggregation or a 15m bar feed + a regime gate so it trades only confirmed trends. That is a separate brief, gated on this validation passing. (`atr_15m`/`ema*_15m` already exist in the snapshot, but the strategy reads the 1m variants — the re-base is real work, not a flag.)
- **Do NOT un-pause `hl_trend_continuation` on 1m.** No new evidence supports the 1m config; the 15m result does not transfer.
- Don't change `taker_fee_bps`'s existing default or the edge-vs-cost gate logic.
- Don't add a market-impact / queue model.

## Ops
Research-only — no live deploy, no `run_hl.py` restart. The strategy stays paused. If the go/no-go passes, the live re-base is a separate brief + deploy with its own conscious go-ahead.
