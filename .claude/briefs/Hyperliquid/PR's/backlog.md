# Hyperliquid MVP Sprint — PR Backlog

**Sprint:** 2-week MVP (BTC/ETH perp intraday/scalp)
**Source:** `Docs/Hyperliquid/PLAN-hyperliquid-system.md`
**Updated:** 2026-03-10

---

## Sprint PRs (Phases 1–3) — All Completed

| # | PR File | PR Title | Priority | Effort | Depends On | Status |
|---|---------|----------|----------|--------|------------|--------|
| 1 | `HL-PR-01-canonical-event-schemas.md` | Canonical Event Schemas + Time Semantics + Config | **P0** | Low | — | ✅ Done 2026-03-04 |
| 2 | `HL-PR-11-timestamps-clock.md` | Timestamps + Clock Module | **P0** | Low | HL-PR-01 | ✅ Done 2026-03-04 |
| 3 | `HL-PR-02-meta-bootstrap.md` | Hyperliquid Meta Bootstrap | **P0** | Low | HL-PR-01 | ✅ Done 2026-03-04 |
| 4 | `HL-PR-03-ws-multiplexer.md` | WS Multiplexer (Subs + Ping + Reconnect) | **P0** | Medium | HL-PR-02 | ✅ Done 2026-03-04 |
| 5 | `HL-PR-04-raw-writer-manifest.md` | Raw Writer + Manifest + Dedupe | **P0** | Medium | HL-PR-03 | ✅ Done 2026-03-05 |
| 6 | `HL-PR-05-replay-runner.md` | Replay Runner (Virtual Clock) | **P0** | Medium | HL-PR-04 | ✅ Done 2026-03-05 |
| 7 | `HL-PR-13-paper-sim.md` | Paper Sim (Enhanced Execution Simulator) | **P0** | Medium | HL-PR-02 | ✅ Done 2026-03-05 |
| 8 | `HL-PR-14-latency-metric.md` | Latency Metric Module | **P1** | Low | HL-PR-04 | ✅ Done 2026-03-05 |
| 9 | `HL-PR-06-online-feature-engine.md` | Online Feature Engine | **P1** | High | HL-PR-05 | ✅ Done 2026-03-09 |
| 10 | `HL-PR-09-risk-engine.md` | Risk Engine Hard Gates + Kill Switch | **P0** | Medium | HL-PR-06, HL-PR-13 | ✅ Done 2026-03-10 (wip commit) |
| 11 | `HL-PR-07-backtest-simulator.md` | Backtest Simulator (IOC Taker Model) | **P1** | High | HL-PR-06 | ✅ Done 2026-03-09 |
| 12 | `HL-PR-12-decision-ledger.md` | Decision Ledger (Run Storage) | **P1** | Low | HL-PR-07 | ✅ Done 2026-03-09 |
| 13 | `HL-PR-08-baseline-strategies.md` | 3 Baseline Strategies + Regime Filters | **P1** | High | HL-PR-06, HL-PR-09 | ✅ Done 2026-03-09 |
| 14 | `HL-PR-10-paper-trading-runner.md` | Paper Trading Runner + Monitoring + Reports | **P1** | High | HL-PR-08, HL-PR-09, HL-PR-13, HL-PR-14 | ✅ Done 2026-03-09 |

---

## Post-Sprint PRs — Outstanding

These are the remaining items required to close the gap vs the original PLAN document.

| # | PR File | PR Title | Priority | Effort | Depends On | Status |
|---|---------|----------|----------|--------|------------|--------|
| 15 | `HL-PR-15-doc-cleanup.md` | Doc Cleanup: HL-PR-09 log entry, Snag #23/#35 resolution, backlog status, interfaces.md update | **P0** | Low | — | ✅ Done 2026-03-10 |
| 16 | `HL-PR-16-hl-trading-agent.md` | HL Trading Agent — Async Live Loop (WS → features → strategies → OMS) | **P0** | Medium | HL-PR-09, HL-PR-10 | 🔲 TODO |
| 17 | `HL-PR-17-exchange-client-nonce.md` | Exchange Client + Nonce Allocator + Retry (Phase 4) | **P1** | High | HL-PR-16 | 🔲 TODO |
| 18 | `HL-PR-18-monitoring-alerts.md` | Monitoring Alerts (AlertManager + webhook + OMS wiring) | **P1** | Low | HL-PR-16 | 🔲 TODO |
| 19 | `HL-PR-19-phase-gates-uat.md` | HL Phase Gates (DOC-004) + UAT Runbook | **P1** | Low | HL-PR-16 | 🔲 TODO |

---

## Effort Legend

| Level | Meaning |
|-------|---------|
| **Low** | ≤ 1 day; straightforward implementation; few files |
| **Medium** | 1–2 days; moderate complexity; some integration testing needed |
| **High** | 2–3 days; complex logic; multiple files; integration tests |

---

## Recommended Execution Order

```
HL-PR-15  (housekeeping — do first, any session)
  ↓
HL-PR-16  (trading agent — main missing feature)
  ↓
HL-PR-18  (alerts — can be done alongside PR-16 or after)
  ↓
HL-PR-19  (phase gates + UAT — docs; do after PR-16 so gate tests can be run)
  ↓
HL-PR-17  (exchange client — Phase 4; last, after paper loop validated)
```

---

## Deferred / Out of Scope

| Item | Reason |
|------|--------|
| `parquet_writer.py` (clean normalized datasets) | Explicitly post-MVP per PLAN §9; add to DOC-010 when ready |
| `features/batch.py` (offline backfill) | Post-MVP; no live data captured yet |
| Altcoins, options, spot | Out of scope per PLAN §0 Non-Goals |
| Sub-second HFT / queue-position | Out of scope |
| HyperEVM builder tools | Out of scope unless needed for telemetry |

---

## Notes

- All `hl_*` prefixed risk files (`hl_limits.py`, `hl_kill_switch.py`, etc.) avoid collision with existing Polymarket `src/risk/` files.
- `hl:trade_log:{trade_id}` Redis keys avoid collision with Polymarket `trade:log:{trade_id}`.
- Each PR has a brief in `.claude/briefs/Hyperliquid/PR's/`. Run `/implement .claude/briefs/Hyperliquid/PR's/<brief>.md` to implement.
- Always `/clear` between `/plan-feature` and `/implement` sessions.
