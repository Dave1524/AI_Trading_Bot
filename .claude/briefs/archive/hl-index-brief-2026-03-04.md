# Brief: Hyperliquid MVP Sprint — 14-PR Index
**Spec:** N/A  **Date:** 2026-03-04

## Overview
This is the index brief for the Hyperliquid BTC/ETH perp trading system MVP sprint.
All 14 atomic PR briefs live at: `.claude/briefs/Hyperliquid/PR's/`

To implement a specific PR, copy its brief to `current.md` and run `/implement`:
```bash
cp ".claude/briefs/Hyperliquid/PR's/HL-PR-01-canonical-event-schemas.md" .claude/briefs/current.md
# then /clear + /implement
```

## PR Map (implement in order)

| PR | File | Priority | Week |
|----|------|----------|------|
| HL-PR-01 | `HL-PR-01-canonical-event-schemas.md` | P0 | Week 1 Day 1 |
| HL-PR-11 | `HL-PR-11-timestamps-clock.md` | P0 | Week 1 Day 1 |
| HL-PR-02 | `HL-PR-02-meta-bootstrap.md` | P0 | Week 1 Day 2 |
| HL-PR-03 | `HL-PR-03-ws-multiplexer.md` | P0 | Week 1 Day 3 |
| HL-PR-04 | `HL-PR-04-raw-writer-manifest.md` | P0 | Week 1 Day 4 |
| HL-PR-05 | `HL-PR-05-replay-runner.md` | P0 | Week 1 Day 5 |
| HL-PR-13 | `HL-PR-13-paper-sim.md` | P0 | Week 2 Day 6 |
| HL-PR-14 | `HL-PR-14-latency-metric.md` | P1 | Week 2 Day 6 |
| HL-PR-06 | `HL-PR-06-online-feature-engine.md` | P1 | Week 2 Day 6–7 |
| HL-PR-07 | `HL-PR-07-backtest-simulator.md` | P1 | Week 2 Day 7 |
| HL-PR-12 | `HL-PR-12-decision-ledger.md` | P1 | Week 2 Day 7 |
| HL-PR-09 | `HL-PR-09-risk-engine.md` | P0 | Week 2 Day 8–9 |
| HL-PR-08 | `HL-PR-08-baseline-strategies.md` | P1 | Week 2 Day 8–9 |
| HL-PR-10 | `HL-PR-10-paper-trading-runner.md` | P1 | Week 2 Day 10 |

## Key Architectural Notes

- **New src directories:** `src/domain/`, `src/venues/hyperliquid/`, `src/market_data/`, `src/features/`, `src/strategy/`, `src/backtest/`, `src/monitoring/`
- **Risk file prefix:** All Hyperliquid risk files use `hl_` prefix (`hl_limits.py`, `hl_kill_switch.py`, `hl_circuit_breakers.py`, `hl_sizing.py`) to avoid collision with existing Polymarket `src/risk/` files
- **Redis key prefix:** All Hyperliquid keys use `hl:` prefix to avoid collision with existing `trade:log:*`, `system:data_stale`, etc.
- **Exception:** `system:data_stale` is a shared key — HL clock (HL-PR-11) and collector (HL-PR-04) both write to it on stale/skew conditions
- **IOC-only MVP:** All execution is IOC taker; maker orders deferred to Phase 4
- **No live trading in sprint:** Phase 4 only (live Exchange client, signing, nonces)

## Files to Modify
- `config/defaults.yaml` — add Hyperliquid defaults section (HL-PR-01)
- `config/hyperliquid.yaml` — create (HL-PR-01)

## New Interfaces (summary)
- `SystemClock.now_ms()`, `.align()`, `.skew_ok()` — HL-PR-11
- `HLMeta.get(symbol)` → `AssetConfig` — HL-PR-02
- `HLWebSocketClient.connect()`, `.subscribe()` — HL-PR-03
- `RawWriter.write()`, `.flush_manifest()` — HL-PR-04
- `ReplayRunner.replay()` — HL-PR-05
- `OnlineFeatureEngine.on_event()` — HL-PR-06
- `BacktestSimulator.run()` → `SimResult` — HL-PR-07
- `TrendContinuationStrategy/MeanReversionStrategy/BreakoutStrategy.on_bar()` → `Signal | None` — HL-PR-08
- `HLRiskLimits.check_daily_loss()`, `HLKillSwitch.activate()`, `HLCircuitBreaker.is_tripped()` — HL-PR-09
- `OrderManagementSystem.submit()` → `FillResult` — HL-PR-10
- `PaperSim.fill()` → `PaperFillResult` — HL-PR-13
- `LatencyTracker.record()`, `.get_percentiles()`, `.check_budgets()` — HL-PR-14

## Test Files (summary)
All new test files live in `tests/unit/` or `tests/integration/`:
- `test_hl_domain_events.py`, `test_hl_clock.py`, `test_hl_meta.py`, `test_hl_ws_client.py`
- `test_hl_raw_writer.py`, `test_hl_replay.py`, `test_hl_features.py`, `test_hl_simulator.py`
- `test_hl_strategies.py`, `test_hl_risk.py`, `test_hl_paper_sim.py`, `test_hl_latency.py`
- `test_hl_run_store.py`, `test_hl_paper_runner.py` (integration)

## Do Not Touch
- Existing `src/risk/` Polymarket files (evaluator, position_sizing, trade_log_reader, etc.)
- Existing `src/agents/` agents
- Existing `src/executor/` Polymarket executor
- `src/contracts/` Polymarket contracts
- `trade:log:*`, `signal:ta:*`, `risk:portfolio` Redis keys

## Pre-conditions / Notes
- PLAN source of truth: `Docs/Hyperliquid/PLAN-hyperliquid-system.md`
- Backlog with effort estimates: `.claude/briefs/Hyperliquid/PR's/backlog.md`
- GitHub PR template: `.claude/briefs/Hyperliquid/PR's/pull_request_template.md`

→ Run /clear then /implement (after copying specific PR brief to current.md)
