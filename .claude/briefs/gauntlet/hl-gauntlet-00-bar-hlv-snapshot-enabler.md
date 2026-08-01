# Brief: Expose closed-bar high/low/volume in strategy snapshots (generic keys, live+harness parity)

**Date:** 2026-07-16   **Verify:** `make test-hl` + `make lint` (+ `make test-unit` once)
**Track:** HL — feature engine (live-track). **Isolation:** branch. **Slug:** hl-gauntlet-00-bar-hlv-enabler
**Decision context:** Gauntlet review 2026-07-16 (README this folder) · serves Lever 2
(`htf-strategy-quality-lift` AC#2b) directly.

## Why (one paragraph)

Strategies currently see only the bar CLOSE (`mark_px`) plus rolling aggregates; per-closed-bar
high/low/volume is not in the snapshot. That single gap is now blocking **four** independently-motivated
things: (1) Lever 2's rejection-wick ("afwijzing") entry filter — its brief says bar H/L is "available in
the OHLC harness bars, **not** in the live 1m snapshot today"; (2) the same documented gap in
`hl_range_reversion` and the void-retest precision gap in `abrupte_ontsnapping`; (3) Gauntlet builds that
need rolling H/L state (Stochastic %K/%D, Ichimoku spans, dual-window Donchian exit); (4) any
volume-conditioned daily logic (the HTF generic snapshot publishes `adx`/`atr`/`range_*` only — no
volume). One small, parity-tested feature addition unblocks all four; per RESEARCH-001 the live
`OnlineFeatureEngine` and the harness must expose it through the SAME path (train-serve skew is the #1
prod risk, so this must NOT be patched into the backtester only).

## Acceptance criteria

1. **Generic per-interval keys** for the just-closed bar — e.g. `bar_high`, `bar_low`, `bar_close`,
   `bar_volume` — published in the per-interval snapshot exactly where `adx`/`atr`/`range_*` are
   published today (`OnlineFeatureEngine` HTF bar-close path), and in the 1m snapshot equivalents.
   Values are the CLOSED bar's, never the forming bar's (no look-ahead).
2. **Harness parity:** the backtest snapshot (`pipeline_backtester._snapshot_for`) carries the same keys
   with the same semantics, sourced from the same engine path — covered by a parity test (same candle
   sequence → identical key values live-engine vs harness).
3. **Registry updated:** new keys added to `FEATURE_NAMES` / the per-interval registry so snapshot
   completeness validation still holds.
4. **Zero behaviour change for existing strategies:** all current plugins emit byte-identical signals on
   a fixed candle fixture before/after (regression guard test).
5. Unit tests for warmup (keys None before first closed bar), bucket dedup, and degenerate bars
   (high == low). `make test-hl` + `make lint` green.

## Files likely in play (implementer's call — indicative)

- `src/features/online.py` — bar-close paths (1m + HTF generic snapshot around the existing
  `adx`/`atr`/`range_*` publication).
- `src/features/registry.py` — key registration.
- `tests/unit/` — parity, regression-guard, warmup tests.
- `src/backtest/pipeline_backtester.py` — expected UNTOUCHED if parity comes free via the shared engine;
  touch only if the snapshot override path needs the keys mirrored.

## Out of scope / do not touch

- No strategy changes here (consumers land in their own briefs; Lever 2 consumes this for the wick).
- No L2/microstructure additions; no per-tick anything — closed bars only.
- No changes to existing key semantics (`range_*`, `atr`, EMAs stay byte-identical).
