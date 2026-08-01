# Brief: hl_macd_cross — MACD signal-line crossover plugin (CONDITIONAL — must beat hl_ewmac or dies)

**Date:** 2026-07-16   **Verify:** `make test-hl` + `make lint` + `make test-unit`
**Harness:** `python scripts/run_backtest.py --strategy hl_macd_cross --source yahoo --symbols BTC-USD --start 2015-01-01 --end 2026-07-01 --interval 1d --gates-off --taker-fee-bps 4.5 --slippage-bps 3.5 --variant bt_gauntlet_macd --db data/research/gauntlet/macd.db --report`
**Track:** HL — strategy plugin. **Isolation:** branch. **Slug:** hl-gauntlet-05-macd-cross
**Decision context:** Gauntlet #5 (+50.0%, PF 1.5, **43 trades** — the busiest row on the board = the
worst fee posture: ≈7% of capital in costs at 16 bps). Priority P4 — build only when a slot is free.

## Why (one paragraph)

MACD(12/26/9) is EWMA(12)−EWMA(26) with entries on the **signal-line cross** (a 9-EWMA of the spread) —
same family as hl_ewmac but genuinely different timing (cross of the smoothed spread vs threshold on the
vol-scaled spread). That difference is the only reason this is not auto-killed as a duplicate. The bar
for existence is therefore explicit: on identical windows/costs/symbols it must beat `hl_ewmac` (64/256)
on per-trade `mean_R/std_R` AND net P&L, or show low entry-overlap complementarity — otherwise it is the
same bet with more trades and more fees, and it dies regardless of its absolute numbers. Its board PF of
1.5 sits exactly ON the promotion bar *before* honest costs — expectation is KILL; the head-to-head makes
the kill (or the surprise) clean and final.

## Acceptance criteria

1. **Plugin** `src/strategy/plugins/macd_cross.py`, `SETUP_ID = "hl_macd_cross"` — three self-contained
   `_EWMA`s off closes (12/26 on price, 9 on the spread), pre-registered parameterisation 12/26/9 only.
   LONG on MACD-line crossing above signal line, SHORT on crossing below (cross semantics, not level).
   Meta: `family="trend"`, `valid_regimes=(TRENDING,)`, `bar_interval="1d"`, `capital_pct` ≤ 0.30.
   Standard hygiene: snag-47 bucket sampling, silent warmup (≥ 26+9 bars), `seed_rolling_state`,
   volatility_lockout first, ATR stop hint, `targets=[]`.
2. **Unit tests:** MACD/signal fixture correctness, cross-not-level, warmup, both sides, seed parity.
3. **Head-to-head gate (the point of the brief):** same-window/cost/symbol table MACD vs `hl_ewmac`
   64/256 — net P&L, PF, N, mean_R/std_R, entry-date overlap %. Pre-registered kill rule: MACD must
   beat EWMAC on BOTH per-trade Sharpe and net P&L at cost B incl. bear proxy, OR show <30% entry
   overlap with PF ≥ 1.5 @ B (a genuinely different, surviving leg). Anything else → KILL, recorded in
   DOC-004 + registry with the head-to-head table as the tombstone.
4. Track hygiene per README.

## Out of scope / do not touch

- No histogram/zero-line/divergence variants — signal-line cross only (trial budget).
- No changes to hl_ewmac. No live enablement.
