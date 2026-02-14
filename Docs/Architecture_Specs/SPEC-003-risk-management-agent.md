# SPEC-003: Risk Management and Position Sizing Agent

> **Status:** Draft
> **Author:** PolyScalper Team
> **Date:** 2026-02-14
> **PRD Reference:** [DOC-002 PolyScalper Architecture PRD](../DOC-002-PolyScalper_Architecture_PRD.md) §4.3 (Feature 3)

---

## 1. Context & Goal

The Risk Management agent has VETO POWER over all trades. It runs on the critical path after TA and before Executor. It computes position size (Kelly + edge estimates), enforces hard caps (0.5% capital/trade, 1% of market liquidity), daily loss cap (3%), consecutive loss cooldown (5 losses / 15 min), per-market and time-based exposure (max 10% capital at risk simultaneously; exposure decay), and drawdown circuit breaker (24h rolling > 5% → safe mode). Paper trading mode runs the full pipeline but logs only; system MUST validate in paper before going live. All risk config uses SPEC-000 parameter names and defaults.

---

## 2. Scope

### In Scope

- Kelly + edge estimates; hard cap 0.5% capital/trade; cap 1% of market liquidity.
- Daily loss cap (3%); consecutive loss cooldown (5/15 min); per-market exposure.
- Time-based exposure: max 10% capital at risk simultaneously; exposure decay.
- Paper trading mode: full pipeline, log only; MUST validate before live.
- Drawdown circuit breaker: 24h rolling > 5% → safe mode.
- Write risk state to `risk:portfolio` (Hash); Executor reads for approval/veto.

### Out of Scope

- TA signal generation (SPEC-002).
- Order execution or CLOB (SPEC-004).
- Learning or backtesting (SPEC-006); Risk only enforces limits.

---

## 3. Functional Requirements

| ID | Requirement | Priority | Notes |
|----|-------------|----------|-------|
| FR-01 | Compute position size using Kelly + edge estimates; enforce hard cap 0.5% capital per trade and 1% of market liquidity | Must | Spec 3.1; 1 week |
| FR-02 | Enforce daily loss cap: when daily loss ≥ 3% (config `daily_loss_cap_pct`), halt new trades until reset | Must | Spec 3.2; 1 week |
| FR-03 | Enforce consecutive loss cooldown: after 5 losses within 15 min (`consecutive_loss_cooldown`), pause for cooldown; no new trades during pause | Must | Spec 3.2 |
| FR-04 | Enforce per-market exposure and time-based exposure: max 10% capital at risk simultaneously; exposure decay | Must | Spec 3.2a; 0.5 weeks |
| FR-05 | Drawdown circuit breaker: when 24h rolling loss > 5% (`drawdown_circuit_breaker`), enter safe mode (no new trades); manual review to exit | Must | Spec 3.4; 0.5 weeks |
| FR-06 | Paper trading mode: run full pipeline (Data → TA → Risk → Executor), but Executor logs only (no live orders); MUST be validated before enabling live | Must | Spec 3.3; 1.5 weeks; depends on Feature 4 |
| FR-07 | Write risk state to Redis key `risk:portfolio` (Hash): approved/veto, size, reason codes; Executor reads before placing any order | Must | Per SPEC-000 |
| FR-08 | Read config from SPEC-000: max_position_pct, max_position_pct_hard_cap, daily_loss_cap_pct, consecutive_loss_cooldown, drawdown_circuit_breaker, min_market_liquidity, max_liquidity_pct | Must | No duplicate defaults |

---

## 4. Non-Functional Requirements

| ID | Requirement | Target | Notes |
|----|-------------|--------|-------|
| NFR-01 | Risk check latency | < 50ms | Sync; per SPEC-000 §3.2 |
| NFR-02 | On any risk veto, response is REJECT; Executor must not place order | Must | Per SPEC-000 fallback table |
| NFR-03 | Availability | 99% uptime; risk state consistent with Redis | Per SPEC-000 |

---

## 5. Data Model & Contracts

### Data Model

- **Reads:** `market:{id}:liquidity`, `market:{id}:odds` (for liquidity cap); `trade:log:*` for PnL. Risk reads trade:log entries in last 24h (daily/drawdown) and last 15 min (consecutive loss); computes from outcome, pnl_pct, timestamp. Query bounded to stay within 50ms.
- **Writes:** `risk:portfolio` (Hash). Fields per SPEC-000 §5.1: status (approved | veto), max_size_pct, reason, timestamp.
- **Heartbeat:** `system:health:risk` per SPEC-000.

### API Contracts

- No HTTP API; Risk is invoked after TA (event or poll). Input: market_id, proposed size/side from TA or Executor request. Output: write `risk:portfolio`; Executor reads to decide place or abstain.

### Events / Messages

- Risk may subscribe to TA `signal:ready` (or poll); after evaluation, Executor reads `risk:portfolio`. No formal event name mandated here; see SPEC-000.

---

## 6. Edge Cases & Error Handling

| # | Scenario | Expected Behavior |
|---|----------|-------------------|
| 1 | Daily loss already at 3% | Veto all new trades; status = veto, reason = daily_cap |
| 2 | 5 consecutive losses in 15 min | Veto; cooldown; no new trades until 15 min elapsed |
| 3 | 24h rolling loss > 5% | Safe mode; veto all; reason = drawdown_circuit_breaker |
| 4 | Proposed size > 0.5% capital or > 1% liquidity | Veto or reduce to cap; reason = size_cap |
| 5 | Redis unavailable | Per SPEC-000: pause all trading; Risk does not write; Executor should not place |
| 6 | Paper mode enabled | Risk runs normally; Executor only logs; no live orders |

---

## 7. Acceptance Criteria

- **AC-01:** Given daily loss is below 3%, when Risk evaluates a valid TA signal, then it writes `risk:portfolio` with status approved or veto and reason within 50ms.
- **AC-02:** Given daily loss reaches 3%, when Risk evaluates, then status = veto and reason = daily_cap; Executor does not place new orders.
- **AC-03:** Given 5 consecutive losses in the last 15 min, when Risk evaluates, then status = veto and reason = cooldown; no new trades until cooldown elapsed.
- **AC-04:** Given 24h rolling loss > 5%, when Risk evaluates, then status = veto and reason = drawdown_circuit_breaker; system in safe mode until manual review.
- **AC-05:** Given paper mode is enabled, when Executor runs, then it logs order intent but does not submit to CLOB; Risk still runs and writes `risk:portfolio`.
- **AC-06:** Given proposed size exceeds 0.5% capital, when Risk runs, then it vetoes or reduces size to cap and writes reason.

---

## 8. Test Plan

### Unit Tests

- [ ] Kelly + caps: position size never exceeds 0.5% capital or 1% liquidity.
- [ ] Daily loss logic: at 3% loss, next evaluation returns veto.
- [ ] Consecutive loss counter and 15 min window: 5th loss triggers cooldown.
- [ ] Drawdown: 24h rolling loss > 5% triggers safe mode.

### Integration Tests

- [ ] Risk reads from Redis (liquidity, trade log or PnL); writes `risk:portfolio`; Executor mock reads and respects veto.
- [ ] Paper mode: Executor receives approved but does not submit; log only.

### E2E Tests

- [ ] Full pipeline with simulated losses: daily cap and drawdown trigger; safe mode persists until reset.

### Manual / Exploratory

- [ ] Validate risk limits with 500+ paper trades (SPEC-000 NFR-09) before live.

---

## 9. Spec Mapping

| Spec | Relationship | Details |
|------|-------------|---------|
| SPEC-000: Architecture foundation | Depends on | Redis key `risk:portfolio`, config params, failure behavior, latency 50ms |
| SPEC-001: Data acquisition pipeline | Depends on | Reads `market:{id}:liquidity` (and odds if needed) |
| SPEC-002: Technical analyst agent | Blocks | Risk runs after TA; reads TA output or Executor request |
| SPEC-004: Trader/executor agent | Blocks | Executor reads `risk:portfolio` before every order; paper mode in SPEC-004 |
| SPEC-006: Meta-learner and backtester | Shares data | Learner may read risk state for analytics; Risk does not depend on Learner |
| SPEC-008: Infrastructure and deployment | Shares data | Monitoring may read `risk:portfolio` or health |

---

## 10. Open Questions

| # | Question | Owner | Status |
|---|----------|-------|--------|
| 1 | Source of daily/consecutive loss and 24h drawdown (Executor writes where? Aggregate service?) | SPEC-004 / SPEC-006 | Resolved: Risk reads trade:log:* and computes |
| 2 | Exact schema of `risk:portfolio` (fields for Executor to parse) | SPEC-003 / SPEC-004 | Resolved: per SPEC-000 §5.1 |
| 3 | Exposure decay formula (time-based 10% at risk) | Risk owner | Open |
