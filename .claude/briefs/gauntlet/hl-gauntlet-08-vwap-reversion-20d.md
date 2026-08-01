# Brief: VWAP Reversion (20d) — PARK (reversion slot occupied; tail-risk profile)

**Date:** 2026-07-16   **Track:** verdict record, no build. **Slug:** hl-gauntlet-08-vwap-reversion
**Decision context:** Gauntlet #8 (+37.0%, PF 1.6, 34 trades, 79.4% win, **−41.7% DD**).

## Verdict: PARK — do not build

1. **Family collision.** A fade of extension away from a 20-day volume-weighted mean is the same bet
   class as `hl_range_reversion` (and the brief-10 Bollinger variant). The reversion slot is occupied
   by a strategy that already GO'd @1d and is under active repair (Lever 2). Adding a second reversion
   leg before the first one clears the gate doubles a bet we haven't validated — the allocator's
   family tag exists to prevent exactly this.
2. **The board profile is the classic reversion left tail.** 79% win rate with PF only 1.6 and the
   worst non-Supertrend DD on the board (−41.7%) = many small wins, occasional catastrophic
   counter-trend holds. On a perps book with a 5% DD circuit breaker, that shape means frequent halts,
   not smooth carry. 34 trades also puts it in the worst fee tier (≈5.4% of capital at 16 bps).
3. **Definitional fuzz.** A rolling 20-day VWAP on perps is not the session/anchored VWAP the pattern's
   folklore comes from; `vwap_1m` exists for intraday, but a 20d rolling variant is a new indicator
   with no in-house or literature validation — a hypothesis about a hypothesis.

## Revive condition (single)

If Lever 2 ends with `hl_range_reversion` KILLED (reversion slot genuinely open), VWAP-20d may enter a
future reversion-slot bake-off as ONE Tier-0 row — vs Bollinger-B and any other candidate — sharing one
pre-registered trial budget. It needs daily `bar_volume` in snapshots (brief 00) at that point.

## Out of scope

- No plugin, no Tier-0 cells now, no brief-00 scope expansion on its behalf.
