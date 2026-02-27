# Development Plan: Phase 5 — Backtester & Executor (Overview)

**Phase:** 5  
**Specs:** SPEC-006 (Meta-Learner & Backtester), SPEC-004 (Trader/Executor)  
**Task order:** 11 → S-006, then 12 → S-004  
**Status:** Planning  
**Date:** 2026-02-16

---

## 1. One Spec Per Session

Per [spec-implementation-session](.cursor/rules/spec-implementation-session.mdc) §6: **implement one spec per session.** Do not batch S-006 and S-004.

- **Session(s) for S-006 only:** Use [DEV-PLAN-002a-SPEC-006-Meta-Learner-Backtester.md](DEV-PLAN-002a-SPEC-006-Meta-Learner-Backtester.md) and [SPEC-006](Architecture_Specs/SPEC-006-meta-learner-backtester-agent.md).
- **Session(s) for S-004 only:** Use [DEV-PLAN-002b-SPEC-004-Trader-Executor.md](DEV-PLAN-002b-SPEC-004-Trader-Executor.md) and [SPEC-004](Architecture_Specs/SPEC-004-trader-executor-agent.md).

This document is the **Phase 5 overview** (order, gate, shared risks). Spec-level scope, FR/AC mapping, files, and tests live in the two spec-specific plans above.

---

## 2. Implementation Order and Dependencies

```mermaid
flowchart LR
  subgraph phase5 [Phase 5]
    S006[S-006 Meta-Learner]
    S004[S-004 Executor]
  end
  S006 -->|reads trade log| S004
  S004 -->|writes trade log| S006
  TA[TA signal:ta] --> S004
  Risk[risk:portfolio] --> S004
  S004 -->|reads| Weights[learner:weights:current]
  S006 -->|writes| Weights
```

- **First: S-006** — Tested with fixture/mock trade logs; after Executor exists, Learner consumes real logs. Executor cold start (empty `learner:weights:current`) is in SPEC-000 §5.3.
- **Second: S-004** — Depends on Risk, TA, StrategySignal; reads `learner:weights:current` (empty at first). Writes `trade:log:{trade_id}` for Learner and Risk.

Optional: Redis event (e.g. `cycle:weights_updated`) so Executor can react to weight updates; poll-based MVP is fine.

---

## 3. Phase 5 Gate (DOC-004 §3)

| # | Check | Test / validation |
|---|--------|-------------------|
| 1 | End-to-end: signals → orders → fills → trade log | `pytest tests/e2e/test_full_pipeline.py` |
| 2 | Critical path < 500ms | `pytest tests/e2e/test_full_pipeline.py -k latency` |
| 3 | 500+ paper trades completed | `pytest tests/e2e/test_paper_trading.py -k trade_count` |
| 4 | Win rate > break-even (53–54%) over 500 trades | `pytest tests/e2e/test_paper_trading.py -k win_rate` |
| 5 | Monte Carlo 95th %ile EV > 0; 1000+ sims recommended | `pytest tests/e2e/test_monte_carlo.py` |
| 6 | 100-trade reliability: zero unrecoverable errors | `pytest tests/e2e/test_reliability.py` |
| 7 | CLOB/signing validated (testnet or mock) | `pytest tests/integration/test_clob_signing.py` |
| 8 | Executor enforces `ev_after_costs_bps > min_buffer` | `pytest tests/unit/test_executor_rules.py` |
| 9 | Agent health: Learner and Executor heartbeats; no coordination desync | UAT or E2E |

---

## 4. Session Closeout (Both Specs)

After each spec session (after tests pass):

- DOC-004 §5 — implementation log; §4 — shared infra; §3 — gate checkboxes that now pass.
- DOC-009 — lessons learned for that spec (and ML/LLM notes for S-006).
- DOC-010 — new snags.
- CLAUDE.md — new source paths.

Run `make test` (not raw pytest).

---

## 5. Phase 5 Risks (Shared)

- **Polymarket CLOB:** Client/EIP-712 open (SPEC-004 Q3). Phase 5: paper + mock; testnet separate.
- **Learner weight schema:** Defined in S-006; document in DOC-004 §1.
- **Circuit breaker:** N and thresholds open (SPEC-006 Q3); conservative defaults; DOC-010.
- **Trade log SCAN:** Snag #13 — optional index if SCAN slow; add when Executor writes logs if needed.
- **ML:** Data drift; overfitting — hold-out validation, diverse regimes; log in DOC-009.
- **Live:** Human oversight for first live runs; API key rotation / hardware wallet = ops recommendations.
