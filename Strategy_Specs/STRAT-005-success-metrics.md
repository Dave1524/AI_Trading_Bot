# STRAT-005: Success Metrics (Edge-Dependent)

> **Status:** Draft
> **Author:** Spec Writer (from Strategy PRD)
> **Date:** 2026-02-14
> **PRD Reference:** [PolyScalper Strategy PRD](../Docs/PolyScalper_Strategy_PRD.md) §5

---

## 1. Context & Goal

This spec defines edge-dependent success metrics for the PolyScalper strategy layer. Targets depend on the Edge Model (STRAT-003). For system uptime, community, and reliability metrics, the Architecture PRD applies. The goal is to have clear, measurable targets for win rate, profitability, cost per trade, learning improvement, and pre-live reliability so that go/no-go and iteration decisions are data-driven.

## 2. Scope

### In Scope

- Win rate target: > break-even rate per Edge Model (STRAT-003), measured over 1,000+ trades
- Profitability target: net positive after all costs in first 30 days live
- Cost per trade target: < $0.005 average (LLM + gas), rolling 7-day average
- Learning improvement target: +2% win rate over baseline via meta-learner after 500+ trades
- Pre-live reliability: zero unrecoverable errors in 100 simulated trades (gate before go-live)
- Measurement periods and reporting

### Out of Scope

- System uptime, latency, and infrastructure reliability — Architecture PRD
- Community or product metrics — Architecture PRD
- Definition of break-even rate — STRAT-003
- How meta-learner improves win rate — Architecture PRD §4 Feature 6

## 3. Functional Requirements

| ID | Requirement | Priority | Notes |
|----|-------------|----------|-------|
| FR-01 | Win rate SHALL be measured over 1,000+ trades; target SHALL be greater than break-even rate per Edge Model (STRAT-003) | Must | §5 table |
| FR-02 | Profitability SHALL be measured as net P&L after all costs; target SHALL be net positive in first 30 days live | Must | §5 table |
| FR-03 | Cost per trade (LLM + gas) SHALL be measured as rolling 7-day average; target SHALL be < $0.005 | Must | §5 table |
| FR-04 | Learning improvement SHALL be measured as win rate delta vs baseline after 500+ trades; target SHALL be +2% win rate over baseline via meta-learner | Must | §5 table |
| FR-05 | Pre-live gate: system SHALL achieve zero unrecoverable errors in 100 simulated trades before going live | Must | §5 table |
| FR-06 | Metrics SHALL be reportable (dashboard or export) with clear measurement period and sample size | Should | |
| FR-07 | daily_trade_cap SHALL be enforced and logged; metric: daily_trades_count vs cap | Must | PA-Scalping P10 |
| FR-08 | Trade log SHALL include setup_id and exit_reason_code for every trade; exit_reason: filled_tp, filled_sl, time_stop, invalidation, manual, error | Must | PA-Scalping P12 |
| FR-09 | Backtest validation SHALL use walk-forward (rolling train/test, no overlap) and out-of-sample (20% held out); CLOB replay or orderbook fill simulation required for go-live | Must | PA-Scalping R2 |

## 4. Non-Functional Requirements

| ID | Requirement | Target | Notes |
|----|-------------|--------|-------|
| NFR-01 | Metric freshness | Rolling metrics updated at least daily for live phase | |
| NFR-02 | Auditability | Raw trade and cost data retained for recomputing metrics | |

## 5. Data Model & Contracts

### Data Model

- **WinRateMetric**: period_start, period_end, trades_count, wins_count, win_rate_pct, break_even_rate_pct, target_met (boolean).
- **ProfitabilityMetric**: period (e.g. first 30 days), net_pnl_usd, total_costs_usd, target_met.
- **CostPerTradeMetric**: rolling_7d_avg_usd, llm_cost_usd, gas_cost_usd, target_met (<$0.005).
- **LearningImprovementMetric**: baseline_win_rate_pct, current_win_rate_pct, delta_pct, trades_count_since_baseline, target_met (+2%).
- **ReliabilityMetric**: simulated_trades_count, unrecoverable_errors_count, gate_passed (0 errors in 100 trades).

### API Contracts

- Metrics may be exposed via internal dashboard (Architecture SPEC-008) or batch export. No external API required for MVP.
- Inputs: trade log (fills, costs, outcomes), config (break_even_rate, baseline_win_rate reference).

### Events / Messages

- Optional: emit metric summary events (e.g. daily) for alerting when a target is missed.

## 6. Edge Cases & Error Handling

| # | Scenario | Expected Behavior |
|---|----------|-------------------|
| 1 | Fewer than 1,000 trades in period | Report win rate with sample size; do not claim target met until 1,000+ |
| 2 | Baseline win rate not yet defined (e.g. before 500 trades) | Learning improvement metric N/A until baseline established |
| 3 | Unrecoverable error in 1 of 100 simulated trades | Pre-live gate failed; do not go live until 100 trades with zero unrecoverable errors |
| 4 | Rolling 7-day cost includes days with no trades | Define: average over trades in window, or (total cost in 7d)/(trades in 7d); recommend per-trade average over 7d |
| 5 | First 30 days net negative | Profitability target missed; post-mortem and strategy/cost review |

## 7. Acceptance Criteria

- **AC-01:** Given a trade log with 1,000+ trades, when win rate is computed, then it is compared to break-even rate from STRAT-003 and target_met is true only if win_rate > break_even_rate.
- **AC-02:** Given first 30 days of live trading, when net P&L after all costs is computed, then profitability target is met only if net P&L > 0.
- **AC-03:** Given the last 7 days of trades and their LLM + gas costs, when cost per trade is computed as rolling average, then target is met only if average < $0.005.
- **AC-04:** Given 500+ trades and a defined baseline win rate, when current win rate is compared to baseline, then learning improvement target is met only if current - baseline >= 2%.
- **AC-05:** Given 100 simulated trades (e.g. paper or backtest with execution path), when unrecoverable errors are counted, then pre-live gate passes only if count = 0.
- **AC-06:** Walk-forward backtest: rolling train (e.g. 4 weeks) and test (e.g. 1 week) windows; no overlap.
- **AC-07:** Out-of-sample: final 20% of data held out; no strategy tuning on OOS. Resolution-only backtests INSUFFICIENT; CLOB replay or orderbook-based fill simulation required for go-live.

## 8. Test Plan

### Unit Tests

- [ ] Win rate and break-even comparison: known trade list → correct target_met
- [ ] Cost per trade: known cost series → rolling 7d average correct
- [ ] Learning delta: baseline and current → delta and target_met correct

### Integration Tests

- [ ] Metrics pipeline: trade log + config → all metric entities populated
- [ ] Pre-live gate: simulated run with 0 errors → gate passed; with 1 error → gate failed

### E2E Tests

- [ ] After backtest or paper run, metrics report matches manual calculation for a subset

### Manual / Exploratory

- [ ] Review metric definitions with product/quant for alignment with Edge Model

## 9. Spec Mapping

| Spec | Relationship | Details |
|------|-------------|---------|
| STRAT-003: Edge Model and Economics | Depends on | Break-even rate, cost definitions, and go-live gate (500 trades, Monte Carlo) come from STRAT-003; cost per trade target aligns with LLM+gas cap |
| STRAT-001: Alpha Hypotheses and Validation | Shares data | Win rate and learning improvement reflect hypothesis and playbook performance |
| STRAT-002: Strategy Signal Contract and Playbook | Shares data | Trade log produced by Executor from strategy signals; metrics computed from that log |
| Architecture PRD §4 Feature 6 (Meta-Learner) | Depends on | Learning improvement metric measures meta-learner effect |
| Architecture SPEC-008 (Infrastructure / Dashboard) | Depends on | Dashboard may surface these metrics |

## 10. Open Questions

| # | Question | Owner | Status |
|---|----------|-------|--------|
| 1 | Rolling 7-day cost: per-trade average (total cost / total trades in 7d) vs other definition | Strategy | Open |
| 2 | Baseline win rate for learning: fixed pre-meta-learner period or rolling? | Strategy | Open |
| 3 | "Unrecoverable error" definition (e.g. crash, stuck order, double-fill) | Engineering | Open |
