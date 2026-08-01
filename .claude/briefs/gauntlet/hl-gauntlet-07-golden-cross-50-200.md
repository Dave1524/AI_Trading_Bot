# Brief: Golden Cross (50/200) — KILL (already refuted by B1 evidence)

**Date:** 2026-07-16   **Track:** verdict record, no build. **Slug:** hl-gauntlet-07-golden-cross
**Decision context:** Gauntlet #7 (+42.0%, PF 2.9, **4 trades**, 50% win).

## Verdict: KILL — no plugin, no standalone screen

1. **We already have this result.** A 50/200 SMA cross is the ~48/192 speed class of the EWMAC family,
   and B1 tested 48/192 directly: **bear-negative net of 12 bps** on the decisive 2021-06→2023-01
   proxy. Only 64/256 survived on both symbols. Nothing about swapping SMA for EWMA or dropping the
   vol-scaling makes a crossover *more* robust — our formulation is the stronger version of the
   same idea, and it failed at this speed.
2. **N = 4.** Two winning trades in a bull window is not evidence; it is the definition of the mirage
   the A2 bear-proxy protocol exists for. Golden crosses fire ~once per cycle on BTC — a strategy
   that can never accumulate a sample can never clear a gate.

## Residual action (already scheduled elsewhere)

Brief `hl-gauntlet-01-ema-cross-fast-pair-screen.md` carries a 48/192 **control cell** whose purpose is
to reproduce the B1 verdict and validate the config seam. That cell doubles as this brief's formal
tombstone — when it lands in DOC-004, record "Gauntlet #7: killed, see B1 + control cell" in the
registry with zero trials. No other spend.

## Out of scope

- Everything. Specifically: no SMA-vs-EWMA "purist" variant, no 4-trade backtest theatre.
