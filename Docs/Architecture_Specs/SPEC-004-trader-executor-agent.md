# SPEC-004: Trader/Executor Agent

> **Status:** Draft
> **Author:** PolyScalper Team
> **Date:** 2026-02-14
> **PRD Reference:** [DOC-002 PolyScalper Architecture PRD](../DOC-002-PolyScalper_Architecture_PRD.md) §4.4 (Feature 4); [DOC-003 Strategy PRD](../DOC-003-PolyScalper_Strategy_PRD.md) §2 (Signal Contract, Executor consumption rule)

---

## 1. Context & Goal

The Trader/Executor agent aggregates signals from TA, Risk, and Meta-Learner and executes on Polymarket. It must consume the Strategy PRD §2 signal contract (`expected_cost_bps`, `expected_fill_prob`, etc.) and enforce the Executor consumption rule: do not place orders unless `expected_edge_bps - expected_cost_bps` is positive and exceeds a configurable minimum buffer. Executor implements: signal fusion (weighted voting; abstinence if aggregated confidence ≤ 58%); Polymarket CLOB execution (create, sign, submit, cancel, monitor; EIP-712-style signing, nonces/salts/expirations, market IDs); order lifecycle (idempotent place/cancel/replace, nonce management, retry queue, reconciliation); slippage protection (reject if > 1%); structured JSON logging and optional Telegram/Discord. It must support maker/taker policy per trade and record realized fill cost. If CLOB/signing cannot be validated end-to-end, system remains in paper mode. Paper mode: full pipeline, log only; min 500 simulated trades before live (SPEC-000).

---

## 2. Scope

### In Scope

- Signal fusion: weighted voting; abstinence if aggregated confidence ≤ min_confidence_threshold (default 0.58); weights from Meta-Learner (`learner:weights:current`).
- Polymarket CLOB execution: create, sign, submit, cancel, monitor using official CLOB client; EIP-712-style signing; nonces/salts/expirations; market IDs.
- Order lifecycle: idempotent place/cancel/replace; nonce management; retry queue; reconciliation vs local intent.
- Slippage protection: reject if slippage > max_slippage_pct (default 1%).
- Logging: structured JSON; optional Telegram/Discord.
- Read TA signals (`signal:ta:{market_id}`), Risk state (`risk:portfolio`), Learner weights (`learner:weights:current`), market liquidity (`market:{id}:liquidity`). Write `trade:log:{trade_id}` for Meta-Learner.
- Paper trading mode: log only; no live CLOB submission; validate before live.

### Out of Scope

- TA or Risk logic (SPEC-002, SPEC-003).
- Learning or backtesting (SPEC-006).
- OpenRouter (SPEC-007); Executor does not call LLM.

---

## 3. Functional Requirements

| ID | Requirement | Priority | Notes |
|----|-------------|----------|-------|
| FR-01 | Signal fusion: combine TA (and optional Narrative) signals with weighted voting; weights from `learner:weights:current`; abstain if aggregated confidence ≤ min_confidence_threshold (0.58) | Must | Spec 4.1; 1.5 weeks |
| FR-02 | Enforce Executor consumption rule: do not place order unless expected_edge_bps - expected_cost_bps > configurable minimum buffer; use signal contract from Strategy PRD §2 | Must | Strategy PRD §2 |
| FR-03 | Polymarket CLOB execution: create, sign, submit, cancel, monitor using official CLOB client; EIP-712-style signing; nonces/salts/expirations; market IDs | Must | Spec 4.2; 2 weeks; user wallet, CLOB client |
| FR-04 | Order lifecycle: idempotent place/cancel/replace; nonce management; retry queue (max 3 then alert per SPEC-000); reconciliation vs local intent | Must | Spec 4.2a; 1 week |
| FR-05 | Slippage protection: reject order if slippage > max_slippage_pct (1%); do not submit | Must | Spec 4.3; 0.5 weeks |
| FR-06 | Support maker/taker policy per trade (order_intent from signal); record realized fill cost for calibration vs expected_cost_bps | Must | PRD §4.4 |
| FR-07 | Write `trade:log:{trade_id}` (Hash) with fields needed by Meta-Learner: market_id, side, size, expected_cost_bps, realized_cost_bps, fill_prob, outcome, timestamp, etc. | Must | SPEC-000 schema; SPEC-006 reads |
| FR-08 | Logging: structured JSON; optional Telegram/Discord for alerts/trades | Should | Spec 4.4; 1 week |
| FR-09 | Paper trading mode: run full pipeline including Risk approval; log order intent and would-be execution; do not submit to CLOB; MUST validate before enabling live | Must | Spec 3.3; 500+ paper trades per SPEC-000 |
| FR-10 | If CLOB or signing cannot be validated end-to-end (e.g. test failure), remain in paper mode; do not enable live | Must | PRD §4.4 |

---

## 4. Non-Functional Requirements

| ID | Requirement | Target | Notes |
|----|-------------|--------|-------|
| NFR-01 | Signal fusion + decision latency | < 100ms sync | Per SPEC-000 §3.2 |
| NFR-02 | On-chain execution | < 3000ms async (fire); retry, nonce management | Per SPEC-000 |
| NFR-03 | Security | No custody; user wallet; keys in env/keystore; execution audit | SPEC-000 |
| NFR-04 | Idempotency | Place/cancel/replace idempotent by client-defined id or nonce | Avoid duplicate orders |

---

## 5. Data Model & Contracts

### Data Model

- **Reads:** `signal:ta:{market_id}`, `signal:narrative:{market_id}` (optional), `risk:portfolio`, `learner:weights:current`, `market:{id}:odds`, `market:{id}:liquidity`. When `learner:weights:current` is empty (cold start), use defaults per SPEC-000 §5.3.
- **Writes:** `trade:log:{trade_id}` (Hash). Required fields per SPEC-000 §5.1: market_id, direction, size, outcome, pnl_pct, timestamp_placed, expected_cost_bps, realized_cost_bps. Add order_intent, filled, timestamp_fill as applicable.
- **Heartbeat:** `system:health:executor` per SPEC-000.

### API Contracts

- **Polymarket CLOB:** Use official CLOB client. Create order (market, side, size, price if limit), sign (EIP-712), submit, cancel, monitor fill. Exact API per Polymarket docs. Nonce/salt/expiration per client requirements.
- **Internal:** Executor is invoked after Risk (event or poll). Input: approved intent from Risk + fused signal. Output: Redis trade log + CLOB submission (or log only in paper).

### Events / Messages

- Wallet nonce rejection/timeout: queue, nonce resync, retry max 3 then alert (SPEC-000 §5).

---

## 6. Edge Cases & Error Handling

| # | Scenario | Expected Behavior |
|----|----------|-------------------|
| 1 | Risk veto (risk:portfolio status = veto) | Do not place order; log abstain |
| 2 | Aggregated confidence ≤ 0.58 | Abstain; no order |
| 3 | expected_edge_bps - expected_cost_bps ≤ minimum buffer | Do not place; log |
| 4 | Slippage > 1% at submit time | Reject; do not submit; log |
| 5 | Wallet nonce conflict / timeout | Queue; nonce resync; retry max 3 then alert (SPEC-000) |
| 6 | CLOB reject (e.g. insufficient liquidity) | Log; retry or skip per policy; do not crash |
| 7 | Paper mode | Log order intent; do not call CLOB submit |
| 8 | Redis unavailable | Per SPEC-000: pause; do not place |

---

## 7. Acceptance Criteria

- **AC-01:** Given Risk approval and fused confidence > 0.58, when Executor runs, then it evaluates expected_edge_bps - expected_cost_bps and places order only if above minimum buffer (Strategy PRD §2).
- **AC-02:** Given TA and Learner weights in Redis, when Executor fuses signals, then weighted voting uses learner:weights:current and produces one decision per market.
- **AC-03:** Given order is placed, when Executor submits to CLOB, then it uses EIP-712 signing, nonces/salts/expirations, and market IDs per CLOB client; idempotent place/cancel/replace.
- **AC-04:** Given slippage at submit exceeds 1%, when Executor checks, then it rejects and does not submit; logs reason.
- **AC-05:** Given fill (or reject), when Executor completes, then it writes `trade:log:{trade_id}` with expected_cost_bps, realized cost, fill outcome for Meta-Learner.
- **AC-06:** Given paper mode enabled, when Executor runs, then it logs order intent and does not call CLOB submit; no live orders.
- **AC-07:** Given CLOB or signing validation fails in tests, when operator enables live, then system remains in paper mode until validation passes.

---

## 8. Test Plan

### Unit Tests

- [ ] Signal fusion: weighted sum and confidence threshold (0.58) produce correct abstain/approve.
- [ ] Consumption rule: order rejected when expected_edge_bps - expected_cost_bps below buffer.
- [ ] Slippage check: order rejected when estimated slippage > 1%.

### Integration Tests

- [ ] Read Risk, TA, Learner from Redis; compute fusion; write trade log (mock CLOB).
- [ ] Paper mode: no CLOB submit; trade log still written for Learner.
- [ ] Idempotent place: same idempotency key does not double-submit.
- [ ] Nonce resync: on nonce error, retry and alert after 3.

### E2E Tests

- [ ] Full pipeline with testnet or mock CLOB: Data → TA → Risk → Executor; order created and signed; trade log written.
- [ ] 500+ paper trades (SPEC-000) before live gate.

### Manual / Exploratory

- [ ] Validate CLOB/signing end-to-end on testnet before live.

---

## 9. Spec Mapping

| Spec | Relationship | Details |
|------|-------------|---------|
| SPEC-000: Architecture foundation | Depends on | Redis keys, config (min_confidence_threshold, max_slippage_pct), failure (nonce, Redis), latency, paper gate |
| SPEC-001: Data acquisition pipeline | Depends on | Reads market odds, liquidity for execution context |
| SPEC-002: Technical analyst agent | Depends on | Reads signal:ta:{market_id}; must conform to Strategy PRD §2 |
| SPEC-003: Risk management agent | Depends on | Reads risk:portfolio; must not place if veto; paper mode coordinated |
| SPEC-005: Narrative detection agent | Depends on | Optional read signal:narrative:{market_id}; weight 0 until validated |
| SPEC-006: Meta-learner and backtester | Depends on | Reads learner:weights:current for fusion; writes trade:log:* for Learner |
| SPEC-008: Infrastructure and deployment | Blocks | Dashboard (PnL, trade log, positions) and alerts consume Executor output |

---

## 10. Open Questions

| # | Question | Owner | Status |
|---|----------|-------|--------|
| 1 | Exact schema of `trade:log:{trade_id}` (agreed with SPEC-006) | SPEC-004 / SPEC-006 | Resolved: per SPEC-000 §5.1 |
| 2 | Configurable minimum buffer for expected_edge_bps - expected_cost_bps | Product / Strategy | Open |
| 3 | Official Polymarket CLOB client package and version; EIP-712 details | Backend | Open |
