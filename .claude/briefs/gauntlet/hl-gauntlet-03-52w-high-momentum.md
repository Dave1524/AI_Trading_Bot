# Brief: 52-Week High Momentum — PARK (unvalidatable standalone; two named revive conditions)

**Date:** 2026-07-16   **Track:** verdict record, no build. **Slug:** hl-gauntlet-03-52w-high
**Decision context:** Gauntlet #3 (+83.5%, PF 6.7, −20.4% DD — on **4 trades**).

## Verdict: PARK — do not build as a standalone plugin

1. **N is structurally hopeless.** Four trades on the board's own window; a 365-bar warmup eats a year
   of every backtest span (yahoo BTC reach ~2015 → at most ~10 tradeable years → single-digit signals
   per symbol). No promotion gate can ever be cleared at that N; even Tier-0 cells would be pure noise.
   Burning a registry trial on it raises the DSR bar for every real candidate and can never pay.
2. **Long-only by construction** ("near 52-week LOW" shorting is a different, worse-documented
   strategy) — it doesn't help the book's short-leg gap.
3. The PF 6.7 / 75% win row is 3 winners and 1 loser. That is an anecdote, not a distribution.

## Revive conditions (either one reopens this, as a NEW brief)

- **(a) Cross-sectional substrate exists.** 52-week-high momentum is natural as a *relative* strategy
  across many symbols (rank HL perp universe by proximity to 52w high, long leaders — the academic
  George & Hwang formulation). That needs multi-symbol portfolio backtesting, which the harness does
  not do today (one symbol per run). If/when the substrate lands, this becomes the first candidate.
- **(b) As a meta-labeling FEATURE, not a strategy.** `distance_to_52w_high_pct` as an input feature /
  veto in the RESEARCH-001 factory costs zero registry trials and captures the same information (trades
  taken near prior ATHs behave differently). Route via the research feature library (parity contract:
  same pure fn for research and any later live use). This is the cheap, honest way to harvest the idea.

## Out of scope

- No plugin, no Tier-0 cells, no registry entry beyond recording the PARK verdict.
