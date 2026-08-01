# Brief: hl_ichimoku_breakout — Kumo (cloud) breakout plugin (1d, after brief 00, build LAST of the builds)

**Date:** 2026-07-16   **Verify:** `make test-hl` + `make lint` + `make test-unit`
**Harness:** `python scripts/run_backtest.py --strategy hl_ichimoku_breakout --source yahoo --symbols BTC-USD --start 2015-01-01 --end 2026-07-01 --interval 1d --gates-off --taker-fee-bps 4.5 --slippage-bps 3.5 --variant bt_gauntlet_ichimoku --db data/research/gauntlet/ichimoku.db --report` (per symbol/window/cost per README)
**Track:** HL — strategy plugin. **Isolation:** branch. **Slug:** hl-gauntlet-02-ichimoku
**Decision context:** Gauntlet #2 (+101.6%, PF 2.7, 14 trades, 28.6% win, −39.1% DD). **Blocked on
brief 00.** Priority P3 — see the suspicion note below. Gate: Tier-0 → K pre-reg → Tier-2.

## Why (one paragraph)

Ichimoku's cloud breakout is a structurally different trend definition from both EWMAC (smoothed
momentum) and Donchian (rolling extremes): the Kumo is a *time-shifted band of midpoints*, so a break is
confirmed against structure projected 26 bars earlier — a natural chop filter. It is bidirectional
(Kumo break down = short leg). **Suspicion to carry honestly:** its board rank (#2) has the same shape
as EMA 9/21's — low win rate, big bull-window winners — i.e. trend beta harvested in an up-only window.
It is also the third entrant in the trend/breakout family (after hl_ewmac LIVE and Turtle P1), so it only
earns book space if Tier-0 shows it survives costs where the others struggle, or fires when they don't
(complementarity, not correlation). Hence: build last, after Turtle's verdict exists to compare against.

## Acceptance criteria

1. **Plugin** `src/strategy/plugins/ichimoku_breakout.py`, `SETUP_ID = "hl_ichimoku_breakout"`,
   registered + discovery import. Meta: `family="trend"` (honest — it correlates with hl_ewmac),
   `valid_regimes=(TRENDING,)`, `bar_interval="1d"`, `capital_pct` ≤ 0.30.
2. **Indicator state (self-contained, off brief-00 `bar_high`/`bar_low`):** Tenkan = 9-bar HL-midpoint,
   Kijun = 26-bar, Senkou B = 52-bar; Senkou A = (Tenkan+Kijun)/2. Cloud comparison uses the values
   computed 26 bars AGO (ring buffer of Senkou A/B — the standard forward displacement, implemented as
   a lag, no look-ahead). One sample per 1d bucket; silent until 52 + 26 bars; `seed_rolling_state`
   override strongly recommended (78-bar live warmup otherwise).
3. **Entry (pre-registered, exactly two conditions):** LONG when close crosses above max(SenkouA₋₂₆,
   SenkouB₋₂₆) AND Tenkan > Kijun. SHORT mirror below the cloud with Tenkan < Kijun. NO Chikou-span
   condition, NO cloud-color/thickness filters — resist the five-condition kitchen sink (each extra
   condition is a hidden trial).
4. **Exits v1 = native stack:** stop hint at the Kijun (the traditional invalidation) or 2×ATR,
   whichever is FARTHER from entry (structure may widen, never tighten — house convention);
   `targets=[]`; management profile keyed by setup.
5. **Unit tests:** midpoint/displacement fixture correctness (hand-computed 9/26/52 values), cross-not-
   level semantics, warmup silence, both sides, seed parity.
6. **Tier-0 verdict table** per README + one comparison row against `hl_turtle_breakout` and `hl_ewmac`
   on the identical window/cost: entry-date overlap % and correlation of trade P&L — the
   complementarity read that decides whether a third trend leg deserves book space at all. → DOC-004.

## Files likely in play

- `src/strategy/plugins/ichimoku_breakout.py` (new), discovery import, `tests/unit/test_hl_ichimoku_breakout.py` (new)

## Out of scope / do not touch

- Blocked on brief 00; no close-only midpoint approximation.
- No parameter variants (9/26/52 is THE parameterisation — it survived 50 years without tuning).
- No live enablement / allocator changes.
