# Brief: Supertrend (10,3) — KILL (negative on its own fee-free bull board; source row doesn't reconcile)

**Date:** 2026-07-16   **Track:** verdict record, no build. **Slug:** hl-gauntlet-12-supertrend
**Decision context:** Gauntlet #12 (−6.8%, **PF 1.2**, 18 trades, 33.3% win, −49.2% DD).

## Verdict: KILL — zero spend

1. **It lost in the most favourable conditions it will ever see.** Negative net P&L in a window where
   buy & hold made +108.5%, before honest fees, before shorts get punished in perp funding reality.
   A trend-flipping system that bleeds in a trending bull window has no regime left to hope for —
   its −49.2% DD is worse than 10 of the 11 other rows and near B&H's own.
2. **The row is internally inconsistent.** PF 1.2 (gross wins / gross losses > 1) implies net-positive
   P&L by construction, yet the row shows −$6,838. Either the board mixes pre-cost PF with post-cost
   net, or the numbers are wrong — both readings say: do not trust this board for anything beyond a
   menu of family names (this inconsistency is logged in the README review, point 1).
3. **Mechanistically it duplicates what we already have, worse.** ATR-band flip-flopping is a noisier
   cousin of the trend family (hl_ewmac holds that slot with a validated GO) with built-in whipsaw
   churn (33% win, 18 trades) — the exact chop-bleed profile the vol-scaled forecast threshold was
   designed to avoid.

## Residual action

Record the KILL in the registry (zero trials, reason: "refuted by source's own bull-window result +
duplicate of validated trend slot"). Nothing else — no plugin, no Tier-0 cell, no control run.

## Out of scope

- Everything, including "but with different multipliers" (a sweep over a refuted mechanism is how
  trial budgets die).
