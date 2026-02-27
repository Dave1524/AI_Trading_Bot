# Development Plan: SPEC-006 — Meta-Learner and Backtester Agent

**Spec:** [SPEC-006-meta-learner-backtester-agent.md](Architecture_Specs/SPEC-006-meta-learner-backtester-agent.md)  
**Phase:** 5 — Task 11 (implement before S-004)  
**Status:** Planning  
**Date:** 2026-02-16

**Phase 5 overview:** [DEV-PLAN-002-Phase5-Backtester-Executor.md](DEV-PLAN-002-Phase5-Backtester-Executor.md)

---

## 1. Goal

Implement the Meta-Learner and Backtester agent per SPEC-006: read Executor trade log, update weights (bounded), run Monte Carlo for go-live gate, optional baseline backtester; write `learner:weights:current`, `learner:weights:history`, `learner:baseline`, `learner:health`; circuit breaker on divergence; heartbeat. **One spec per session** — this plan covers S-006 only.

---

## 2. Spec Coverage (SPEC-006)

### 2.1 Functional requirements (FR) → implementation

| FR | Requirement | In scope (MVP) | Notes |
|----|-------------|----------------|-------|
| FR-01 | CLOB orderbook recording | Stub / optional | Full 6.0 when CLOB pipeline exists |
| FR-02 | CLOB replay backtester | Stub / optional | Depends on 6.0 |
| FR-03 | Baseline backtester (synthetic BTC/ETH 1m) | Yes | Diverse regimes (bull/bear/volatile) |
| FR-04 | Monte Carlo; confidence intervals | Yes | 1000+ sims; trade skipping, slippage variation |
| FR-05 | Rolling optimization (bounded, reversible) | Yes | learning_max_weight_delta 0.05, learning_update_interval 50 |
| FR-06 | Regime change detection | Stub | Low priority |
| FR-07 | Post-trade reflection (LLM, async) | Optional | RAG-like grounding in logs/playbooks if implemented |
| FR-08 | Learning visualizations | No | SPEC-008 |
| FR-09 | Read trade log; write learner:* keys | Yes | Must |
| FR-10 | Circuit breaker on divergence | Yes | Freeze, revert; test with regime simulation |

### 2.2 Acceptance criteria (AC)

- **AC-01:** CLOB recording (if enabled) → snapshots/deltas/fills stored with timestamps. (Stub for MVP.)
- **AC-02:** Replay backtester → expected vs realized cost_bps, fill_prob by condition. (Stub for MVP.)
- **AC-03:** Baseline backtester → synthetic binary outcomes from BTC/ETH 1m, no Polymarket dumps. **In scope.**
- **AC-04:** Weight updates bounded by learning_max_weight_delta (0.05) and learning_update_interval (50). **Must.**
- **AC-05:** Learner reads `trade:log:{trade_id}` and updates `learner:weights:current` (and related) without blocking Executor. **Must.**
- **AC-06:** On learning divergence → freeze and revert weights; no update until manual or N stable trades. **Must.**
- **AC-07:** Post-trade reflection async only; never blocks critical path. **If implemented.**
- **AC-08 (ML enhancement):** Overfitting check: hold-out performance does not degrade beyond threshold before applying weight update; otherwise skip/revert.

---

## 3. Scope Summary

| Item | In scope | Defer |
|------|----------|-------|
| Trade log consumption | Yes: get_trade_logs_since / keys_scan | — |
| Weight update (bounded) | Yes | — |
| Overfitting mitigation | Yes: hold-out (e.g. 20% recent trades) | Full cross-validation later |
| Redis writes | learner:weights:current, history, baseline, health | — |
| Monte Carlo runner | Yes: 1000+ sims; trade skipping, slippage variation; 95th %ile EV | Fat-tailed extremes later |
| Circuit breaker | Yes; test win-rate drop >10% → revert | Exact N in DOC-010 |
| Baseline backtester | Yes: synthetic, diverse regimes | — |
| CLOB recording / replay | Stub | Full when CLOB exists |
| Post-trade reflection | Optional, RAG-like | — |
| Regime detection | Stub | Low priority |
| Visualizations | No | SPEC-008 |

---

## 4. Design Choices

- **Cold-start weights:** Configurable (e.g. learning.ta_default, narrative_default) so operator or MC can set e.g. TA=0.8; SPEC-000 §5.3 default when key missing.
- **Learner weight schema:** Hash fields for `learner:weights:current` (e.g. `ta`, `narrative`, `learner`); document in DOC-004 §1; optional `LearnerWeights` in contracts.
- **Monte Carlo:** Runner from TradeLog (or summary stats); 1000+ sims; parallelize where applicable; call `edge_model.monte_carlo_gate_passed(ev_95th)`; optional max drawdown / prob. of ruin.
- **Agent:** Extend BaseAgent; timer or event-driven; off critical path; heartbeat `system:health:learner`.

---

## 5. Key Files to Add/Change

- **New:** `src/agents/learner_agent.py`; `src/learner/` (or `src/meta_learner/`) with e.g. `weight_updater.py`, `monte_carlo_runner.py`, `circuit_breaker.py`, `data_generator.py` (synthetic trades/regimes for tests).
- **Config:** Learning section exists; add cold-start weight keys and any learner-specific flags (e.g. circuit breaker thresholds) if needed.
- **Contracts:** Optional LearnerWeights; document hash shape in DOC-004 §1.

### 5.1 Tests

- **Unit:** Weight update (bounded, interval, hold-out validation); Monte Carlo (deterministic seed, 1000+ sims); circuit breaker (regime simulation: win-rate drop >10% → revert).
- **Integration:** Executor writes trade log → Learner reads and updates weights (use fixtures until S-004 exists).
- **E2E:** Paper trades → trade log → Learner → Executor reads new weights (after S-004).

---

## 6. Session Workflow (S-006 Only)

1. **Context:** CLAUDE.md, DOC-004, DOC-009, DOC-010, SPEC-006, `src/contracts/__init__.py`.
2. **Build:** Against this plan and SPEC-006 AC; use contracts from `src/contracts/`; extend BaseAgent; Redis keys from `redis_layer.keys`.
3. **Test:** `make test`; add unit + integration for S-006.
4. **Closeout:** DOC-004 §5 log, §4 infra, §3 Phase 5 gates that S-006 enables; DOC-009 S-006 entry (and ML notes); DOC-010; CLAUDE.md source paths.

---

## 7. Prerequisites (Available)

| Component | Location |
|-----------|----------|
| TradeLog contract | `src/contracts/trade_log.py` |
| get_trade_logs_since | `src/risk/trade_log_reader.py` |
| Redis keys learner:* | `src/redis_layer/keys.py` |
| Learning config | `src/config/schema.py`, `config/defaults.yaml` |
| monte_carlo_gate_passed | `src/edge_model/monte_carlo_gate.py` |
| BaseAgent | `src/agents/base.py` |
