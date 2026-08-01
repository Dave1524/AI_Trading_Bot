# Brief: Bollinger Reversion (20,2) — fold into Lever 2 as ONE entry-definition A/B (no standalone plugin)

**Date:** 2026-07-16   **Verify:** inherited from `htf-strategy-quality-lift.md` (this is a sub-hypothesis of it)
**Track:** HL — amendment to the Lever-2 brief. **Isolation:** rides Lever 2's branch. **Slug:** hl-gauntlet-10-bb-entry-variant
**Decision context:** Gauntlet #10 (+23.0%, PF 1.7, 19 trades, 73.7% win, −34.6% DD).

## Verdict: no standalone build

A Bollinger band fade is the SAME bet as `hl_range_reversion` (fade an extension back to a mean/mid) with
a different extreme definition — statistical band (mean ± 2σ of closes) instead of structural range
(prior-window H/L). Two plugins for one bet is exactly what the family/correlation tag exists to prevent,
and the reversion slot currently belongs to range_reversion, the patient in Lever 2 (`htf-strategy-
quality-lift`, the BINDING lever). Its board profile adds nothing that argues otherwise (PF 1.7 at
−34.6% DD is worse than range_reversion's own gate-read PF 2.16/2.69).

## What IS executable — one pre-registered hypothesis inside Lever 2

Lever 2 AC#2b (entry selectivity) already invites named entry-filter candidates ("a tighter range_pct
band, or regime/ATR gating"). Add ONE more pre-registered candidate to that list — counted against
Lever 2's no-sweep cap, not additional to it:

- **Entry-definition A/B:** A = current structural extreme (`range_pct ≤ 0.20` / `≥ 0.80`);
  B = statistical extreme (close ≤/≥ SMA(20) ∓ 2σ of closes — self-contained rolling state, no
  feature-engine change). Identical exits, windows, costs, symbols; judged per Lever 2's own metric
  (per-trade `mean_R/std_R` lift + net-R distribution shape on the held-out span).
- Keep whichever definition tightens the distribution; record the loser in DOC-004. If B wins, that is a
  range_reversion CONFIG evolution (its own re-gate per the EWMAC precedent), never a second plugin.

## Out of scope / do not touch

- No `hl_bollinger_reversion` plugin, ever, while range_reversion holds the reversion slot.
- No bandwidth/σ variants (2.0 only), no %B indicators, no squeeze logic.
- If Lever 2's hypothesis budget is already full when this lands, this cell QUEUES behind it — it does
  not expand the budget.
