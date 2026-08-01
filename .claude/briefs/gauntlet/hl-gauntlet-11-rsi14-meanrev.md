# Brief: RSI Mean Reversion (14) — KILL as standalone / MERGED into brief 09

**Date:** 2026-07-16   **Track:** verdict record, no build. **Slug:** hl-gauntlet-11-rsi14-meanrev
**Decision context:** Gauntlet #11 (+13.2%, PF 1.9, **7 trades**, 57.1% win).

## Verdict: no standalone anything

RSI(14) 30/70 is the slower, weaker parameterisation of the same indicator family as RSI-2 — on the
board's own evidence it is strictly dominated (less P&L, fewer trades, worse win rate than RSI-2 on the
identical window). Seven trades cannot clear any gate. Building it separately would be a duplicate
plugin AND a wasted registry trial.

## Where it lives instead

`hl-gauntlet-09-rsi2-connors-dip.md` AC#4 cell (b): RSI(14) 30/70 runs as ONE pre-registered variant
cell of the `hl_rsi2_dip` plugin (a config, not a plugin), against the same windows/costs. That cell's
row in the DOC-004 verdict table IS Gauntlet #11's final answer. Expected outcome: KILL confirmed with
real costs attached; registry records it with zero further trials.

## Out of scope

- No standalone plugin, no separate screen runs, no threshold variants beyond the single 30/70 cell.
