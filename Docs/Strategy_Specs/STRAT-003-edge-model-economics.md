# STRAT-003: Edge Model and Economics

> **Status:** Draft
> **Author:** Spec Writer (from Strategy PRD)
> **Date:** 2026-02-14
> **PRD Reference:** [PolyScalper Strategy PRD](../Docs/PolyScalper_Strategy_PRD.md) §3

---

## 1. Context & Goal

The system is only viable if expected value per trade is positive after all costs. This spec defines the runtime cost model (spread, fees, slippage, impact, gas), the expected-value and break-even logic, LLM cost model, and the gate that prevents go-live until backtesting and paper trading demonstrate win rate above break-even over a minimum of 500 simulated trades with positive EV at the 95th percentile (Monte Carlo). Constant cost assumptions are not sufficient for strict scalping; cost must be a function of market conditions and execution policy (maker vs taker).

## 2. Scope

### In Scope

- Runtime cost model outputs per market per decision cycle: spread_bps, fee_bps, slippage_bps, impact_bps, gas_usd, expected_cost_bps
- How each cost component is modeled (spread from CLOB, fees from config/endpoint, slippage from size vs depth, impact from liquidity/history, gas in USD → bps)
- Expected value model: p > p_break-even(c_bps); EV distribution across market condition buckets; maker vs taker explicit in EV reporting
- Monte Carlo simulation requirements: variable win rates (50–58%), position sizing, fee structures, drawdown sequences, bankroll depletion, black swan; parameterized to deployment capital
- LLM cost model: tiers (local/TA $0, narrative ~$0.02/call, complex ~$0.10/call), target <$0.005/trade amortized, daily spend cap (e.g. $1/day)
- Break-even gate: no go-live until backtest + paper show win rate > break-even (est. 53–54%) over ≥500 simulated trades; Monte Carlo positive EV at 95th percentile
- Optional: estimated taxes (e.g. capital gains) for net profitability

### Out of Scope

- Execution (placing/cancelling orders) — Architecture PRD §4 Feature 4
- CLOB replay and orderbook recording implementation — Architecture PRD §4 Feature 6
- Liquidity thresholds and position caps (market impact bound is referenced here; full liquidity spec in STRAT-004)

## 3. Functional Requirements

| ID | Requirement | Priority | Notes |
|----|-------------|----------|-------|
| FR-01 | System SHALL compute per market per decision cycle: spread_bps, fee_bps, slippage_bps, impact_bps, gas_usd, expected_cost_bps | Must | §3.1 |
| FR-02 | spread_bps SHALL be computed from CLOB top-of-book (best_ask, best_bid) | Must | Taker typically pays spread; maker depends on fill prob and adverse selection |
| FR-03 | fee_bps SHALL be loaded from config or endpoint and applied per maker/taker policy; refresh daily/weekly with periodic review logic | Must | §3.1 table |
| FR-04 | slippage_bps SHALL be estimated from order size vs book depth (L2/L3); tied to orderbook recording/replay (Architecture §4 Feature 6) | Must | §3.1 |
| FR-05 | impact_bps SHALL be estimated from liquidity and historical slippage; system SHALL reject trades exceeding configured impact bound | Must | §3.1 |
| FR-06 | gas_usd SHALL be estimated for place/cancel/settle lifecycle and converted to bps vs position size; treat conservatively for MVP | Must | §3.1 |
| FR-07 | expected_cost_bps SHALL equal spread_bps + fee_bps + slippage_bps + impact_bps + gas_bps; Executor SHALL log expected vs realized cost for calibration | Must | §3.1 |
| FR-08 | EV model SHALL use dynamic cost from §3.1 (no constant "3–4% cost drag"); position size per trade SHALL be configurable (e.g. $30 at 0.3% of $10k) | Must | §3.2 |
| FR-09 | System SHALL validate that strategy output satisfies p > p_break-even(c_bps) where c_bps = expected_cost_bps | Must | §3.2 |
| FR-10 | EV SHALL be reported as a distribution across market condition buckets (tight vs wide spread, high vs low liquidity, maker vs taker) | Should | §3.2 |
| FR-11 | Monte Carlo SHALL model: variable win rates (50–58%), position sizing, fee structures, drawdown sequences, bankroll depletion, black swan; parameterized to deployment capital | Must | §3.2, Architecture §4 Feature 6 |
| FR-12 | LLM cost SHALL be tracked per task tier: TA local $0, narrative Haiku ~$0.02/call, complex Opus ~$0.10/call; target <$0.005 average per trade; configurable daily LLM spend cap (e.g. $1/day) | Must | §3.3 |
| FR-13 | System MUST NOT go live until backtesting and paper trading show win rate consistently above break-even (est. 53–54%) over ≥500 simulated trades and Monte Carlo shows positive EV at 95th percentile | Must | §3.4 |
| FR-14 | Optionally include estimated taxes (e.g. capital gains) for net profitability after all costs | Could | §3.4 |
| FR-15 | Cost model SHALL accept book_depth_bps, book_imbalance (bid_vol/(bid_vol+ask_vol)), order_size, order_intent; NO constant cost assumptions for scalping | Must | PA-Scalping R1 |
| FR-16 | For range/mean-reversion setups, target R SHALL be in [target_r_min, target_r_max] (default 0.2–0.6); TP tied to range boundary or ATR multiple | Must | PA-Scalping P8 |

## 4. Non-Functional Requirements

| ID | Requirement | Target | Notes |
|----|-------------|--------|-------|
| NFR-01 | Cost model freshness | spread/fees refreshed at least per decision cycle; fee config refresh daily/weekly | |
| NFR-02 | Monte Carlo runtime | Parameterized so runs complete within backtest pipeline budget | Architecture / STRAT-006 |
| NFR-03 | Guardrail | Daily LLM spend cap enforced; no orders if cap exceeded | §3.3 |

## 5. Data Model & Contracts

### Data Model

**CostModelInput** (per market, per decision cycle):
- book_depth_bps, book_imbalance (bid_volume/(bid_volume+ask_volume)), order_size, order_intent

**CostModelOutput** (per market, per decision cycle):

| Field | Type | Description |
|-------|------|-------------|
| spread_bps | number | From best_ask - best_bid |
| fee_bps | number | Platform + maker/taker from config |
| slippage_bps | number | From order size vs book depth |
| impact_bps | number | From liquidity + historical slippage |
| gas_usd | number | Estimated gas USD for lifecycle |
| gas_bps | number | gas_usd converted to bps vs position size |
| expected_cost_bps | number | Sum of above bps components |

**Target R** (for range/mean-reversion setups): target_r_min (default 0.2), target_r_max (default 0.6); tp_tied_to_range = true

**Break-even**: p_break_even(c_bps) = function of binary payoff and c_bps; formula to be implemented (e.g. for 0.9 payoff fraction, p_be ≈ 0.53–0.54 for typical c_bps).

**EVReport**: market_condition_bucket, maker_vs_taker, win_rate, expected_edge_bps, expected_cost_bps, net_ev_bps, sample_size.

### API Contracts

- Cost model: input = market_id, order_intent (maker/taker), order_size, book snapshot; output = CostModelOutput.
- Config: fee schedule, impact bound (max impact_bps), gas assumptions, position size, daily LLM cap.

### Events / Messages

- Cost model outputs may be logged with each signal. Executor logs expected_cost_bps and realized cost per trade for calibration.

## 6. Edge Cases & Error Handling

| # | Scenario | Expected Behavior |
|---|----------|-------------------|
| 1 | Book empty or missing best bid/ask | Do not compute spread; no signal or flag market as invalid for trading |
| 2 | impact_bps exceeds configured bound | Reject trade; do not emit order intent |
| 3 | Fee config missing or stale | Use last known fees; alert for periodic review; optionally block trading until refreshed |
| 4 | Monte Carlo shows negative EV at 95th percentile | Do not allow go-live; report to operator |
| 5 | Daily LLM cap reached | Stop LLM calls for remainder of day; do not block non-LLM signals (e.g. TA-only) per config |
| 6 | Win rate in paper trading below break-even over 500 trades | Do not go live; re-evaluate strategy or costs |

## 7. Acceptance Criteria

- **AC-01:** Given a market and order intent (maker/taker), when the cost model runs, then spread_bps, fee_bps, slippage_bps, impact_bps, gas_bps and expected_cost_bps are produced and expected_cost_bps = sum of bps components.
- **AC-02:** Given strategy output with probability p and expected_cost_bps c_bps, when validating EV, then the system checks p > p_break_even(c_bps) and rejects signal if false.
- **AC-03:** Given a completed trade, when the Executor logs result, then both expected_cost_bps and realized cost (or fill price vs expected) are recorded for calibration.
- **AC-04:** Given Monte Carlo parameterized to deployment capital, when the simulation runs, then output includes EV distribution and 95th percentile; go-live is blocked if 95th percentile EV ≤ 0.
- **AC-05:** Given LLM usage during trading, when daily spend reaches the configured cap, then further LLM calls are blocked until next day (or cap reset).
- **AC-06:** Given backtest and paper trading results, when win rate over ≥500 trades is below break-even (53–54%) or Monte Carlo fails 95th percentile, then the system does not allow transition to live trading.

## 8. Test Plan

### Unit Tests

- [ ] Cost model: known book + config → expected_cost_bps matches hand calculation
- [ ] p_break_even(c_bps): formula tested for boundary values
- [ ] LLM cost aggregation: per-call costs sum to <$0.005/trade for given frequencies

### Integration Tests

- [ ] Cost model integrated with strategy layer: every signal has expected_cost_bps from this model
- [ ] Executor logs expected vs realized cost; calibration job can read and compare
- [ ] Daily LLM cap: after N calls at known cost, next call is blocked

### E2E Tests

- [ ] Full backtest run: cost model used throughout; 500+ trades; win rate and Monte Carlo evaluated; gate passes or fails as specified

### Manual / Exploratory

- [ ] Sensitivity of break-even rate to fee and spread assumptions

## 9. Spec Mapping

| Spec | Relationship | Details |
|------|-------------|---------|
| STRAT-001: Alpha Hypotheses and Validation | Depends on | Validation uses break-even and cost from this spec |
| STRAT-002: Strategy Signal Contract and Playbook | Depends on | Strategy signal expected_cost_bps and expected_fill_prob come from this model (and STRAT-004 for liquidity) |
| STRAT-004: Liquidity Specification | Shares data | Impact bound and liquidity thresholds feed impact_bps; position cap affects size in slippage/impact |
| STRAT-005: Success Metrics | Depends on | Cost per trade and profitability metrics defined there use this model |
| Architecture PRD §4 Feature 4 (Executor) | Depends on | Executor consumes expected_cost_bps; logs realized cost |
| Architecture PRD §4 Feature 6 (Meta-Learner / Backtester) | Depends on | Monte Carlo and CLOB replay live in that feature; cost model feeds both |

## 10. Open Questions

| # | Question | Owner | Status |
|---|----------|-------|--------|
| 1 | Exact formula for p_break_even(c_bps) for Polymarket binary payoff structure | Quant | Open |
| 2 | Gas lifecycle (place/cancel/settle) assumptions and USD estimate source | Engineering | Open |
| 3 | Market condition bucket definitions (tight/wide spread, high/low liquidity thresholds) | Strategy | Open |
