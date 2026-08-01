# Phase 3 (roadmap) — R-aware net_R edge gate + heat R-coherence

> Half-page roadmap. Promote to a full brief **after Phases 1–2 land**, because a net_R gate is only
> meaningful once R is structural — bolted onto the arithmetic engine it just halts trading
> (memory's "calibration verdict"). The threshold depends on Phase-1/2 soak data. Canonical:
> original P1, re-sequenced to **follow** structure.

## Why / dependency
The edge-vs-cost gate is **already shipped and live** (`src/risk/hl_edge_vs_cost.py`,
`edge_vs_cost_reason`), enabled with `edge_vs_cost_round_trip_bps: 12.0` × `min_ratio: 2.0` → a
**24 bps floor on TP1**, called at `hl_risk_agent.py:328` after stop/target plans, before sizing. But
it is expressed in **bps to TP1 only** — no R, no fees-vs-stop-width, no full-ladder expectancy. Once
Phase 1 makes targets structural, the gate should grade the **net_R after costs** of the *whole*
plan, not a fixed bps distance. **Extend the existing gate — do not duplicate it.**

## Goal
1. Make the gate R-aware: reject when `net_R = (expected_move − round_trip_cost) / stop_distance` (in
   R) falls below a floor (~`min_net_r`/≥1:2 territory), reusing the planner's cost model so the gate
   and `target_planner._cost_r` agree.
2. Decide and (likely) fix **heat R-coherence**.

## Sketch (seams only)
- `edge_vs_cost_reason(target_plan, entry_px, config)` already has the target plan + entry; add an R
  path that divides expected move by `stop_plan.stop_distance` (pass the stop plan through). Keep the
  bps path as a fallback/cross-check. Knobs stay in **both** HL risk dict homes
  (`hl_default_risk_config.py` + `run_hl.py`) — `edge_vs_cost_*`.
- Reconcile the stale function-default `round_trip_bps=5.0` vs deployed `12.0`, and the realized
  5.0 bps (taker, 0 slippage) vs the gate's conservative assumption — document which the R gate uses.

## The heat R-coherence decision (Phase-0 gotcha — this brief owns it)
**Confirmed bug:** `portfolio_heat._position_r` (`src/risk/portfolio_heat.py:84-94`) divides risk by
`r_dollar_value = risk_per_trade_pct × capital`, and `hl_risk_agent.py:590` passes
`self.config.risk.risk_per_trade_pct` — the **shared 0.5%**, not the HL `1.0%`
(`hyperliquid.exits.sizing`). So a 1%-risk HL trade reads **~2R**, and the 2.0R sector/family caps sit
at ceiling with **one** open position (blocks the second momentum trade the cap was meant to allow).
- **Decision:** pass the HL sizing `risk_per_trade_pct` (1.0%) as the heat R-unit so R-read = R-real,
  then re-evaluate caps (at a true 1% unit, `max_portfolio_heat_R: 4.0` = 4% open risk vs the 3%
  daily cap — may need to drop to ~3.0R, or keep 4.0 and accept the daily cap binds first). State the
  chosen numbers and why.
- Caps live in shared `risk:` yaml + `portfolio_heat.py` defaults + `allocator_max_family_heat_R`
  (`hl_risk_agent.py:615`) — keep HL-isolated where possible; if the R-unit fix must touch a shared
  read, scope it to the HL call site only.

## Key risks / open decisions
- Gate threshold is data-dependent — tune on the Phase-1/2 soak, not a priori (the gate must not just
  halt trading, the failure mode the memory warns about).
- `make test` (full) mandatory — the gate sits on the e2e approval path; heat changes ripple into
  `_risk_config` fixtures across files (Phase-0 lesson).

## Promote-to-brief trigger
Phases 1–2 merged + a paper soak with enough structural fills to set the net_R floor empirically.
</content>
