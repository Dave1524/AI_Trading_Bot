# SPEC-006: Meta-Learner and Backtester Agent

> **Status:** Draft
> **Author:** PolyScalper Team
> **Date:** 2026-02-14
> **PRD Reference:** [DOC-002 PolyScalper Architecture PRD](../DOC-002-PolyScalper_Architecture_PRD.md) §4.6 (Feature 6); [DOC-003 Strategy PRD](../DOC-003-PolyScalper_Strategy_PRD.md) §3, §5 (cost/edge, backtester metrics)

---

## 1. Context & Goal

The Meta-Learner and Backtester agent is MVP-critical for the learning loop. It provides: (1) continuous CLOB orderbook recording (per-market snapshots/deltas, trades, bot order intents/fills with timestamps); (2) CLOB replay backtester (replay orderbook/trade stream, simulate maker/taker, output expected vs realized cost_bps and fill_prob by condition); (3) baseline backtester using synthetic binary outcomes from BTC/ETH 1-min (no Polymarket historical dumps); (4) Monte Carlo (win rates, sizing, fees, drawdowns, black swan; confidence intervals per Strategy PRD §3); (5) rolling parameter optimization (bounded, reversible, tied to replay/backtest; NOT RL prompt tuning); (6) optional regime change detection; (7) post-trade reflection (LLM summaries, never on critical path); (8) learning visualizations (equity curve, win rate trend, weight drift, learning health). Circuit breakers and conservative updates are required; learning divergence triggers freeze and revert per SPEC-000.

---

## 2. Scope

### In Scope

- Continuous CLOB orderbook recording: per-market snapshots/deltas, trades, bot order intents/fills with timestamps (Spec 6.0).
- CLOB replay backtester: replay orderbook/trade stream; simulate maker/taker; output expected vs realized cost_bps, fill_prob by condition (Spec 6.1).
- Baseline backtester: synthetic binary outcomes from BTC/ETH 1-min; no Polymarket historical dumps (Spec 6.1a).
- Monte Carlo: win rates, sizing, fees, drawdowns, black swan; confidence intervals (Strategy PRD §3) (Spec 6.2).
- Rolling parameter optimization: bounded, reversible, tied to replay/backtest; NOT RL prompt tuning (Spec 6.3).
- Regime change detection (trending/ranging/volatile) (Spec 6.4; low priority).
- Post-trade reflection: LLM summaries via OpenRouter; never on critical path (Spec 6.5).
- Learning visualizations: equity curve, win rate trend, weight drift, learning health (Spec 6.6).
- Read `trade:log:{trade_id}` from Executor; write `learner:weights:current`, `learner:weights:history`, `learner:baseline`, `learner:health` (SPEC-000 schema).

### Out of Scope

- TA indicator logic (SPEC-002).
- Risk limits (SPEC-003).
- Order execution (SPEC-004); Learner only reads trade log and writes weights.
- OpenRouter API implementation (SPEC-007); Learner uses it for reflection.

---

## 3. Functional Requirements

| ID | Requirement | Priority | Notes |
|----|-------------|----------|-------|
| FR-01 | Record CLOB orderbook continuously: per-market snapshots/deltas, trades, bot order intents/fills with timestamps | Must | Spec 6.0; 1 week; depends on Feature 1, CLOB market data |
| FR-02 | CLOB replay backtester: replay orderbook/trade stream; simulate maker/taker; output expected vs realized cost_bps, fill_prob by condition | Must | Spec 6.1; 2 weeks; depends on 6.0 |
| FR-03 | Baseline backtester: synthetic binary outcomes from BTC/ETH 1-min; no dependency on Polymarket historical dumps | Should | Spec 6.1a; 2 weeks |
| FR-04 | Monte Carlo: win rates, sizing, fees, drawdowns, black swan; confidence intervals per Strategy PRD §3 | Must | Spec 6.2; 1 week |
| FR-05 | Rolling parameter optimization: bounded (learning_max_weight_delta 0.05), reversible, tied to replay/backtest; NOT RL prompt tuning | Must | Spec 6.3; 1 week; config from SPEC-000 |
| FR-06 | Regime change detection (trending/ranging/volatile) | Could | Spec 6.4; 1 week; low priority |
| FR-07 | Post-trade reflection: LLM summaries via SPEC-007; never on critical path | Should | Spec 6.5; 1 week |
| FR-08 | Learning visualizations: equity curve, win rate trend, weight drift, learning health | Should | Spec 6.6; 0.5 weeks; feeds SPEC-008 dashboard |
| FR-09 | Read Executor trade log from `trade:log:{trade_id}`; write `learner:weights:current`, `learner:weights:history`, `learner:baseline`, `learner:health` | Must | Per SPEC-000; Executor implements trade log (SPEC-004) |
| FR-10 | On learning divergence (win rate drop / weight drift): freeze learning; revert weights; circuit breakers per SPEC-000 | Must | Safe mode for learning |

---

## 4. Non-Functional Requirements

| ID | Requirement | Target | Notes |
|----|-------------|--------|-------|
| NFR-01 | Learning updates bounded | learning_max_weight_delta 0.05; learning_update_interval 50 trades | SPEC-000 config |
| NFR-02 | Post-trade reflection | Async only; never on critical path | SPEC-007 |
| NFR-03 | Backtester reproducibility | Deterministic replay given same input stream | Strategy PRD §5 |
| NFR-04 | Monte Carlo confidence intervals | Align with Strategy PRD §3 | Edge validation |

---

## 5. Data Model & Contracts

### Data Model

- **Reads:** `trade:log:{trade_id}` (Hash, schema per SPEC-000 §5.1); CLOB orderbook/trade stream (from 6.0 recording; Data Pipeline or separate recorder); price/data from Data Pipeline for synthetic backtest (6.1a). Cold start: Executor uses default weights until Learner populates (SPEC-000 §5.3).
- **Writes:** `learner:weights:current` (Hash), `learner:weights:history` (List), `learner:baseline` (Hash), `learner:health` (Hash). Per SPEC-000: read by Executor, Monitoring, Risk.
- **Heartbeat:** `system:health:learner` per SPEC-000.

### API Contracts

- No HTTP API for external callers; backtester may expose CLI or script interface for research. Weights are consumed by Executor via Redis.

### Events / Messages

- Meta-Learner writes weights to Redis; Executor reads `learner:weights:current` for signal fusion. No formal pub/sub required; polling Redis is sufficient.

---

## 6. Edge Cases & Error Handling

| # | Scenario | Expected Behavior |
|---|----------|-------------------|
| 1 | Win rate drop or weight drift beyond threshold | Freeze learning; revert weights; circuit breakers; manual or N stable trades to re-enable (SPEC-000 §5) |
| 2 | OpenRouter unavailable for post-trade reflection | Skip reflection; do not block; log (SPEC-007 fallback) |
| 3 | Trade log missing or malformed | Skip that trade for learning; do not crash; log anomaly |
| 4 | Replay backtester out of memory for long stream | Chunked replay or configurable window; document limits |
| 5 | Monte Carlo indicates no break-even edge | Per PRD §8: kill if no break-even; report to user |

---

## 7. Acceptance Criteria

- **AC-01:** Given CLOB orderbook and trade stream, when recording is enabled, then per-market snapshots/deltas and bot order intents/fills are stored with timestamps for replay.
- **AC-02:** Given recorded stream, when replay backtester runs, then it outputs expected vs realized cost_bps and fill_prob by condition (maker/taker, etc.).
- **AC-03:** Given BTC/ETH 1-min data, when baseline backtester runs, then it produces synthetic binary outcomes and metrics without Polymarket historical dumps.
- **AC-04:** Given N trades, when rolling optimization runs, then weight updates are bounded by learning_max_weight_delta (0.05) and learning_update_interval (50 trades).
- **AC-05:** Given Executor writes `trade:log:{trade_id}`, when Meta-Learner runs, then it reads trade log and updates `learner:weights:current` and related keys without blocking Executor.
- **AC-06:** Given learning divergence (win rate drop or weight drift), when circuit breaker triggers, then learning freezes and weights revert; no update until manual or N stable trades.
- **AC-07:** Given post-trade reflection is enabled, when a trade completes, then LLM summary is requested via SPEC-007 async and never blocks the critical path.

---

## 8. Test Plan

### Unit Tests

- [ ] Monte Carlo: confidence intervals and win rate / drawdown stats match reference implementation.
- [ ] Weight update: delta never exceeds 0.05; interval respected.
- [ ] Replay: deterministic output for same input stream.

### Integration Tests

- [ ] Executor writes trade log; Learner reads and updates weights; Executor reads `learner:weights:current` in next cycle.
- [ ] Circuit breaker: simulated divergence triggers freeze and revert.

### E2E Tests

- [ ] Full loop: Paper trades → trade log → Learner → weight update → Executor uses new weights in fusion.

### Manual / Exploratory

- [ ] Validate edge with Monte Carlo (Strategy PRD §3) before live; 500+ paper trades (SPEC-000).

---

## 9. Spec Mapping

| Spec | Relationship | Details |
|------|-------------|---------|
| SPEC-000: Architecture foundation | Depends on | Redis keys learner:*, config (learning_window_trades, learning_update_interval, learning_max_weight_delta), circuit breaker behavior |
| SPEC-001: Data acquisition pipeline | Depends on | Market data for recording and synthetic backtest (6.1a) |
| SPEC-002: Technical analyst agent | Shares data | TA signals are inputs to backtest/replay; Learner may optimize TA params |
| SPEC-003: Risk management agent | Shares data | Learner health may be read by Risk; circuit breaker coordination |
| SPEC-004: Trader/executor agent | Depends on | Executor writes `trade:log:*`; Executor reads `learner:weights:current` for fusion; contract for trade log defined here, implemented in SPEC-004 |
| SPEC-005: Narrative detection agent | Optional | Narrative could be included in replay; weight 0 until validated |
| SPEC-007: OpenRouter integration | Depends on | Post-trade reflection (LLM summaries) via SPEC-007 |
| SPEC-008: Infrastructure and deployment | Blocks | Learning visualizations (6.6) feed dashboard in SPEC-008 |

---

## 10. Open Questions

| # | Question | Owner | Status |
|---|----------|-------|--------|
| 1 | Exact schema of `trade:log:{trade_id}` (fields for Learner to read) | SPEC-004 / SPEC-006 | Resolved: per SPEC-000 §5.1 |
| 2 | Storage format and retention for CLOB orderbook recording (6.0) | Infra / Data | Open |
| 3 | N (number of stable trades) and threshold for re-enabling learning after circuit breaker | Risk / Product | Open |
