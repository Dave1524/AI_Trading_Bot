# Brief: HL timeframe-aware strategy params + ATR-fraction retest band
**Track:** Hyperliquid  **Date:** 2026-06-22  **Type:** strategy-config refactor + calibration enabler
**Origin:** Phase-1 backtest review of `hl_abrupte_ontsnapping` (2026-06-22) + NotebookLM quant cross-check. Companion to `fix-hl-interval-aware-stop-cost-floor.md` (DO THAT FIRST — verification here depends on trustworthy HTF numbers).

## Why (evidence)
Strategy entry parameters are M1 practitioner heuristics baked as `config.get(...)` defaults; they do not transfer to higher timeframes:
- **`hl_abrupte_ontsnapping` fires 0 trades at 1d.** `retest_band_bps=15.0` (0.15%) is functionally impossible on a daily bar — daily noise routinely exceeds 100 bps, so price never re-enters a 15 bps retest zone. Diagnostic: 30 high-volume daily breakouts detected, only 4 signals (87% rejected by the band).
- The "right" daily band is **not a constant.** Carver-style volatility scaling (`15 × √24 ≈ 73 bps`), CME dispersion reasoning (50–75 bps), and the backlog's own prior estimate (150 bps) disagree by ~2×. **That disagreement is the argument for a derived band, not a magic number.**
- Same shape applies to `rel_volume_min` (a 1.8× volume multiplier means different things at 1m vs 1d) and other per-strategy thresholds.

## What (the task)
1. **A timeframe-aware parameter resolution layer** (the "Timeframe Config Mapper" — ends the shared-defaults technical debt) so a strategy resolves its params from a per-bar-interval overlay rather than a single hardcoded default.
2. **Convert `hl_abrupte_ontsnapping`'s retest band to an ATR fraction** (first consumer): `retest_band = max(retest_band_bps_floor, k_retest × atr_pct)`. This auto-scales across 1m/1h/1d with no per-interval constant.
3. **Per-interval `rel_volume_min`** as the second consumer (e.g. higher conviction required for daily breakouts).

## Where (integration points — verified)
- **Strategy reads config at construction:** `AbrupteOntsnappingStrategy.__init__` (`src/strategy/plugins/abrupte_ontsnapping.py:84-93`) pulls `retest_band_bps` / `rel_volume_min` via `config.get(...)`. `atr_pct` is already in the feature snapshot (the stop engine reads it; `range_pct` is computed alongside), so the ATR-fraction band needs no new feature — read it in `on_bar` where the retest distance is computed (`abrupte_ontsnapping.py:164-175`).
- **Where the interval is known:** the backtest (`PipelineBacktester` / `StrategyAdapter`, `src/backtest/`) drives the source interval and builds the strategy's config; live is 1m only. Resolve the overlay at strategy construction so `on_bar` stays hot-path clean. Mirror the interval-threading decision made in `fix-hl-interval-aware-stop-cost-floor.md` — use the SAME interval key, don't invent a second one.
- **Shared helper, not per-strategy copy/paste:** put the overlay resolution in a small pure helper (e.g. alongside `src/strategy/base.py` or a new `src/strategy/timeframe_params.py`) so the three calibration candidates can adopt it without duplication. One concept per file (coding-standards).
- **Config in BOTH dicts** where it touches risk-side defaults; strategy-plugin defaults live with the plugin's `config.get` fallbacks. Keep live 1m defaults exactly as today (byte-identical live path).

## Design fork (implementer picks)
- **Overlay shape:** `timeframe_params: {"1d": {"hl_abrupte_ontsnapping": {...}}, ...}` (nested by interval then setup) vs. a per-strategy `params_by_interval` block. Prefer whichever keeps the live 1m path a pure no-op fallback.
- **ATR-fraction band:** recommend `k_retest ≈ 0.25 × ATR` with `retest_band_bps_floor=15.0` retained as the lower bound (so 1m is unchanged when ATR is small). Verify the floor doesn't dominate at 1h.
- **`rel_volume_min` per interval:** a reasonable prior is 1.8 (1m/1h) / ~2.2–2.5 (1d) — tune against the re-run, don't ship as gospel.

## Tests (TDD)
- `tests/unit/test_timeframe_params.py` — pure resolver: 1m → live defaults (no override); 1d override applies; missing interval → fallback; missing strategy entry → fallback. Fail-open.
- `tests/unit/test_abrupte_ontsnapping.py` (extend): with ATR-fraction band, a daily-scale `atr_pct` widens the retest zone so a realistic daily retest now passes; a 1m-scale snapshot reproduces the current 15 bps behavior (regression guard).
- Gate: `make test-unit` + `make lint` (the strategy + backtest tests are non-`test_hl_*`, so `make test-hl -k` will skip them — use `make test-unit`).

## Verification (after the stop-cost-floor brief lands)
Re-run `scripts/run_backtest.py`:
- `hl_abrupte_ontsnapping` at 1d should now FIRE (target the ~30 detected daily breakouts, not 4). Report trade count + net R.
- 1h count/quality should improve (better retest fills). Compare BTC vs ETH — if BTC is still negative *after* both the cost floor and the ATR band, mark it a **prune** candidate, not a tuning one.

## Caveats
- More daily entries with a wider band → more Type-I (false-breakout) risk; some "retests" will be the start of a V-reversal rather than continuation. Mitigation already exists structurally: the regime gate (`valid_regimes`) + the `apa` family heat cap shared with `hl_v_reversal` (`src/allocator/families.py`). Do NOT add a new HMM — the `RegimeClassifier` is the regime filter.
- Live `hl_abrupte_ontsnapping` only ever plays TRENDING today (VOLATILE is hard-vetoed) — its declared VOLATILE thesis is untested live. The per-setup VOLATILE exemption is a SEPARATE next-sprint brief; do not relax the global `volatile_regime_mode` here.
- 1h yfinance window ~1yr/bullish — directional only.

## Out of scope / don't
- Don't build the interval-aware STOP sizing here — that is `fix-hl-interval-aware-stop-cost-floor.md` (the dependency).
- Don't add VPIN / information-driven bars — academically sound but premature for this data/scale; relative-volume + regime classifier is the right altitude. Revisit only if `rel_volume_min` proves non-stationary in live data.
- Don't touch the per-setup VOLATILE exemption or the `hl_range_reversion` stop-hint geometry (separate briefs).

## Ops
Restart `run_hl.py` after merge. Live 1m defaults must be unchanged — verify the regression test before any VPS deploy.
