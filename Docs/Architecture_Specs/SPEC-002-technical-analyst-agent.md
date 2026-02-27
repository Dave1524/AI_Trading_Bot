# SPEC-002: Technical Analyst Agent

> **Status:** Draft
> **Author:** PolyScalper Team
> **Date:** 2026-02-14
> **PRD Reference:** [DOC-002 PolyScalper Architecture PRD](../DOC-002-PolyScalper_Architecture_PRD.md) §4.2 (Feature 2); [DOC-003 Strategy PRD](../DOC-003-PolyScalper_Strategy_PRD.md) §2 (Strategy Signal Contract)

---

## 1. Context & Goal

The Technical Analyst (TA) agent consumes price and market data from the Data Pipeline and produces trading signals that conform to the Strategy Signal Contract (Strategy PRD §2). TA runs on the critical path (Data → TA → Risk → Executor) and must complete within the latency budget. It computes lightweight indicators (RSI, EMA, volume) via TA-Lib/pandas-ta, uses Polymarket crowd odds as features, and may use micro ML (e.g. gradient-boosted trees); LSTM is deferred. Complex reasoning (regime detection) is done via OpenRouter async only, with results written to Redis and read by TA or Executor. TA output must include `expected_cost_bps`, `expected_fill_prob`, and other contract fields so the Executor can enforce the consumption rule.

---

## 2. Scope

### In Scope

- Lightweight indicators (RSI, EMA, volume) via TA-Lib/pandas-ta; < 100ms.
- Configurable indicator set and parameters per strategy profile (config).
- Polymarket crowd odds as features (e.g. contrarian when odds diverge from TA).
- Micro ML (e.g. gradient-boosted trees); LSTM deferred.
- Complex reasoning (regime detection) via OpenRouter; async only; write result to Redis; TA or downstream reads.
- Output conforms to Strategy PRD §2 (Strategy Signal Contract): direction, probability, confidence, expected_edge_bps, expected_cost_bps, expected_fill_prob, time_horizon_sec, invalidations, order_intent, tags.

### Out of Scope

- Risk checks or position sizing (SPEC-003).
- Order execution (SPEC-004).
- Narrative sentiment (SPEC-005).
- Backtesting or learning (SPEC-006); TA only produces signals.

---

## 3. Functional Requirements

| ID | Requirement | Priority | Notes |
|----|-------------|----------|-------|
| FR-01 | Compute lightweight indicators (RSI, EMA, volume) via TA-Lib/pandas-ta within 100ms | Must | Spec 2.1; 1.5 weeks |
| FR-02 | Support configurable indicator set and parameters per strategy profile (config-driven) | Must | Spec 2.1a; 0.5 weeks |
| FR-03 | Use Polymarket crowd odds as features; e.g. contrarian signal when odds diverge from TA view | Must | Spec 2.2; 1 week; reads `market:{id}:odds` |
| FR-04 | Emit signal object conforming to Strategy PRD §2: direction, probability, confidence, expected_edge_bps, expected_cost_bps, expected_fill_prob, time_horizon_sec, invalidations, order_intent, tags | Must | Executor consumes this; Strategy PRD §2 |
| FR-05 | Write TA signal to Redis key `signal:ta:{market_id}` (Hash); Executor reads | Must | Per SPEC-000 schema |
| FR-06 | Micro ML (e.g. gradient-boosted trees) for signal refinement; LSTM deferred | Should | Spec 2.3; 2 weeks |
| FR-07 | Regime detection via OpenRouter (SPEC-007); async only; write to Redis; do not block critical path | Should | Spec 2.4; 1 week; LLM weight 0 if fallback |
| FR-08 | If indicator calc exceeds 100ms, use reduced indicator set (fallback per SPEC-000 latency table) | Must | Drop in order: volume → EMA → RSI last (keep RSI as most critical); abstain if still over |

---

## 4. Non-Functional Requirements

| ID | Requirement | Target | Notes |
|----|-------------|--------|-------|
| NFR-01 | TA indicator calculation latency | < 100ms | Sync; per SPEC-000 §3.2 |
| NFR-02 | Redis read (price, odds) | < 10ms | Per SPEC-000 |
| NFR-03 | LLM reasoning (regime) | Async only; < 2000ms; never on critical path | SPEC-007 |

---

## 5. Data Model & Contracts

### Data Model

- **Reads:** `price:btc:1m` (and similar), `market:{id}:odds` from Data Pipeline (SPEC-001).
- **Writes:** `signal:ta:{market_id}` (Hash). Fields must match Strategy Signal Contract: direction, probability, confidence, expected_edge_bps, expected_cost_bps, expected_fill_prob, time_horizon_sec, invalidations, order_intent, tags. Optional: regime key for async result (e.g. `signal:ta:{market_id}:regime`).
- **Heartbeat:** `system:health:ta` per SPEC-000.

### RSI → Probability Mapping (ADR)

**Decision:** RSI is a regime-conditional *modulator* around 0.5, not a direct probability (e.g. RSI 83 ≠ 0.83 YES probability).

- **Range regime** (EMA_fast ≈ EMA_slow): RSI acts mean-reverting — high RSI ⇒ less YES, low RSI ⇒ more YES.
- **Trend regime** (EMA_fast ≠ EMA_slow by threshold): RSI acts as momentum/continuation — uptrend + high RSI ⇒ more YES; downtrend + high RSI ⇒ less YES.
- **Caps:** RSI-only band [0.42, 0.58]; multi-signal band [0.35, 0.65]. These are risk rails to prevent phantom edge, not statistically calibrated truth. Future Meta-Learner (SPEC-006) may empirically calibrate per market/timeframe.

**Rationale:** Linear RSI/100 mapping manufactured fake edge and bled after fees/spread. Bounded modulator with regime awareness aligns with market reality (mean reversion in ranges, momentum in trends).

### API Contracts

- No HTTP API; TA is invoked by scheduler or event (e.g. data ready). Input: market_id(s), current cycle time. Output: write to Redis only.

### Events / Messages

- TA may publish `signal:ready` (or equivalent) on Redis pub/sub to trigger Risk Manager; channel name per SPEC-000 open question. Alternatively Risk polls `signal:ta:*`.

---

## 6. Edge Cases & Error Handling

| # | Scenario | Expected Behavior |
|---|----------|-------------------|
| 1 | Stale price data (> 30s) | Do not emit signal or emit with flag; Risk/Executor can abstain |
| 2 | OpenRouter regime timeout/fallback | Use rule-based regime or weight 0; do not block |
| 3 | Missing market odds | Skip that market or emit with reduced confidence |
| 4 | Indicator calc > 100ms | Use reduced indicator set; if still over, skip cycle (abstain) |
| 5 | Redis write failure | Per SPEC-000: pause; no partial state |

---

## 7. Acceptance Criteria

- **AC-01:** Given fresh price and odds in Redis, when TA runs for a market, then `signal:ta:{market_id}` is written with all Strategy PRD §2 fields within 100ms of cycle start.
- **AC-02:** Given config specifies RSI(14), EMA(9), volume, when TA runs, then only those indicators are computed and result includes tags/labels for auditability.
- **AC-03:** Given Polymarket odds diverge from TA probability by > X%, when contrarian logic is enabled, then signal reflects contrarian bias per playbook.
- **AC-04:** Given OpenRouter is unavailable, when regime is requested async, then TA uses rule-based regime or weight 0 and does not block the critical path.
- **AC-05:** Given Executor reads `signal:ta:{market_id}`, when it evaluates order, then it can use expected_cost_bps and expected_fill_prob from the signal (Executor consumption rule in Strategy PRD §2).

---

## 8. Test Plan

### Unit Tests

- [ ] Indicator computation (RSI, EMA, volume) matches TA-Lib/pandas-ta reference for sample series.
- [ ] Output schema validates against Strategy Signal Contract (all required fields, types).

### Integration Tests

- [ ] TA reads from mock Redis (price, odds); writes `signal:ta:{market_id}`; Executor mock reads and validates contract.
- [ ] Latency: TA completes within 100ms for configured indicator set.

### E2E Tests

- [ ] Full pipeline: Data → TA → Risk → Executor (mock); signal flows and Executor receives valid contract.

### Manual / Exploratory

- [ ] Backtest TA signals against historical data (SPEC-006) for calibration.

---

## 9. Spec Mapping

| Spec | Relationship | Details |
|------|-------------|---------|
| SPEC-000: Architecture foundation | Depends on | Redis key schema, latency budget, config, failure behavior |
| SPEC-001: Data acquisition pipeline | Depends on | Reads `price:*`, `market:{id}:odds`; TA cannot run without pipeline |
| SPEC-003: Risk management agent | Blocks | Risk reads TA output (or risk state) after TA; TA writes before Risk runs |
| SPEC-004: Trader/executor agent | Blocks | Executor reads `signal:ta:{market_id}`; must conform to Strategy PRD §2 |
| SPEC-006: Meta-learner and backtester | Shares data | Learner may use TA output for backtest/replay; TA signals are inputs to learning |
| SPEC-007: OpenRouter integration | Depends on | Regime detection via SPEC-007; async only |

---

## 10. Open Questions

| # | Question | Owner | Status |
|---|----------|-------|--------|
| 1 | Exact mapping of TA output to expected_cost_bps / expected_fill_prob (TA vs Execution layer) | Strategy / SPEC-004 | Open |
| 2 | Redis key for async regime result (`signal:ta:{market_id}:regime` or inline in Hash) | SPEC-000 / SPEC-002 | Open |
| 3 | Reduced indicator set when over 100ms (which indicators to drop first) | TA owner | Resolved: volume → EMA → RSI (keep RSI last) |
