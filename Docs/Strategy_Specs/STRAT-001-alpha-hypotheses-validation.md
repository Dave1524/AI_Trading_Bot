# STRAT-001: Alpha Hypotheses and Validation

> **Status:** Draft
> **Author:** Spec Writer (from Strategy PRD)
> **Date:** 2026-02-14
> **PRD Reference:** [PolyScalper Strategy PRD](../Docs/PolyScalper_Strategy_PRD.md) §1

---

## 1. Context & Goal

The strategy layer must test a small set of explicit, testable alpha hypotheses aligned with price-action (PA) and Wyckoff-style scalping on Polymarket. Hypotheses must be detectable via deterministic pattern rules and measurable features, validatable via backtesting and paper trading, and linked to execution reality (fill probability and cost). The goal is to keep MVP scope tight by limiting the system to edges that can be validated net of expected fill cost/slippage.

## 2. Scope

### In Scope

- Definition and formalization of the three MVP alpha hypotheses (odds-lag, liquidity sweep mean-reversion, break-of-structure continuation)
- Requirements for deterministic detection (pattern rules + measurable features)
- Validation criteria via backtesting and paper trading
- Linkage to execution: fill probability and cost must be part of hypothesis validation
- Rule: drop hypotheses that cannot be validated net of expected fill cost/slippage

### Out of Scope

- Execution (order placement, signing, monitoring) — Architecture PRD §4 Feature 4
- Learning/parameter updates — Architecture PRD §4 Feature 6
- Concrete playbook pattern logic (sweep definition, BOS rules) — STRAT-002
- Cost/fee/spread/fill model implementation — STRAT-003

## 3. Functional Requirements

| ID | Requirement | Priority | Notes |
|----|-------------|----------|-------|
| FR-01 | System SHALL support the "odds-lag / microstructure mismatch" hypothesis: short-horizon prediction of next 1–5 min move conditional on rapid spot move + CLOB book imbalance + recent trade aggressor flow | Must | §1 candidate (1) |
| FR-02 | System SHALL support the "liquidity sweep → mean-reversion (Wyckoff spring/upthrust)" hypothesis: sweep/reclaim pattern with post-sweep reversion probability vs baseline, net of execution cost | Must | §1 candidate (2) |
| FR-03 | System SHALL support the "break-of-structure + retest continuation" hypothesis: clean breaks with retest on 1m/5m (volume/volatility filters), conditional win rate and EV for continuation entries; maker vs taker policy outcomes | Must | §1 candidate (3) |
| FR-04 | Each hypothesis SHALL be expressible with deterministic pattern rules and measurable features | Must | Required for backtest/paper validation |
| FR-05 | Each hypothesis SHALL be validatable via backtesting and paper trading | Must | |
| FR-06 | Hypothesis validation SHALL incorporate fill probability and execution cost; hypotheses that cannot be validated net of cost SHALL be dropped | Must | Non-goals in §1 |
| FR-07 | System MAY support additional hypotheses in future; MVP is limited to the three above | Could | |
| FR-08 | Each hypothesis SHALL be evaluated ONLY when market_state is defined; if market_state == undefined → hypothesis inactive, NO TRADE | Must | PA-Scalping P1: Market context leading |
| FR-09 | market_state SHALL be one of: RANGE, TREND_UP, TREND_DOWN, VOLATILITY_EXPANSION, VOLATILITY_COMPRESSION | Must | Deterministic; source: range detector + ATR regime |
| FR-10 | System SHALL maintain a setup registry with setup_id for each named setup; MVP setup_ids: wyckoff_spring, upthrust, bos_retest; max 5 setups | Must | PA-Scalping P6: Few setups, repeated |
| FR-11 | Every signal and validation record SHALL include setup_id; no signal without setup_id | Must | Links to STRAT-002 tags |

## 4. Non-Functional Requirements

| ID | Requirement | Target | Notes |
|----|-------------|--------|-------|
| NFR-01 | Determinism | Detection and feature computation must be reproducible given same inputs | Required for backtest consistency |
| NFR-02 | Traceability | Hypothesis ID and measured features must be logged per signal for audit | Links to STRAT-002 signal contract tags |

## 5. Data Model & Contracts

### Data Model

- **Hypothesis**: identifier (e.g. `odds_lag`, `wyckoff_spring`, `bos_retest`), detection rules reference, required features list, invalidation conditions.
- **Validation record**: hypothesis_id, backtest_run_id, paper_trade_window, win_rate, expected_edge_bps, expected_cost_bps, net_ev_bps, sample_size.

### API Contracts

- No external API; internal contract for "hypothesis evaluator" consumed by playbook (STRAT-002) and backtester (Architecture PRD §4 Feature 6). Input: market data + book state; Output: hypothesis active/inactive + features used.

### Events / Messages

- Hypothesis activation/deactivation events may be emitted for logging; payload includes hypothesis_id, features, timestamp. Optional for MVP.

## 6. Edge Cases & Error Handling

| # | Scenario | Expected Behavior |
|---|----------|-------------------|
| 1 | Insufficient data for feature computation (e.g. < N bars) | No hypothesis activation; do not emit signal |
| 2 | Conflicting signals from multiple hypotheses | Policy: single dominant hypothesis per market per cycle, or explicit tie-breaking rule (TBD in STRAT-002) |
| 3 | Backtest shows negative net EV for a hypothesis | Hypothesis flagged for drop or parameter tightening; no live use until re-validated |
| 4 | Fill rate in paper trading below threshold for a hypothesis | Alert; consider increasing minimum liquidity or reducing size per STRAT-004 |

## 7. Acceptance Criteria

- **AC-01:** Given market data and book state for a market, when the odds-lag hypothesis detection rules and features are evaluated, then the system outputs a deterministic active/inactive result and the measured features used.
- **AC-02:** Given a defined sweep/reclaim pattern (per STRAT-002), when backtesting the Wyckoff spring hypothesis, then post-sweep reversion probability vs baseline is computed net of expected_cost_bps.
- **AC-03:** Given a defined BOS+retest pattern (per STRAT-002), when evaluating continuation entries, then conditional win rate and EV are computed for both maker and taker policy.
- **AC-04:** Given a hypothesis that fails validation (negative net EV over 500+ simulated trades), when the validation report is produced, then the hypothesis is not used for live signals until re-validated or dropped.
- **AC-05:** Given market_state undefined, when hypothesis evaluator runs, then no hypothesis activates and no signal is emitted.
- **AC-06:** Given a signal, when validated, then setup_id is present and in registry.

## 8. Test Plan

### Unit Tests

- [ ] Feature computation for each hypothesis: same inputs → same feature vector
- [ ] Hypothesis active/inactive logic for boundary conditions (e.g. threshold at exact value)

### Integration Tests

- [ ] Backtest pipeline runs hypothesis validation and produces win rate, cost, net EV per hypothesis
- [ ] Paper trading pipeline records fill probability and realized cost per hypothesis

### E2E Tests

- [ ] Full backtest of all three hypotheses over historical window; assert outputs align with STRAT-003 break-even requirements

### Manual / Exploratory

- [ ] Review hypothesis drop decision when net EV is negative

## 9. Spec Mapping

| Spec | Relationship | Details |
|------|-------------|---------|
| STRAT-002: Strategy Signal Contract and Playbook | Depends on | Playbook patterns implement these hypotheses; signal contract carries hypothesis tags |
| STRAT-003: Edge Model and Economics | Depends on | Validation uses expected_cost_bps and break-even threshold from Edge Model |
| STRAT-004: Liquidity Specification | Shares data | Liquidity/fill assumptions affect hypothesis validation outcomes |
| Architecture PRD §4 Feature 6 (Meta-Learner / Backtester) | Depends on | Backtesting and Monte Carlo validate hypotheses; CLOB replay feeds feature computation |

## 10. Open Questions

| # | Question | Owner | Status |
|---|----------|-------|--------|
| 1 | Exact tie-breaking when multiple hypotheses fire for same market/cycle | Strategy | Resolved: highest confidence wins; if tie, setup_priority_order (STRAT-002) |
| 2 | Minimum sample size (e.g. 500 trades) per hypothesis for validation sign-off | Strategy | Open |
