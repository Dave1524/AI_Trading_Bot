# Brief: HL interval-aware ATR stop sizing + cost floor
**Track:** Hyperliquid  **Date:** 2026-06-22  **Type:** risk/exit-engine fix (cross-strategy; gates HTF re-basing)
**Origin:** Phase-1 backtest review of `hl_abrupte_ontsnapping` (2026-06-22) + the live loss-attribution work ([[project-hl-loss-attribution-n218]], [[project-hl-trade-analysis-20260615]]). External quant-LM cross-check converged on the same root.

## Why (evidence — one root cause, seen from two ends)
The protective stop is calibrated for **1m** and does not scale with bar interval. That single defect shows up as three symptoms the backlog listed separately:

1. **Live 1m fee-bleed.** With entry near a structural level and the `min_atr_pct` floor landing ~10 bps from entry, **1R ≈ 10 bps against a ~12 bps round-trip cost** (`edge_vs_cost_round_trip_bps=12.0`). Each trade carries >1R of fee drag before it can work. This is the structural driver of `hl_abrupte_ontsnapping` BTC 1h = **−7.96R / 25 trades** (ETH 1h, with larger realized follow-through, is +21.46R on the *same* params — so it is the cost-to-move ratio, not the pattern).
2. **HTF backtest unusable.** The same M1 `k_atr_*` / `min_atr_pct` constants, applied against 100–500 bps daily bars, produce stops a fraction of the day's move → **10–50× R multiples**, near-zero position sizes, and **Sharpe 7–12** (implausible). Numbers cannot be trusted as a ranking signal until this is fixed.
3. **Tiny-sizing Sharpe inflation** — the same as (2), viewed from the sizing end (`compute_size_from_stop` divides by a too-small `stop_distance`).

Fixing the stop scaling + adding a cost floor resolves all three.

## What (the task)
Two coupled changes to the stop engine, both fail-safe, both behind config:

- **(1) Cost floor on the stop distance.** No protective stop — ATR-derived OR strategy-hint — may be tighter than a multiple of the true round-trip cost.
- **(2) Interval-aware stop parameters.** `k_atr_*`, `min_atr_pct`, and `atr_key` resolve from a per-bar-interval override; live 1m (no override) stays byte-identical.

## Where (integration points — verified)
- **Single choke point for the cost floor:** `min_stop_distance(entry_px, config)` in `src/exits/stop_engine.py:129`. Every stop flows through `_floor_atr_distance` → `min_stop_distance` (the docstring already notes strategy *hints* are floored here too via `exits.trade_intent_hints`). Extend it to:
  `return entry_px * max(min_atr_pct, min_stop_cost_mult * round_trip_bps / 10_000)`.
  Reuse the existing cost knob `edge_vs_cost_round_trip_bps` (12.0) as `round_trip_bps` — do NOT introduce a second cost number that can drift from the edge-vs-cost gate.
- **Interval-aware resolution:** `_select_k` / `_read_atr` / `min_stop_distance` in `stop_engine.py` read `k_atr_*` / `atr_key` / `min_atr_pct` from `config`. Add a resolver that, given a bar interval, overlays an interval-specific sub-dict onto these reads before they are used. Live = 1m → no override → unchanged behavior.
- **How the interval reaches the engine:** the backtest already knows it — `PipelineBacktester` / `StrategyAdapter` (`src/backtest/`) drive the source interval, and `default_backtest_config()` is the natural place to stamp it. Live runs 1m only. Pick the threading mechanism (config key e.g. `bar_interval_sec`, or pass-through arg) — keep the WHAT fixed: *the engine sizes stops with interval-appropriate k/floor*.
- **Config in BOTH dicts:** `src/risk/hl_default_risk_config.py` (`DEFAULT_HL_RISK_CONFIG`) AND `scripts/run_hl.py` (`_DEFAULT_RISK_CONFIG`).

## Design fork (implementer picks)
- **Cost-floor multiple** `min_stop_cost_mult`: recommend **3.0** (worst-case fee drag ≤ 0.33R). The 2026-06-15 analysis used a 2.0× ratio for the edge-vs-cost *gate*; the stop floor is a different lever (it widens the stop rather than rejecting the signal) — keep them separate knobs.
- **Interval override shape:** a flat per-interval sub-dict (`stop_params_by_interval: {"1d": {...}, "1h": {...}}`) vs. an ATR-fraction that is naturally interval-invariant once `atr_key` points at the right-interval ATR. Prefer the latter where it removes a magic number; fall back to the sub-dict for genuinely interval-specific k.

## Tests (TDD)
- `tests/unit/test_hl_stop_engine.py` (extend): `min_stop_distance` returns the cost floor when `min_atr_pct` would be tighter; returns `min_atr_pct` when that is wider; `min_stop_cost_mult=0` or missing → cost floor disabled (back-compat). A live-shape config (1m, no override) yields a byte-identical `StopPlan` vs. pre-change (golden assertion).
- Interval resolution: a `1d` override widens `k_atr`/`min_atr_pct`; absent override falls back to the flat keys.
- Backtest assertion: re-running a known fixture through `PipelineBacktester` at 1d produces R multiples in a sane band (e.g. |R| ≤ ~5 on a single trade) — guards the Sharpe-inflation regression.
- Gate: `make test-hl` + `make test-unit` + `make lint`. (Note: `make test-hl -k` skips non-`test_hl_*` files — run `make test-unit` for the backtest tests.)

## Verification (the real go/no-go)
Re-run via `scripts/run_backtest.py`:
- `hl_abrupte_ontsnapping` BTC/ETH 1h — does the cost floor lift BTC off −7.96R? (More room per trade; fewer fee-dominated losers.)
- The three calibration candidates (`hl_range_reversion`, `hl_onderbreking`, `hl_v_reversal`) at 1d — Sharpe should fall to a plausible <3–4 and R multiples should be sane.
Report before/after R and Sharpe; do NOT treat the pre-fix HTF Sharpe as a baseline.

## Caveats (state in the PR)
- Backtest journal R is GROSS pre-fee in some legacy paths — filter `variant='bt_yahoo'` and read net metrics from `reports.compute_metrics`, not raw `realized_R` sums ([[project-hl-trade-analysis-20260615]]).
- 1h yfinance window is ~1yr and bullish — a lifted BTC 1h is directional, not a validated multi-year edge (Track A / Phase 2 is the faithful source).
- This widens stops → fewer, larger-R trades. Position sizing falls out automatically via `compute_size_from_stop`; confirm the daily-loss and family-heat caps still bind sensibly at the new R scale.

## Out of scope / don't
- Don't touch the `hl_range_reversion` stop-HINT geometry (wrong-side SHORT hint at daily) — that is a separate follow-up; this brief only changes the *floor* every stop passes through.
- Don't change `edge_vs_cost` gate logic or its 2.0 ratio (separate lever).
- Don't re-tune any strategy's entry params here — that is `fix-hl-timeframe-aware-strategy-params.md`.

## Ops
Restart `run_hl.py` after merge (config read at startup). Live 1m behavior must be unchanged unless `min_stop_cost_mult` is set — verify the golden `StopPlan` test before deploying to the VPS.
