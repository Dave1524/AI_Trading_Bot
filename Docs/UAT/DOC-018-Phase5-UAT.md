# Phase 5 UAT Runbook — Backtester & Executor

**Gate:** End-to-end signals → orders → fills → trade log. Run backtest and paper trading to satisfy STRAT-003 go-live gate (500 trades, break-even, Monte Carlo 95th %ile).

**Specs:** SPEC-006 (Meta-Learner), SPEC-004 (Trader/Executor), STRAT-003 (Monte Carlo, break-even), STRAT-005 (reliability).

**Reference:** [DOC-006-Testing_Strategy.md](../DOC-006-Testing_Strategy.md) §4 Phase 5, §5 Go-Live Gate.

---

## Prerequisites

- Redis running (or use fakeredis in automated tests).
- Environment: `PYTHONPATH=src` when running Python (handled by `make test`).
- Phase 4 gate **passed** (StrategySignals from playbook).
- Config at `config/defaults.yaml` with executor, learner, and risk sections present.
- Paper mode enabled (no live CLOB submission).

---

## UAT Scenarios

### UAT-P5-1 — End-to-end: signals → orders → fills → trade log (SPEC-004, Phase 5 gate 1)

| Element | Content |
|--------|---------|
| **Persona** | Operator / developer |
| **Traceability** | SPEC-004 AC-01, AC-05, AC-06; FR-07, FR-09; Phase 5 gate 1 |
| **Preconditions** | TA signal, Risk approved, Learner weights in Redis; Executor in paper mode. |
| **Steps** | 1. Run `python3 -m pytest tests/e2e/test_full_pipeline.py::TestFullPipelineExecutor::test_executor_writes_trade_log_paper_mode -v`. |
| **Expected outcome** | Executor runs one cycle; reads signal + risk + weights; writes `trade:log:{trade_id}` with market_id, filled=1; no CLOB submit. |
| **Pass criteria** | Test passes; at least one trade log key present with correct fields. |

---

### UAT-P5-2 — Critical path < 500ms (SPEC-004 NFR-01, Phase 5 gate 2)

| Element | Content |
|--------|---------|
| **Persona** | Operator / developer |
| **Traceability** | SPEC-004 NFR-01; Phase 5 performance bar |
| **Preconditions** | Redis pre-seeded with signal, risk, weights for one market. |
| **Steps** | 1. Run `python3 -m pytest tests/e2e/test_full_pipeline.py::TestFullPipelineExecutor::test_critical_path_latency_under_500ms -v`. |
| **Expected outcome** | Executor cycle (fusion + consumption + place + trade log) completes in under 500ms. |
| **Pass criteria** | Elapsed time < 500ms; test passes. |

---

### UAT-P5-3 — 500+ paper trades completed (STRAT-003, SPEC-000 NFR-09, Phase 5 gate 3)

| Element | Content |
|--------|---------|
| **Persona** | Operator / trader |
| **Traceability** | STRAT-003 go-live; SPEC-000 NFR-09; Phase 5 gate 3 |
| **Preconditions** | 500 market IDs configured; each market has TA signal + Risk approved + weights. |
| **Steps** | 1. Run `python3 -m pytest tests/e2e/test_paper_trading.py::TestPaperTrading::test_trade_count_500_paper_trades_completed -v`. |
| **Expected outcome** | One cycle produces ≥ 500 trade log entries; paper mode only (no live orders). |
| **Pass criteria** | len(trade:log:*) >= 500; test passes. |

---

### UAT-P5-4 — Win rate > break-even (53–54%) over 500 trades (STRAT-003, Phase 5 gate 4)

| Element | Content |
|--------|---------|
| **Persona** | Operator / trader |
| **Traceability** | STRAT-003 go-live; Phase 5 gate 4 |
| **Preconditions** | Same as P5-3; deterministic seed (42); signals at 60% probability. |
| **Steps** | 1. Run `python3 -m pytest tests/e2e/test_paper_trading.py::TestPaperTrading::test_win_rate_above_break_even_over_500_trades -v`. |
| **Expected outcome** | Win rate ≥ 53% over 500 simulated outcomes (outcome sampled by signal probability). |
| **Pass criteria** | Win rate >= 0.53; test passes. |

---

### UAT-P5-5 — Monte Carlo 95th percentile EV > 0 (STRAT-003, Phase 5 gate 5)

| Element | Content |
|--------|---------|
| **Persona** | Operator / trader |
| **Traceability** | STRAT-003 Monte Carlo gate; SPEC-006 FR-04; Phase 5 gate 5 |
| **Preconditions** | Trade logs with positive-EV profile (e.g. 58% win rate). |
| **Steps** | 1. Run `python3 -m pytest tests/e2e/test_monte_carlo.py -v`. |
| **Expected outcome** | Monte Carlo run yields 95th percentile EV > 0; gate_passed True. When win rate below break-even, gate fails. |
| **Pass criteria** | test_monte_carlo_95th_percentile_ev_positive and test_monte_carlo_gate_fails_when_ev_95_negative pass. |

---

### UAT-P5-6 — 100-trade reliability: zero unrecoverable errors (STRAT-005 FR-05, Phase 5 gate 6)

| Element | Content |
|--------|---------|
| **Persona** | Operator / developer |
| **Traceability** | STRAT-005 FR-05 (100-trade reliability gate); Phase 5 gate 6 |
| **Preconditions** | 100 markets seeded; Executor runs one full cycle. |
| **Steps** | 1. Run `python3 -m pytest tests/e2e/test_reliability.py::TestReliability::test_100_cycles_zero_unrecoverable_errors -v`. |
| **Expected outcome** | No exceptions; 100 trade logs written; no unrecoverable errors. |
| **Pass criteria** | No exceptions; len(trade:log:*) >= 100; test passes. |

---

### UAT-P5-7 — CLOB/signing validated (testnet or mock) (SPEC-004 AC-03, AC-07, FR-10, Phase 5 gate 7)

| Element | Content |
|--------|---------|
| **Persona** | Operator / developer |
| **Traceability** | SPEC-004 AC-03, AC-07, FR-10; Phase 5 gate 7 |
| **Preconditions** | Mock CLOB adapter used in tests; idempotency and slippage behavior validated. |
| **Steps** | 1. Run `python3 -m pytest tests/unit/test_clob_adapter.py -v`. |
| **Expected outcome** | Place order success/failure configurable; idempotent keys; slippage reject when > max; no live submit in paper mode. |
| **Pass criteria** | All CLOB adapter unit tests pass. |

---

### UAT-P5-8 — Executor enforces ev_after_costs_bps > min_buffer (SPEC-004 AC-01, Phase 5 gate 8)

| Element | Content |
|--------|---------|
| **Persona** | Operator / developer |
| **Traceability** | SPEC-004 AC-01, FR-02; Strategy PRD §2 consumption rule |
| **Preconditions** | Consumption rule module with configurable min buffer. |
| **Steps** | 1. Run `python3 -m pytest tests/unit/test_executor_consumption_rule.py -v`. |
| **Expected outcome** | Order approved only when ev_after_costs_bps > buffer; equal or below buffer rejects. |
| **Pass criteria** | All consumption rule tests pass. |

---

### UAT-P5-9 — Slippage > 1% reject; no trade log from that path (SPEC-004 AC-04, FR-05)

| Element | Content |
|--------|---------|
| **Persona** | Operator / developer |
| **Traceability** | SPEC-004 AC-04, FR-05 |
| **Preconditions** | Mock CLOB returns slippage > 1%; Executor checks before submit. |
| **Steps** | 1. Run `python3 -m pytest tests/e2e/test_full_pipeline.py::TestFullPipelineExecutor::test_slippage_exceeds_one_percent_reject_100_percent -v`. |
| **Expected outcome** | Executor rejects; does not submit; no trade log entry for that order. |
| **Pass criteria** | Zero trade:log:* keys after cycle; test passes. |

---

### UAT-P5-10 — Signal fusion: weighted voting and confidence threshold (SPEC-004 AC-02, FR-01)

| Element | Content |
|--------|---------|
| **Persona** | Operator / developer |
| **Traceability** | SPEC-004 AC-02, FR-01 |
| **Preconditions** | Fusion module; LearnerWeights and TA (and optional Narrative) signals. |
| **Steps** | 1. Run `python3 -m pytest tests/unit/test_executor_fusion.py -v`. |
| **Expected outcome** | Weighted voting uses learner:weights:current; abstain when confidence ≤ 0.58; one decision per market; cold start TA-only. |
| **Pass criteria** | All fusion tests pass. |

---

### UAT-P5-11 — Trade log contract for Meta-Learner (SPEC-004 AC-05, FR-07; SPEC-006 FR-09)

| Element | Content |
|--------|---------|
| **Persona** | Operator / developer |
| **Traceability** | SPEC-004 AC-05, FR-07; SPEC-006 FR-09 |
| **Preconditions** | TradeLog contract; trade log writer writes to Redis. |
| **Steps** | 1. Run `python3 -m pytest tests/unit/test_executor_trade_log_writer.py -v`. |
| **Expected outcome** | Trade log Hash has market_id, direction, size, outcome, expected_cost_bps, realized_cost_bps, order_intent, filled, timestamp fields for Learner. |
| **Pass criteria** | Build and round-trip tests pass; Redis write verified. |

---

### UAT-P5-12 — Meta-Learner reads trade log and writes weights (SPEC-006 AC-05)

| Element | Content |
|--------|---------|
| **Persona** | Operator / developer |
| **Traceability** | SPEC-006 AC-05, FR-09 |
| **Preconditions** | Learner agent; trade:log:* keys in Redis. |
| **Steps** | 1. Run `python3 -m pytest tests/integration/test_learner_agent.py -v`. |
| **Expected outcome** | Meta-Learner reads trade log; updates learner:weights:current (and related keys) without blocking Executor; heartbeat written. |
| **Pass criteria** | Learner integration tests pass. |

---

## Running full Phase 5 UAT (automated)

From project root:

```bash
make test-phase5-uat
```

Or run all Phase 5–relevant tests by category:

```bash
# E2E: full pipeline, paper trading, Monte Carlo, reliability
python3 -m pytest tests/e2e/test_full_pipeline.py tests/e2e/test_paper_trading.py tests/e2e/test_monte_carlo.py tests/e2e/test_reliability.py -v

# Unit: Executor fusion, consumption rule, slippage, trade log, CLOB
python3 -m pytest tests/unit/test_executor_fusion.py tests/unit/test_executor_consumption_rule.py tests/unit/test_executor_slippage.py tests/unit/test_executor_trade_log_writer.py tests/unit/test_clob_adapter.py -v

# Integration: Learner agent
python3 -m pytest tests/integration/test_learner_agent.py -v
```

---

## Execution checklist (record in Testing Log)

Record each run in [DOC-019-Phase5-UAT-Log.md](DOC-019-Phase5-UAT-Log.md).

| Scenario ID | Pass? | Date | Tester | Notes |
|-------------|-------|------|--------|-------|
| UAT-P5-1 | | | | |
| UAT-P5-2 | | | | |
| UAT-P5-3 | | | | |
| UAT-P5-4 | | | | |
| UAT-P5-5 | | | | |
| UAT-P5-6 | | | | |
| UAT-P5-7 | | | | |
| UAT-P5-8 | | | | |
| UAT-P5-9 | | | | |
| UAT-P5-10 | | | | |
| UAT-P5-11 | | | | |
| UAT-P5-12 | | | | |

---

## After running UAT

1. **Testing log** — Record all scenario outcomes (pass/fail, date, tester, notes) in [DOC-019-Phase5-UAT-Log.md](DOC-019-Phase5-UAT-Log.md).
2. **Snag list** — Add any failures, blockers, or deviations to [../DOC-010-Snag_List.md](../DOC-010-Snag_List.md).
3. **Lessons learned** — Add a Phase 5 UAT entry to [../DOC-009-Lessons_Learned.md](../DOC-009-Lessons_Learned.md).
4. **DOC-006 update** — Phase 5 UAT template in [../DOC-006-Testing_Strategy.md](../DOC-006-Testing_Strategy.md) is filled with these scenarios.
