# Brief: hl_turtle_breakout — Donchian 20/10 channel breakout plugin (bidirectional, 1d)

**Date:** 2026-07-16   **Verify:** `make test-hl` + `make lint` + `make test-unit`
**Harness:** `python scripts/run_backtest.py --strategy hl_turtle_breakout --source yahoo --symbols BTC-USD --start 2015-01-01 --end 2026-07-01 --interval 1d --gates-off --taker-fee-bps 4.5 --slippage-bps 3.5 --variant bt_gauntlet_turtle --db data/research/gauntlet/turtle.db --report` (repeat per symbol/window/cost per README rules)
**Track:** HL — strategy plugin (live-track code, research-weight verdict). **Isolation:** branch. **Slug:** hl-gauntlet-04-turtle-donchian
**Decision context:** Gauntlet #4 (+81.0%, PF 2.4, 17 trades, −38.1% DD — thesis-grade only). Gate: Tier-0 → K pre-reg → Tier-2.

## Why (one paragraph)

Donchian breakout is, with EWMAC, the other canonical fee-surviving CTA trend edge (four decades of
managed-futures literature; robust across parameterisations, which matters more than any single backtest
row). It fills two real book gaps: a second trend leg with **different timing** than hl_ewmac (channel
breakout fires on structural extremes, EWMA-cross on smoothed momentum — correlated in regime but not in
entry), and a **native SHORT leg** (break of the 20-bar low), which only EWMAC supplies today. The
feature cost is near zero: `range_levels` already computes prior-window highs/lows with explicit
breakout semantics (`range_pct(close) > 1.0` ⇔ close above the prior window high) and is published as
generic `range_*` keys on HTF bar close.

## Acceptance criteria

1. **Plugin** `src/strategy/plugins/turtle_breakout.py`, `SETUP_ID = "hl_turtle_breakout"`, registered
   via `@register(StrategyMeta)` + discovery import. Meta: `family="breakout"` (declares correlation
   with `hl_abrupte_ontsnapping` for the allocator), `valid_regimes=(TRENDING,)`, `bar_interval="1d"`,
   `capital_pct` ≤ 0.30.
2. **Entry (pre-registered, the ONLY parameterisation):** LONG when the closed bar's close breaks above
   the prior 20-bar high; SHORT when below the prior 20-bar low. Channel source: either the generic
   `range_*` keys with a 20-bar window config, or self-contained H/L deques off `bar_high`/`bar_low`
   once brief 00 lands — implementer's call; zero-new-feature path preferred. One evaluation per closed
   1d bar (snag #47 bucket dedup); silent warmup until 20 bars; volatility_lockout FIRST; never raise.
3. **Exits v1 = native stack:** `stop_px` hint at the authentic Turtle distance — 2 × ATR(20) beyond
   entry (generic `atr` key, `atr_1m` fallback, EWMAC's `_stop_px` pattern); management profile keyed
   `hl_turtle_breakout`; `targets=[]` (trend legs ride the trail, no fixed TP). The classic 10-bar
   opposite-channel exit is NOT built in v1 — it is the single named follow-up hypothesis IF v1 PF lands
   materially under the literature expectation, and it needs brief 00 (second window) + an exit-engine
   seam. Record it as a documented gap in the docstring, DoopieCash-style.
4. **Unit tests:** long/short fire on synthetic channel breaks; no fire inside the channel (chop guard);
   warmup silence; stop-hint geometry both sides; regime/lockout precedence. Fixture pattern from
   `test_hl_ewmac`-class tests.
5. **Tier-0 verdict table** (the real deliverable): BTC + ETH × {full-reach 1d, B1 bear-proxy window} ×
   cost {A, B} via the harness command above (+ `--source hl` 2023→now confirm). Report net P&L, PF,
   N, win%, max DD, per-trade `mean_R/std_R`. Kill/keep at PF ≥ 1.5 @ cost B including the bear proxy;
   verdict table appended to DOC-004; survivor → K pre-registration, kill → registry with zero trials.
6. Track hygiene per README (bt_ variant, throwaway db, tests green).

## Files likely in play

- `src/strategy/plugins/turtle_breakout.py` (new) + `src/strategy/plugins/__init__.py` (discovery import)
- `tests/unit/test_hl_turtle_breakout.py` (new)
- `config/` strategy defaults if the range-window seam needs a per-interval window value

## Out of scope / do not touch

- No pyramiding / unit-adding (Turtle "units"), no 55-bar failsafe system, no position sizing beyond the
  existing risk agent — sizing is not the strategy's job here.
- No parameter sweep over window lengths (20/10 is THE pre-registered pair; trial budget).
- No live enablement, no `strategies_enabled` change, no allocator regime-rule change.
