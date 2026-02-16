# PolyScalper AI — Improvement Development Plan

**Status:** Living document — updated when fix-now or post-MVP items change. **Created:** 2026-02-16

**Purpose:** Single source of truth for **Phase 5 hardening** ("fix now") and **post-MVP backlog**. Derived from Grok AI review feedback and alignment with [DOC-010](DOC-010-Snag_List.md) / [DOC-009](DOC-009-Lessons_Learned.md). Phase order and gates remain in [DOC-005](DOC-005-Roadmap.md); contracts and implementation log in [DOC-004](DOC-004-Development_Plan.md).

---

## 1. Fix Now (Phase 5 hardening)

Complete before or during Phase 5 sign-off.

| # | Item | Deliverable / acceptance | Spec / doc ref | Notes |
|---|------|---------------------------|-----------------|-------|
| 1 | **Phase 5 gate validation** | All Phase 5 gate checks in [DOC-004 §3](DOC-004-Development_Plan.md) runnable and passing (or explicitly skipped with reason). Add missing e2e tests if needed: critical path <500ms, 500+ paper trades, win rate vs break-even, Monte Carlo 95th %ile EV >0, 100-trade reliability. | DOC-004 §3 Phase 5, [DEV-PLAN-002](dev-plans/DEV-PLAN-002-Phase5-Backtester-Executor.md) §3 | Current e2e: [test_full_pipeline.py](../tests/e2e/test_full_pipeline.py), [test_heartbeat_pipeline.py](../tests/e2e/test_heartbeat_pipeline.py). Gates 2–6 reference tests that may need to be added (e.g. test_paper_trading.py, test_monte_carlo.py, test_reliability.py) per DOC-004. |
| 2 | **Paper outcome clarity** | (a) Document in DOC-004 or DOC-010 that paper PnL is simulated (outcome = random by signal probability per DOC-010 #17), not backtest-quality. (b) Optional: add a simple MC-based outcome path (e.g. draw from signal probability) and document how it affects Phase 5 metrics interpretation. | DOC-010 #17, [executor_agent](../src/agents/executor_agent.py) (paper outcome) | Prevents misinterpretation of "inflated" paper win rate; no change to risk logic. |
| 3 | **Latency and redundancy** | (a) Ensure Phase 5 gate 2 (critical path <500ms) is run (add or fix e2e test if missing). (b) Document in runbook or DOC-007: on latency overrun or data feed failure, system skips cycle / abstains (already implemented); optional redundant price source is post-MVP. | NFR-01, [DOC-004 §3](DOC-004-Development_Plan.md) Phase 5 gate 2 | Staleness and heartbeats already in place; this is test + docs. |
| 4 | **Narrative verification when weight > 0** | When Narrative weight is enabled (post cold-start), add a simple verification rule: e.g. only use Narrative in fusion when TA and Narrative agree, or cap Narrative weight until N cycles with no anomaly. Encode in [executor fusion](../src/executor/fusion.py) or consumption path; DOC-001 "do not allow LLM to bypass rule-based checks" satisfied in one place. | DOC-001, SPEC-005, [fusion](../src/executor/fusion.py) | Design only if weight stays 0 through Phase 5; implement when enabling Narrative weight. |
| 5 | **Broker reconciliation (design)** | Document in [SPEC-004](Architecture_Specs/SPEC-004-trader-executor-agent.md) or [DOC-010](DOC-010-Snag_List.md): when a real CLOB adapter is added, Executor will reconcile open orders/positions vs broker state every cycle (or every N cycles) and align Risk/Executor state to broker; paper mode unchanged. No code change in Phase 5. | SPEC-004, DOC-002 PRD 4.2a | Design-only; implementation only with live CLOB. |

---

## 2. Post-MVP backlog

After MVP / Phase 6 or post-launch.

| # | Item | Spec / snag ref | When / phase |
|---|------|-----------------|---------------|
| 1 | CLOB recording and replay backtester; walk-forward / OOS (STRAT-005 AC-07) | DOC-010 #15, STRAT-005, S-006 | When CLOB pipeline exists; post Phase 5 |
| 2 | Real slippage at order submit (order book at submit, reject if >1%) | DOC-010 #18, STRAT-004 | With live CLOB adapter |
| 3 | LLM scratchpad or structured reasoning for Narrative (optional) | SPEC-005 | Post-MVP enhancement |
| 4 | Dynamic min_liquidity / cross-market adaptive slippage thresholds | DOC-010 #11, STRAT-004 | Post-MVP |
| 5 | Cross-platform arbitrage (e.g. Polymarket vs Kalshi) | — | Post-MVP / out of scope unless product expands |
| 6 | Trade log index for `trade:log:*` if SCAN slow at scale | DOC-010 #13, SPEC-003/004 | When trade volume justifies |
| 7 | Volume in pipeline and playbook (enable low_volume_penalty) | DOC-010 #14, STRAT-002 | Post-MVP when volume feed added |
| 8 | Refine cost/break-even calibration (payoff, gas lifecycle) | DOC-010 #8, STRAT-003 | When calibrating to live data |
| 9 | Hypothesis threshold tuning on live data (odds_lag, wyckoff params) | DOC-010 #9, ST-001 | Post-MVP tuning |
| 10 | Dashboard and ST-005 metrics (Phase 6) | DOC-005 Phase 6, ST-005 | Phase 6 |

---

## 3. Session workflow

When working on a fix-now item, update DOC-004 §5 if new tests or code change; update DOC-010 if new snags; run `make test`.
