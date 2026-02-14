# PolyScalper AI — Testing Strategy

**Purpose:** Define the testing approach, gate types, and phase-by-phase UAT framework for PolyScalper. Gate-specific test scenarios are built and reviewed as each phase is reached.

**Companion:** [DOC-005-Roadmap](./DOC-005-Roadmap.md) (phase order and gates); [SPEC-000](./Architecture_Specs/SPEC-000-architecture-foundation.md) (NFR-08: 100% critical paths, > 80% overall coverage).

---

## 1. Overview & Principles

### Goals

- **Safety first:** Critical paths (Data → TA → Risk → Executor) and execution safety must have 100% test coverage.
- **Gate-driven:** Each phase has a defined gate; we do not proceed until the gate passes.
- **User acceptance at gates:** When reaching a gate, we define and run UAT scenarios to confirm features perform as expected from the operator/user perspective.
- **Traceability:** Every spec acceptance criterion maps to tests; every gate maps to UAT scenarios.

### Scope

- **Unit tests:** Per-component logic; owned by implementer.
- **Integration tests:** Cross-agent flows via Redis; mock external APIs where needed.
- **E2E tests:** Full pipeline with real or testnet data; paper mode for execution path.
- **UAT:** Gate-level validation by operator/trader persona; confirms "what's in place" and "how it performs."

---

## 2. Testing Pyramid

| Layer | Proportion | Focus | Owner |
|-------|------------|-------|-------|
| **Unit** | Largest | Pure logic, config, math, rules | Implementer |
| **Integration** | Medium | Redis flows, agent contracts, mocks | Dev / QA |
| **E2E** | Small | Full pipeline, paper mode, testnet | Dev / QA |
| **UAT** | Per gate | Scenarios by persona; pass/fail checklist | Product / Trader |

**Coverage targets (SPEC-000 NFR-08):**

- Critical paths: 100%
- Overall: > 80%

---

## 3. Gate Types

| Type | Purpose | When | Pass Criteria |
|------|---------|------|---------------|
| **Technical** | All unit, integration, E2E tests for the phase pass | After implementation | Tests green; no regressions |
| **UAT** | Operator/trader validates feature behavior and outcomes | Before phase sign-off | UAT checklist all ✓ |

**Gate flow:** Technical tests pass → UAT scenarios defined (or reviewed) → UAT run → Gate pass.

When reaching a gate, we:
1. Review this strategy.
2. Build or refine gate-specific UAT scenarios (per phase template below).
3. Run UAT and record outcomes.
4. Proceed only when gate passes.

---

## 4. Phase-by-Phase Gate Framework

Each phase has a gate. The structure below defines what we build at each gate. **Gate-specific UAT scenarios are drafted when the phase is reached.**

### Phase 1 — Foundation & Data

**Gate:** Data pipeline and config available for cost model and playbook.

**Specs:** SPEC-000, SPEC-001, SPEC-007.

| Element | Content |
|---------|---------|
| **Prerequisites** | SPEC-000 config, Redis schema, failure modes; SPEC-001 data pipeline; SPEC-007 OpenRouter wrapper |
| **In place** | Config loader with canonical param names; Redis keys `market:*`, `price:*` populated; OpenRouter reachable and capped |
| **Performance bar** | Data ingestion < 50ms (async); config load < 100ms; OpenRouter fallback on timeout |
| **UAT scenarios** | *Defined when Phase 1 gate is reached* |

**UAT template (to fill at gate review):**

| # | Scenario | Expected outcome | Pass? |
|---|----------|------------------|-------|
| 1 | Load config with defaults; override one param | Canonical names used; override applied | |
| 2 | Connect Data Pipeline to Polygon RPC + WebSocket | `market:*`, `price:*` keys populated within latency budget | |
| 3 | Call OpenRouter with test prompt | Response returned; cost logged; daily cap enforced | |
| 4 | Run Data Pipeline end-to-end | All expected keys present; no crashes; heartbeat written | |

---

### Phase 2 — Strategy Foundations (no execution)

**Gate:** Cost model and liquidity checks can run per market/cycle; no orders yet.

**Specs:** STRAT-001, STRAT-003, STRAT-004.

| Element | Content |
|---------|---------|
| **Prerequisites** | Alpha hypotheses detection rules; edge model (cost, EV, break-even); liquidity rules |
| **In place** | Hypothesis evaluator outputs active/inactive; cost model computes expected_cost_bps; liquidity eligibility per market |
| **Performance bar** | Hypothesis evaluation deterministic; cost computation per STRAT-003 |
| **UAT scenarios** | *Defined when Phase 2 gate is reached* |

**UAT template (to fill at gate review):**

| # | Scenario | Expected outcome | Pass? |
|---|----------|------------------|-------|
| 1 | | | |
| 2 | | | |
| 3 | | | |

---

### Phase 3 — Agents (pre-Executor)

**Gate:** TA, Risk, Narrative produce inputs; no unified strategy signal or execution.

**Specs:** SPEC-002, SPEC-003, SPEC-005.

| Element | Content |
|---------|---------|
| **Prerequisites** | TA agent writes `signal:ta:*`; Risk writes `risk:portfolio`; Narrative writes `signal:narrative:*` |
| **In place** | TA consumes price data; Risk enforces caps and veto; Narrative runs async; no Executor yet |
| **Performance bar** | TA < 100ms; Risk < 50ms; LLM never on critical path |
| **UAT scenarios** | *Defined when Phase 3 gate is reached* |

**UAT template (to fill at gate review):**

| # | Scenario | Expected outcome | Pass? |
|---|----------|------------------|-------|
| 1 | | | |
| 2 | | | |
| 3 | | | |

---

### Phase 4 — Strategy Signal & Playbook

**Gate:** Pipeline can produce StrategySignals; Executor not yet placing orders.

**Specs:** STRAT-002.

| Element | Content |
|---------|---------|
| **Prerequisites** | Playbook (Wyckoff Spring, Upthrust, BOS+Retest); StrategySignal with all contract fields |
| **In place** | Raw data → playbook → StrategySignal; expected_cost_bps, expected_fill_prob, etc. |
| **Performance bar** | Signal emission deterministic; contract fields populated |
| **UAT scenarios** | *Defined when Phase 4 gate is reached* |

**UAT template (to fill at gate review):**

| # | Scenario | Expected outcome | Pass? |
|---|----------|------------------|-------|
| 1 | | | |
| 2 | | | |
| 3 | | | |

---

### Phase 5 — Backtester & Executor

**Gate:** End-to-end signals → orders → fills → trade log. Run backtest and paper trading to satisfy STRAT-003 go-live gate (500 trades, break-even, Monte Carlo 95th %ile).

**Specs:** SPEC-006, SPEC-004, STRAT-003, STRAT-005.

| Element | Content |
|---------|---------|
| **Prerequisites** | Meta-Learner (CLOB replay, Monte Carlo); Executor (paper + live path); trade log contract |
| **In place** | Full pipeline in paper mode; 500+ paper trades; 100-trade reliability gate (0 errors); Monte Carlo pass |
| **Performance bar** | Critical path < 500ms; Executor fusion < 100ms; paper mode logs only |
| **UAT scenarios** | *Defined when Phase 5 gate is reached* |

**UAT template (to fill at gate review):**

| # | Scenario | Expected outcome | Pass? |
|---|----------|------------------|-------|
| 1 | | | |
| 2 | | | |
| 3 | | | |
| 4 | | | |
| 5 | | | |

---

### Phase 6 — Metrics & Infrastructure

**Gate:** Metrics reportable; system deployable and monitorable.

**Specs:** STRAT-005, SPEC-008.

| Element | Content |
|---------|---------|
| **Prerequisites** | Success metrics (win rate, cost per trade, learning); dashboard; Docker; alerts |
| **In place** | Dashboard shows PnL, agent health, trade log; new dev can run full paper pipeline |
| **Performance bar** | Metrics match manual calculation for subset; onboarding docs work |
| **UAT scenarios** | *Defined when Phase 6 gate is reached* |

**UAT template (to fill at gate review):**

| # | Scenario | Expected outcome | Pass? |
|---|----------|------------------|-------|
| 1 | | | |
| 2 | | | |
| 3 | | | |

---

## 5. Go-Live Gate (Consolidated)

Before enabling live trading, all of the following must pass. This gate is the intersection of STRAT-003, STRAT-005, SPEC-000, and SPEC-004.

| Requirement | Source | Criterion |
|-------------|--------|-----------|
| 500+ simulated trades | STRAT-003, SPEC-000 NFR-09 | Backtest + paper trading |
| Win rate > break-even (53–54%) | STRAT-003 | Over ≥500 trades |
| Monte Carlo 95th %ile EV > 0 | STRAT-003 | Parameterized to deployment capital |
| 100-trade reliability | STRAT-005 FR-05 | Zero unrecoverable errors |
| CLOB/signing validated | SPEC-004 FR-10 | Testnet or mock; no submit in paper mode |
| Walk-forward + OOS backtest | STRAT-005 AC-06, AC-07 | CLOB replay or orderbook fill sim; no resolution-only |

**UAT for go-live:** Run paper mode until all criteria above are satisfied; operator signs off.

---

## 6. Traceability

### Spec AC → Test Plan → Gate UAT

| Spec | Key ACs | Test Plan Section | Gate |
|------|---------|-------------------|------|
| SPEC-000 | AC-01 to AC-05 | §8 Unit/Integration/E2E | Phase 1 |
| SPEC-001 | AC-01 to AC-05 | §8 | Phase 1 |
| SPEC-007 | AC-01 to AC-05 | §8 | Phase 1 |
| STRAT-001 | AC-01 to AC-05 | §8 | Phase 2 |
| STRAT-003 | Break-even, Monte Carlo | §8 | Phase 2, 5 (go-live) |
| STRAT-004 | AC-01 to AC-03 | §8 | Phase 2 |
| SPEC-002 | AC-01 to AC-05 | §8 | Phase 3 |
| SPEC-003 | AC-01 to AC-05 | §8 | Phase 3 |
| SPEC-005 | AC-01 to AC-04 | §8 | Phase 3 |
| STRAT-002 | AC-01 to AC-05 | §8 | Phase 4 |
| SPEC-006 | AC-01 to AC-07 | §8 | Phase 5 |
| SPEC-004 | AC-01 to AC-07 | §8 | Phase 5 |
| STRAT-005 | AC-01 to AC-07 | §8 | Phase 5, 6 |
| SPEC-008 | AC-01 to AC-05 | §8 | Phase 6 |

### Document Updates

- When a phase is reached, update the relevant phase section with concrete UAT scenarios.
- After UAT run, record pass/fail and any deviations.
- Link gate outcomes to Roadmap phase completion.

---

## 7. Gate Review Process

When reaching a phase gate:

1. **Review** this Testing Strategy and the phase's UAT template.
2. **Build** gate-specific UAT scenarios (fill the template).
3. **Run** technical tests (unit, integration, E2E).
4. **Run** UAT; record outcomes.
5. **Sign off** only if all pass; otherwise remediate and re-run.
6. **Update** this document with the finalized UAT scenarios for future reference.
