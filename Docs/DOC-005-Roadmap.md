# PolyScalper AI — Development Roadmap

Concise, task-driven sequence across Architecture and Strategy specs. Strategy features are called out explicitly.

**Testing:** At each gate, review [DOC-006-Testing_Strategy.md](./DOC-006-Testing_Strategy.md), define gate-specific UAT scenarios, and run technical + UAT before sign-off.

---

## Phase 1 — Foundation & Data

| Order | Spec | Task |
|-------|------|------|
| 1 | **SPEC-000** | Implement architecture foundation: protocol, Redis schema, failure modes, config, orchestration (cycle events, heartbeat). |
| 2 | **SPEC-001** | Implement data acquisition pipeline: Polymarket odds/liquidity, WebSocket price feeds, Redis keys, market universe. |
| 3 | **SPEC-007** | Implement OpenRouter integration (for narrative/LLM). |

**Gate:** Data pipeline and config available for cost model and playbook.

---

## Phase 2 — Strategy Foundations (no execution)

| Order | Spec | Task | Status |
|-------|------|------|--------|
| 4 | **STRAT-001** | Define and implement alpha hypotheses validation (odds-lag, Wyckoff spring/upthrust, BOS+retest); detection rules + measurable features. | ✅ DONE |
| 5 | **STRAT-003** | Implement edge model: runtime cost (spread, fees, slippage, impact, gas), EV/break-even, Monte Carlo gate, LLM cost cap. | ✅ DONE |
| 6 | **STRAT-004** | Implement liquidity rules: min liquidity >$5k, 1% position cap, slippage monitoring, impact <0.5% rejection, per-market config. | ✅ DONE |

**Gate:** Cost model and liquidity checks can run per market/cycle; no orders yet.
**UAT:** [DOC-013-Phase2-UAT.md](./UAT/DOC-013-Phase2-UAT.md) — **PASSED** (2026-02-16, 64/64 tests, 0.03s)

---

## Phase 3 — Agents (pre-Executor)

| Order | Spec | Task |
|-------|------|------|
| 7 | **SPEC-002** | Implement Technical Analyst agent (TA signals; local/pandas/TA-Lib). |
| 8 | **SPEC-003** | Implement Risk Management agent: position sizing, **integrate STRAT-004 liquidity/impact checks**. |
| 9 | **SPEC-005** | Implement Narrative Detection agent (Haiku-tier, STRAT-003 LLM cost cap). |

**Gate:** TA, Risk, Narrative produce inputs; no unified strategy signal or execution.

---

## Phase 4 — Strategy Signal & Playbook

| Order | Spec | Task |
|-------|------|------|
| 10 | **STRAT-002** | Implement strategy signal contract (all fields) and PA/Wyckoff playbook: Wyckoff Spring, Upthrust, BOS+Retest. Consume STRAT-001 hypotheses, STRAT-003 cost/fill, STRAT-004 eligibility. Emit normalized `StrategySignal`. |

**Gate:** Pipeline can produce StrategySignals; Executor not yet placing orders.

---

## Phase 5 — Backtester & Executor

| Order | Spec | Task |
|-------|------|------|
| 11 | **SPEC-006** | Implement Meta-Learner and Backtester: CLOB replay, trade log contract, Monte Carlo (STRAT-003), calibration from expected vs realized cost. |
| 12 | **SPEC-004** | Implement Trader/Executor: consume StrategySignal; enforce `expected_edge_bps - expected_cost_bps` > min buffer (STRAT-002/STRAT-003); place/cancel/monitor orders; log realized cost for STRAT-003/006. |

**Gate:** End-to-end: signals → orders → fills → trade log. Run backtest and paper trading to satisfy go-live gate: 500 trades, CLOB/signing validated, Monte Carlo break-even (95th %ile) per SPEC-000 NFR-09.

---

## Phase 6 — Metrics & Infrastructure

| Order | Spec | Task |
|-------|------|------|
| 13 | **STRAT-005** | Implement success metrics: win rate vs break-even, 30-day profitability, cost per trade <$0.005, learning +2%, pre-live 100-trade reliability gate. |
| 14 | **SPEC-008** | Implement infrastructure and deployment; dashboard (expose STRAT-005 metrics where applicable). |

**Gate:** Metrics reportable; system deployable and monitorable.

---

## Summary

| Phase | Focus |
|-------|--------|
| 1 | Architecture foundation + data + OpenRouter |
| 2 | **Strategy:** hypotheses, edge model, liquidity (no execution) |
| 3 | TA, Risk (with liquidity), Narrative agents |
| 4 | **Strategy:** signal contract + playbook (signals only) |
| 5 | Backtester + Executor (live execution path) |
| 6 | **Strategy:** success metrics + infra/dashboard |

**Strategy feature order:** STRAT-001 → STRAT-003 → STRAT-004 (Phase 2) → STRAT-002 (Phase 4) → STRAT-005 (Phase 6).
