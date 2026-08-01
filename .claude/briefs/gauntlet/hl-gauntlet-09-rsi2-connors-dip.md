# Brief: hl_rsi2_dip — Connors RSI-2 dip-buy in trend (close-only plugin, no enabler needed)

**Date:** 2026-07-16   **Verify:** `make test-hl` + `make lint` + `make test-unit`
**Harness:** `python scripts/run_backtest.py --strategy hl_rsi2_dip --source yahoo --symbols BTC-USD --start 2015-01-01 --end 2026-07-01 --interval 1d --gates-off --taker-fee-bps 4.5 --slippage-bps 3.5 --variant bt_gauntlet_rsi2 --db data/research/gauntlet/rsi2.db --report` (per symbol/window/cost per README)
**Track:** HL — strategy plugin. **Isolation:** branch. **Slug:** hl-gauntlet-09-rsi2-connors
**Decision context:** Gauntlet #9 (+35.7%, PF 2.2, 32 trades, 71.9% win — thesis-grade). Also absorbs
Gauntlet #11 (RSI-14 mean reversion) as one variant cell. Gate: Tier-0 → K pre-reg → Tier-2.

## Why (one paragraph)

Connors RSI-2 is the best-documented short-horizon dip-buy in the literature (buy sharp 2-day washouts
*conditional on the long-term trend being up*), and it is the cheapest possible Gauntlet build: Wilder
RSI and the SMA(200) trend filter are pure close-series state a plugin maintains itself (the `_EWMA`
self-contained pattern) — no feature-engine change, no brief-00 dependency. Its trigger differs from
everything in the book: it fades *short sharp washouts inside an uptrend*, vs `hl_range_reversion`
(structural range extremes), `hl_v_reversal` (V-shape snap-back), `hl_onderbreking` (stutter-resume).
Declared family "reversion" so the allocator still treats the overlap honestly. Fee posture is the main
risk: 32 board trades → ≈5% capital in costs at 16 bps; the Tier-0 read settles it.

## Acceptance criteria

1. **Plugin** `src/strategy/plugins/rsi2_dip.py`, `SETUP_ID = "hl_rsi2_dip"`, registered + discovery
   import. Meta: `family="reversion"`, `valid_regimes=(TRENDING,)` (it is a dip-buy WITHIN trend),
   `bar_interval="1d"`, `capital_pct` ≤ 0.30.
2. **Entry (pre-registered):** LONG when close > SMA(200) of closes AND Wilder RSI(2) of closes < 10.
   SHORT mirror (close < SMA(200) AND RSI(2) > 90) implemented but reported as its own Tier-0 cells —
   expectation is the short leg dies in crypto's violent downtrends; measure, don't assume. One close
   sample per 1d bucket (snag #47); silent until 200 bars (`seed_rolling_state` override so live warmup
   is instant from backfill, per the EWMAC precedent); volatility_lockout FIRST; never raise.
3. **Exits v1 = native stack:** ATR stop hint (2 × ATR via generic `atr`/`atr_1m`), `targets=[]`,
   management profile keyed by setup. Connors' "exit when RSI(2) > 70" indicator-exit is the single
   named follow-up hypothesis, not v1 (same exit-engine seam gap as Turtle's channel exit).
4. **Variant cells (pre-registered, exactly two, zero tuning):** (a) RSI(2) < 5 (Connors' aggressive
   band); (b) RSI(14) 30/70 — this cell IS the Gauntlet #11 verdict, run against the same windows/costs.
   No other thresholds, no grid.
5. **Unit tests:** Wilder smoothing correctness on a known fixture; trend-filter gating (no long below
   SMA200); warmup silence; seed_rolling_state parity with live accrual; short-mirror symmetry.
6. **Tier-0 verdict table** per README (BTC+ETH × full/bear-proxy × cost A/B, `--source hl` confirm;
   long and short legs reported separately). Kill/keep at PF ≥ 1.5 @ B incl. bear proxy → DOC-004;
   kills → registry, zero trials.

## Files likely in play

- `src/strategy/plugins/rsi2_dip.py` (new), discovery import, `tests/unit/test_hl_rsi2_dip.py` (new)

## Out of scope / do not touch

- No feature-engine changes (this brief must stay enabler-free; if it "needs" one, the design is wrong).
- No standalone RSI-14 plugin (it is cell 4b here — see `hl-gauntlet-11-rsi14-meanrev.md`).
- No live enablement / allocator changes.
