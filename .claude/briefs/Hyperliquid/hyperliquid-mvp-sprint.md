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
- **Risk file prefix:** All Hyperliquid risk files use `hl_` prefix to avoid collision with existing Polymarket `src/risk/` files
- **Redis key prefix:** All Hyperliquid keys use `hl:` prefix
- **Exception:** `system:data_stale` is shared — HL clock + collector both write it
- **IOC-only MVP:** All execution is IOC taker; maker orders deferred to Phase 4
- **No live trading in sprint:** Phase 4 only

## Do Not Touch
- Existing `src/risk/`, `src/agents/`, `src/executor/`, `src/contracts/` Polymarket files
- `trade:log:*`, `signal:ta:*`, `risk:portfolio` Redis keys
