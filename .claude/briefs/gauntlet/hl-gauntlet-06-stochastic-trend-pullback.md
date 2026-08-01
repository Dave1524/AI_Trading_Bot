# Brief: hl_stoch_pullback — Stochastic %K/%D pullback-in-trend plugin (1d, after brief 00)

**Date:** 2026-07-16   **Verify:** `make test-hl` + `make lint` + `make test-unit`
**Harness:** `python scripts/run_backtest.py --strategy hl_stoch_pullback --source yahoo --symbols BTC-USD --start 2015-01-01 --end 2026-07-01 --interval 1d --gates-off --taker-fee-bps 4.5 --slippage-bps 3.5 --variant bt_gauntlet_stoch --db data/research/gauntlet/stoch.db --report` (per symbol/window/cost per README)
**Track:** HL — strategy plugin. **Isolation:** branch. **Slug:** hl-gauntlet-06-stoch-pullback
**Decision context:** Gauntlet #6 (+47.0%, PF 4.0, 12 trades, 75% win, −18.1% DD — the best
risk-adjusted profile on the board, and also the most under-powered claim on it). **Blocked on brief 00**
(bar_high/bar_low keys). Gate: Tier-0 → K pre-reg → Tier-2.

## Why (one paragraph)

Of the twelve, this row has the shape the allocator actually wants — high PF at low DD — and the
mechanism is sound for perps: enter established trends on oversold pullbacks rather than at momentum
extremes, which structurally buys better prices than crossover entries (fee-friendlier per unit of gross
move). It is the same *bet class* as `hl_onderbreking` (pullback-continuation — declare the family
accordingly) but a different trigger: %K washout depth vs stutter-shape in closes. Stoch(14,3) needs
rolling 14-bar highs/lows, so this build waits for brief 00 and keeps its own H/L deques (self-contained
pattern). N=12 on the board means the profile is a hypothesis, nothing more — both symbols, both
windows, or it doesn't count.

## Acceptance criteria

1. **Plugin** `src/strategy/plugins/stoch_pullback.py`, `SETUP_ID = "hl_stoch_pullback"`, registered +
   discovery import. Meta: `family="pullback"` (same tag/wording used for onderbreking's family so the
   allocator sees ONE correlated bet-class — verify the existing tag string and reuse it),
   `valid_regimes=(TRENDING,)`, `bar_interval="1d"`, `capital_pct` ≤ 0.30.
2. **Entry (pre-registered):** trend gate = close > SMA(50) of closes (self-contained) AND generic
   `adx` above the existing is_trend threshold (reuse the RegimeFilter/conditions primitive — do not
   invent a new ADX bar). LONG when %K(14,3) crosses UP through 20 from below on the closed bar.
   SHORT mirror: close < SMA(50), %K crosses DOWN through 80. Rolling H/L off `bar_high`/`bar_low`
   (brief 00 keys); one sample per 1d bucket; silent warmup (≥ 50 bars); volatility_lockout FIRST.
3. **Exits v1 = native stack:** ATR stop hint beyond the pullback extreme (the lowest low of the
   washout for LONG — available from the same H/L deque), `targets=[]`, management profile keyed by
   setup. No indicator-exit in v1.
4. **Unit tests:** %K/%D fixture correctness; cross-through (not level) semantics — %K sitting below 20
   must not re-fire every bar; trend-gate veto; warmup; both sides.
5. **Tier-0 verdict table** per README (BTC+ETH × full/bear-proxy × A/B, `--source hl` confirm; legs
   reported separately). Kill/keep at PF ≥ 1.5 @ B incl. bear proxy → DOC-004; kill → registry.

## Files likely in play

- `src/strategy/plugins/stoch_pullback.py` (new), discovery import, `tests/unit/test_hl_stoch_pullback.py` (new)

## Out of scope / do not touch

- Blocked-on check: do NOT start before brief 00 is merged (no close-only stochastic approximations —
  that is a different, unvalidated indicator).
- No %D smoothing variants, no (5,3)/(21,5) sweeps — one parameterisation (14,3), trial budget.
- No live enablement / allocator changes.
