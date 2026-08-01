# Brief: HL edge-vs-cost entry gate (risk-agent gate)
**Track:** Hyperliquid  **Date:** 2026-06-14  **Type:** interim risk gate (NOT North Star M1)
**Origin:** 5-Whys loss analysis of 218 live HL trades (`data/hl_trading.db` → `hl_trade_journal`, 2026-06-09 → 2026-06-12). Cluster 4 of 4 (the cross-cutting cost amplifier).

## Why (evidence)
The system is **net-negative because per-trade gross edge is smaller than the round-trip fee**, not because of a bad win rate:
- 218 live trades, 56.4% win rate, but **symmetric payoff**: avg win +0.152% ≈ avg loss −0.158% (0.96:1).
- Gross edge = +3.7% over 218 trades = **+1.7 bps/trade**.
- Round-trip taker cost = **~5 bps** (paper sim: `_paper_fee_usd`, 2.5 bps/leg) up to **~20 bps** (cost-model config `fee_bps_taker=10`/side). Fee is **3–12× the gross per-trade edge** → net ≈ −7% over the window (and prior dual-engine forensics already put both days net-negative).

The smoking gun is in the *planned* targets, not just outcomes — from `hl_fills` (`target_px` vs `fill_px`):
- **57 of 226 entries (25%) target a TP < 10 bps** — they cannot clear even a 5 bps round trip after costs. They are mathematically doomed at entry.
- 151 of 226 (67%) target a TP < 20 bps.
- `hl_trend_continuation` min planned TP = **3.2 bps** (avg 23.1); `hl_mean_reversion` min 9.3 (avg 17.9).

Nothing in the pipeline currently refuses a trade whose own declared target is smaller than the toll to take it. This gate adds that floor. It is damage control for Cluster 4; it does not fix entry quality (Cluster 1, North Star M1) or payoff skew (Cluster 3, scale-out/trail).

## What (the task)
Add an **edge-vs-cost gate** to `HLRiskAgent`: reject an entry when its expected favorable move (the planned target distance) does not clear the round-trip cost by a configurable factor. Sibling to the shipped no-trade-zone and volatile-regime vetoes — same shape: pure, fail-safe module + agent wiring + config knobs in both dicts.

Gate rule (in bps of entry price):
```
expected_move_bps  = size-weighted mean of TP-tranche distances   (degrades to the single net TP today)
round_trip_cost_bps = edge_vs_cost_round_trip_bps                 (one knob; ≈ executor taker fees + slippage pad)
veto if  expected_move_bps < edge_vs_cost_min_ratio × round_trip_cost_bps
```

## Where (integration points — already in place)
- **Target & stop are already computed at the insertion point.** In `hl_risk_agent._process_signal`, `stop_plan` (line ~261) and `target_plan` (line ~262, `exits.target_planner.compute_target_plan`) land *before* the pre-trade validator. Insert the gate **right after `target_plan` is computed (line ~264), before `_pre_trade_validator.validate`** — so we gate on the real planned target, after the cheap location/regime vetoes have already run.
- **`TargetPlan` shape:** read tranche target prices + size fractions from `target_plan` (see `exits/target_planner.py`). Compute each tranche distance as `abs(tp_px - entry_px) / entry_px * 10_000`, size-weight, and compare. A single-TP plan (today's legacy default) yields one distance — that is the expected move.
- **Reject pattern (match the existing gates):** `self._write_feedback(symbol, reason, float(signal.confidence))` + `self._metrics.increment("rejects_total")` + `return`. Reason string: `edge_below_cost`.
- **Template to mirror:** `src/risk/hl_no_trade_zone.py` and `src/risk/hl_volatile_gate.py` (pure, never raises, fail-open on missing data) + `TestNoTradeZoneVeto` / `TestVolatileRegimeVeto` in `tests/unit/test_hl_risk_agent.py`.
- **Config in BOTH dicts:** `src/risk/hl_default_risk_config.py` (`DEFAULT_HL_RISK_CONFIG`, line ~12) AND `scripts/run_hl.py` (`_DEFAULT_RISK_CONFIG`, line ~27). The agent reads via `self._risk_config.get(...)`.

New module: `src/risk/hl_edge_vs_cost.py` →
```python
def edge_vs_cost_reason(target_plan, entry_px: float, config: dict) -> str | None
```
Returns `"edge_below_cost"` or `None`. Fail-open → `None` when: gate disabled, `target_plan` is None / has no tranches, `entry_px <= 0`, or any field is missing/degenerate.

## Config knobs (both dicts)
- `edge_vs_cost_enabled: bool` — default **True** (ship enabled in paper; this is the whole point).
- `edge_vs_cost_min_ratio: float` — `k`, default **2.0**. The key tuning knob.
- `edge_vs_cost_round_trip_bps: float` — assumed total round-trip cost (fees + slippage pad), default **5.0** (= executor's 2.5 + 2.5 paper taker). Bump for live slippage.

Default floor = `2.0 × 5.0 = 10 bps` → vetoes the 57/226 (~25%) doomed sub-10-bps-TP entries while keeping the ~22 bps median TP.

## Design fork (the one real choice — implementer picks, recommend `weighted`)
How to collapse a multi-tranche `TargetPlan` into one `expected_move_bps`:
- **`weighted`** (recommended): size-weighted mean of tranche distances. Correct once scale-outs land (a small near TP is fine if the runner is large); degrades to the single TP today.
- **`nearest`**: gate on the closest tranche only. Simpler but over-aggressive in a scale-out world (would veto a 20%-size quick-scalp tranche even with a big runner behind it).
Keep the WHAT ("target must clear k× the round-trip cost") fixed; the collapse method is an implementation detail, not a config knob.

## Tests (TDD)
- `tests/unit/test_hl_edge_vs_cost.py` — pure module: single TP below floor → `edge_below_cost`; single TP above floor → None; weighted multi-tranche above/below floor; disabled → None; no target_plan / empty tranches / `entry_px=0` → None (fail-open); boundary at exactly `k × cost` (define: `<` vetoes, `>=` passes).
- `TestEdgeVsCostGate` in `tests/unit/test_hl_risk_agent.py` — wiring: publish a signal whose computed `target_plan` is a sub-floor TP → no `hl:risk_approved` entry, feedback reason `edge_below_cost`, `rejects_total` ≥ 1; a comfortably-above-floor TP → approved. Mirror `TestVolatileRegimeVeto`.
- Gate: `make test-hl` + `make lint`.

## Caveats (state these in the PR / don't over-fit)
- **Veto rate is entirely a function of the assumed cost.** At paper 5 bps RT, k=2 vetoes ~25%; at the cost-model 20 bps RT it would veto ~67% (most trades). Ship the paper default; revisit `edge_vs_cost_round_trip_bps` when wiring live fees.
- **Two sources of fee truth (smell, flagged not fixed):** the executor reads `taker_fee_*_bps` from its own cfg; this gate uses its own `edge_vs_cost_round_trip_bps`. Keep them numerically in sync. Consolidating onto one `cost_model` section is a separate follow-up — do not do it here.
- **Gross/target-based, not probability-weighted.** Confidence is the fixed 0.65 stub (no calibrated win-prob yet), so the gate uses target *distance* as the favorable-move proxy. Once calibration lands it should become `p_win × target − p_loss × stop ≥ k × cost`.
- Paper slippage = 0; live will be worse — that is what the slippage pad in `round_trip_bps` is for.

## Out of scope / don't
- Don't patch the legacy strategies, the target planner, or the data pipeline — risk-agent gate only.
- Don't touch the no-trade-zone or volatile-regime vetoes (shipped), the TP/stop asymmetry (North Star M0 `TPSplitPolicy` + scale-out/trail), or the cross-fire arbitration (North Star M3). Those are the other three clusters, separately scoped.

## Ops
Restart `run_hl.py` after merge for the gate to load (config is read at startup). On the VPS, rebuild/restart the `hl-trading-bot` systemd service.
