# Brief: EMA Cross 9/21 — EWMAC fast-pair screen cells (NO new plugin)

**Date:** 2026-07-16   **Verify:** `make test-hl` + `make lint` (runner/config seam only, no engine change)
**Track:** HL — research read via existing harness. **Isolation:** inline or branch. **Slug:** hl-gauntlet-01-ema-pair-screen
**Decision context:** Gauntlet #1 (+168.2%, PF 3.3, 23 trades, 34.8% win). This brief also carries the
formal verdict for Gauntlet #7 (Golden Cross 50/200 — see `hl-gauntlet-07-golden-cross-50-200.md`).

## Why (one paragraph)

The board's winner is not a new strategy — it is a speed pair of the ALREADY-LIVE `hl_ewmac` (a 9/21
EMA cross is EWMAC with fast/slow spans 9/21 and threshold ~0; vol-scaling and the forecast threshold
make ours the strictly more robust formulation). B1 already tested this speed class and killed it:
16/64 and 48/192 were **bear-negative net of 12 bps**; 64/256 was the only survivor on both symbols.
So the null hypothesis is that 9/21's crown is a bull-window artifact. The correct spend is three
pre-declared screen cells through the existing harness — zero new strategy code — and the B1 verdict
either stands extended or we get a loud, cheap surprise.

## Acceptance criteria

1. **Config seam (small, bt-only):** a way to run `hl_ewmac` with an overridden
   `ewmac_fast_span`/`ewmac_slow_span` per harness run — either a `--config-json`-style override on
   `run_backtest.py` or a pair matrix in a Tier-0-style runner (reuse `scripts/run_tier0_screen.py`
   structure; do NOT re-implement the backtester). Live defaults (64/256) untouched.
2. **Exactly three pre-declared pairs, screen-weight only:** 9/21 (the board's claim), 16/64 (B1 replay
   control — must reproduce the known bear-negative verdict, which validates the seam), 48/192
   (≈ Golden Cross 50/200; its cell IS brief 07's verdict). Threshold stays the default 0.50 — a
   separate threshold=0 cell for 9/21 MAY be added as the literal-crossover reading, flagged as the
   4th and final cell. NO other pairs, NO threshold grid.
3. **Windows/costs per README:** BTC-USD + ETH-USD, full yahoo reach AND the B1 bear-proxy window,
   cost A + B; `--variant bt_gauntlet_ema_<pair>`.
4. **Verdict table → DOC-004:** per cell net P&L, PF, N, mean_R/std_R, with the pre-registered
   expectation stated up front (fast pairs bear-negative). A pair only escapes KILL if it clears
   PF ≥ 1.5 at cost B *including the bear proxy on both symbols* — then it goes to K pre-registration,
   never straight to a meta change.
5. No live config, allocator, or `strategies_enabled` change regardless of outcome.

## Out of scope / do not touch

- No new plugin, no changes to `hl_ewmac` logic or its live 64/256 config.
- No MACD here (different trigger mechanics — see brief 05).
