# Phase 0 — Risk-based sizing keystone (HL structural-R program)

## Why (context)
Live HL paper scalper bleeds because the *strategy captures less gross move than it pays in fees* — verified on VPS (284 fills): gross ~1.8-2.0 bps/trade vs 5.0 bps round-trip taker fee → net −$2.24, fee = 2.44× gross. The full root cause + the 4-school brainstorm plan + red-team are in memory `project_hl_r_structure_root_cause.md` and workflow run `wf_19e75427-b82`.

This is **Phase 0** of the agreed structural-R program (0 sizing keystone → 1 R-aware gate → 2 structural Level-2 stops → 3 reachable structural targets + range_reversion plugin → 4 maker-fee A/B). Phase 0 is the keystone: until sizing is genuinely risk-based, R-space is decoupled from dollars (so the later phases' levers are unmeasurable) and paper P&L is a rounding error.

Dave's decisions: **risk per trade = 1.0%** (DoopieCash standard); **make sizing genuinely risk-based**; pair with a **leverage cap + min-stop floor** so tight stops can't over-size.

## The precise finding (verified, do not re-derive — confirm then act)
- HL position size is computed in `src/agents/hl_risk_agent.py` `_size_signal`/`_apply_strategy_weight`/`_sizing_config` (~739-800) via `compute_size_from_stop` (`src/risk/hl_sizing.py`).
- **The binding knobs are `self.config.risk.max_position_pct` (0.003) and `self.config.risk.risk_per_trade_pct` (0.005)** — the SHARED `GlobalConfig.risk` from `config/defaults.yaml` (schema `src/config/schema.py:8,13`). `_sizing_config` (797-798) OVERWRITES the HL sizing dict with these, and `_apply_strategy_weight` (785) clamps with `self.config.risk.max_position_pct`.
- Therefore the HL risk-config dict values (`max_position_pct: 0.05`, `risk_pct: 0.01` in BOTH `src/risk/hl_default_risk_config.py` and `scripts/run_hl.py`) are **dead config** for the live (`compute_size_from_stop`) path. `risk_pct` is only read by the DEPRECATED `compute_size` warmup fallback.
- Net effect on VPS: every trade pinned at **$30 notional = 0.003 × $10k capital**, actual risk **0.0003%/trade** (verified: median notional $30.00, median risk_usd $0.03). Realized round-trip fee = exactly **5.0 bps** (taker 2.5/leg; paper models 0 slippage).
- Validator (`src/config/loader.py:123-129`) constrains GlobalConfig: `0 < max_position_pct ≤ 1` AND `≤ max_position_pct_hard_cap` (0.005); `0 < risk_per_trade_pct ≤ 0.05`. So the shared config **cannot express leverage > 1×**.

## Goal
HL sizing genuinely risk-based at **1.0% risk/trade**, with a **per-trade leverage cap of 3×** (full 1% risk binds for stops ≥ ~0.33%; tighter stops are leverage-capped → less risk, which *rewards* the structural wider stops coming in Phase 2-3) and the existing **min-stop floor** (`min_atr_pct` 10 bps in `src/exits/stop_engine.py`) kept. **HL-isolated — zero change to Polymarket sizing.**

Worked math (capital $10k, risk 1%): 40 bps stop → raw notional $25k (risk-based binds) → risk $100 = 1.0%. 12.5 bps stop → raw $80k, capped at 3× = $30k → risk $37.5 = 0.375%. So full 1% on structural stops, auto-throttled on tight ones.

## Approach (HL-isolated; do NOT touch shared `config.risk` values)
Preferred seam — use the **existing HL sizing config**: `self.config.hyperliquid.sizing_config()` (already the base of `_sizing_config`, line 796) sourced from `config/hyperliquid.yaml` via `src/venues/hyperliquid/config.py`. First read `HLConfig.sizing_config()` + `config/hyperliquid.yaml` to see the existing HL sizing fields.
1. Put HL sizing knobs in the HL sizing config (`config/hyperliquid.yaml` + `HLConfig.sizing_config()`): `risk_per_trade_pct: 0.01`, `max_leverage: 3.0` (per-trade notional cap as a MULTIPLE of capital — new semantic; document it), keep min-stop floor.
2. Stop `_sizing_config` (797-798) overwriting `risk_per_trade_pct`/`max_position_pct` with `self.config.risk.*`; have it use the HL sizing config values instead. Update `_apply_strategy_weight` (785) to clamp with the HL leverage cap, not `self.config.risk.max_position_pct`.
3. `compute_size_from_stop`'s internal cap (`cap_size = capital × max_position_pct / price`, hl_sizing.py:117) — feed it the HL leverage cap (3.0) so the internal and external clamps agree. (Its `max_position_pct` is just a notional-fraction; 3.0 = 3× leverage. The legacy 0.05/0.003 names are fraction-of-capital; reusing the field as a leverage multiple is fine — document, or add a clearer `max_leverage` field and use it in both clamps.)
4. Keep `compute_size` (deprecated warmup path) consistent enough not to mis-size on warmup.

## Re-cohere the WHOLE cap stack (critical — sizing change alone gets rejected downstream)
At 1%/3× a position is ~$25-30k notional (2.5-3× capital). Audit and raise coherently (all in HL config homes, HL-isolated):
- `max_total_exposure_pct` (HL dict 0.20 → too small; pick a multiple allowing ~2-3 concurrent leveraged positions, e.g. 6.0) — used by `HLRiskLimits.check_exposure` (hl_risk_agent.py:434).
- `HLRiskLimits.check_position_size` (hl_risk_agent.py:403) — confirm its per-trade cap admits the new notional; raise if it rejects.
- `position_size_anomaly_multiplier`/`window` (3.0/50) — bigger uniform sizes shouldn't trip it, but verify the anomaly detector doesn't fire on the step-change at cutover.
- SPEC-009 perps guards (`liq_buffer_mult` 2.5, `maintenance_margin_rate`) — confirm 3× leverage keeps the stop within the liquidation-distance guard; if not, that's a real constraint on max leverage (may cap effective leverage below 3×).
- `daily_loss_cap_pct` (0.03) + `session_drawdown_pause_pct` (0.02) are %-based so they scale — but now they BITE: at 1% risk, ~3 full-loss trades = daily halt. This is intended (the cap becomes meaningful); just expect far fewer trades/day and document it.

## Replay instrumentation (the measurement instrument for all later phases)
Extend `scripts/replay_edge_gate.py` (already loads VPS `hl_fills`, has `rr_ratio`/`passes_gate`/`Scenario`):
- Add `stop_bps(row)`, `fee_R(row, round_trip_bps)`, `net_R(row, round_trip_bps)`; `Scenario.min_net_r` + `round_trip_bps`.
- Print kept-set **n / net$ / net_R / fee_R side-by-side** per scenario (the red-team's core gap: replay grades $, the gate optimizes R — show both). Scenarios: `net_R≥0.5 @5bps (realized)`, `@12bps (gate)`, `@15bps (live-stress)`.
- By-`rr_ratio`-bucket print (re-confirm gross +<1.25R, −≥1.5R signature) + a synthetic stop-widening what-if (`stop_bps=max(actual,30)`).
- Header caveat: proves fee_R/RR arithmetic + gate selectivity on realized fills; does NOT prove the win-rate of never-taken structural entries (Phase 3 paper-soak only).
- Run against the **VPS** DB (authoritative; local `data/hl_trading.db` is stale/2026-06-12). Reproduce baseline (net −$2.24, fees $3.79, gross ~0) before trusting the harness.

## TDD test cases (co-located per HL convention in tests/unit/)
- Risk-based sizing: 1% risk on a 40 bps stop → notional ≈ risk%·capital/stop_frac, risk_usd ≈ 1% capital. 12.5 bps stop → leverage-capped at 3× (risk < 1%). Warmup (no StopPlan) → safe fallback, no crash.
- Leverage cap: notional never exceeds 3× capital.
- **Polymarket-sizing-unchanged regression** (the track-boundary guard): Polymarket / shared `RiskConfig` sizing identical before/after (changes are HL-isolated).
- Cap stack: a 1%/3× position passes `check_position_size` + `check_exposure` at the new limits; exceeding total-exposure still rejects.
- Replay: net_R/fee_R columns correct on a fixture; net$ unchanged from baseline.
- Run `make test-hl` + `make test-unit` (expect ~1828/3109 green) + `make lint`.

## Safety & deploy
- **Behavior change is large and intended:** positions jump from $30 to up to ~$25-30k notional → paper P&L becomes meaningful and swingy; daily-loss cap will halt after ~3 full losses. This is the point (the sim was a rounding error). It is PAPER — no real funds.
- Deploy: VPS `root@138.201.88.30`, `/root/AI_Trading_Bot`, `venv/`. Engine = systemd host service `hl-trading-bot` (NO docker rebuild for the engine). `git pull` + `systemctl restart hl-trading-bot` (rides the ~30s lock-TTL backoff). Dashboard is separate (`hl-dashboard-api`); only rebuild/restart it if the replay/API surface changed. Verify post-restart: a fresh fill shows notional scaling with stop and risk ≈ 1% on structural stops.
- Do NOT change shared `config/defaults.yaml` `risk.*` (Polymarket impact + validator caps leverage at 1×).

## Exit criteria
- All sizing/cap changes HL-isolated; Polymarket tests unchanged. `make test-hl`/`test-unit`/`lint` green.
- Replay reports net$ AND net_R AND fee_R on VPS data and reproduces the −$2.24 baseline.
- Post-deploy paper soak: risk/trade ≈ 1% on ≥33 bps stops, notional scales with stop width, per-trade leverage ≤ 3×, exposure/position gates admit the new sizes, daily-loss cap intact.
- Then proceed to Phase 1 (R-aware net_R edge gate) — separate brief.

## References
- Root cause + program: memory `project_hl_r_structure_root_cause.md`; workflow `wf_19e75427-b82` (full 4-school plan + red-team).
- Key files: `src/agents/hl_risk_agent.py` (739-800, 403, 434), `src/risk/hl_sizing.py`, `src/risk/hl_limits.py`, `src/risk/hl_default_risk_config.py`, `scripts/run_hl.py`, `src/venues/hyperliquid/config.py`, `config/hyperliquid.yaml`, `config/defaults.yaml` (READ-ONLY — shared), `scripts/replay_edge_gate.py`.
