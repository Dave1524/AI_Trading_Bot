# STRAT-004: Liquidity Specification

> **Status:** Draft
> **Author:** Spec Writer (from Strategy PRD)
> **Date:** 2026-02-14
> **PRD Reference:** [PolyScalper Strategy PRD](../Docs/PolyScalper_Strategy_PRD.md) §4

---

## 1. Context & Goal

The bot must be liquidity-aware to avoid self-defeating trades where its own orders move the market. This spec defines minimum market liquidity, position caps relative to liquidity, slippage monitoring and adaptive thresholds, market impact estimation and rejection rules, and dynamic liquidity adjustments per asset/market so that stricter rules apply in thinner markets.

## 2. Scope

### In Scope

- Minimum market liquidity: only enter markets with >$5,000 available liquidity within 2% of mid price
- Position cap: position size capped at 1% of available liquidity to limit market impact
- Slippage monitoring: track expected vs actual fill price per trade; if average slippage exceeds 1% over a rolling 50-trade window, increase minimum liquidity threshold by 25% and alert
- Market impact estimation: before each trade, estimate price impact from order book depth; reject trades where estimated impact > 0.5%
- Dynamic liquidity adjustments: liquidity thresholds and position caps adjustable per asset/market based on observed liquidity and slippage (stricter for thinner markets)

### Out of Scope

- Execution (order placement, fill reporting) — Architecture PRD §4 Feature 4
- Cost model implementation (impact_bps, slippage_bps) — STRAT-003; this spec defines the rules and thresholds that the cost model and Executor enforce
- Definition of "available liquidity" (e.g. L2 depth within 2%) — may be shared with data pipeline (Architecture SPEC-001)

## 3. Functional Requirements

| ID | Requirement | Priority | Notes |
|----|-------------|----------|-------|
| FR-01 | System SHALL only enter markets with > $5,000 in available liquidity within 2% of mid price | Must | §4 first bullet |
| FR-02 | Position size SHALL be capped at 1% of available liquidity (within 2% of mid) to limit market impact | Must | §4 second bullet |
| FR-03 | System SHALL track expected vs actual fill price per trade | Must | §4 third bullet |
| FR-04 | Over a rolling 50-trade window, if average slippage exceeds 1%, system SHALL increase minimum liquidity threshold by 25% and SHALL alert | Must | §4 third bullet |
| FR-05 | Before each trade, system SHALL estimate price impact from order book depth and SHALL reject trades where estimated impact > 0.5% | Must | §4 fourth bullet |
| FR-06 | Liquidity thresholds and position caps SHALL be adjustable per asset/market based on observed liquidity and slippage; thinner markets SHALL use stricter settings | Must | §4 fifth bullet |
| FR-07 | "Available liquidity" SHALL be defined as the sum of depth within 2% of mid price (configurable); definition SHALL be documented and consistent with cost model (STRAT-003) | Should | |

## 4. Non-Functional Requirements

| ID | Requirement | Target | Notes |
|----|-------------|--------|-------|
| NFR-01 | Slippage computation | Use same book snapshot as cost model for consistency | |
| NFR-02 | Alerting | 25% threshold increase and slippage breach must trigger operator-visible alert | |

## 5. Data Model & Contracts

### Data Model

- **LiquiditySnapshot** (per market, per cycle): mid_price, available_liquidity_usd (within 2% of mid), depth_bps (aggregate depth in bps from mid; for cost model), imbalance (bid_volume/(bid_volume+ask_volume); float [0,1]; for fill/cost model), depth_l2_breakdown (optional).
- **LiquidityConfig** (per market or global): min_liquidity_usd (default 5000), max_position_pct_of_liquidity (default 0.01), max_impact_pct (default 0.005), slippage_rolling_window_trades (50), slippage_alert_pct (0.01), liquidity_increase_on_breach_multiplier (1.25).
- **SlippageRecord**: trade_id, expected_fill_price, actual_fill_price, slippage_bps or slippage_pct; rolling aggregate (e.g. last 50 trades) for average slippage.

### API Contracts

- Input to liquidity check: market_id, order_size_usd, book snapshot (or liquidity snapshot). Output: allowed (boolean), reason (e.g. "insufficient liquidity", "impact > 0.5%", "position > 1% of liquidity").
- Config endpoint or file: per-market overrides for min_liquidity_usd, position_cap_pct, max_impact_pct.

### Events / Messages

- Emit alert when average slippage > 1% over 50 trades and when minimum liquidity threshold is increased by 25%. Optionally emit liquidity snapshot with each signal for audit.

## 6. Edge Cases & Error Handling

| # | Scenario | Expected Behavior |
|---|----------|-------------------|
| 1 | Available liquidity between 0 and $5,000 | Do not enter; reject signal or filter market out of universe |
| 2 | Order size would exceed 1% of liquidity | Reject trade or reduce size to cap before sending to Executor |
| 3 | Estimated impact exactly 0.5% | Reject (spec says "reject where estimated impact > 0.5%"; interpret as >= 0.5% or > 0.5% per product decision — recommend > 0.5% for clarity) |
| 4 | Fewer than 50 trades in rolling window | Use available trades for average; do not trigger increase until 50 trades if desired, or define minimum sample (e.g. 20) for alert |
| 5 | Multiple markets with different liquidity | Apply per-market config; thin market gets stricter caps/thresholds |
| 6 | Mid price or book unavailable | Treat as zero liquidity; do not enter |

## 7. Acceptance Criteria

- **AC-01:** Given a market with $4,000 available liquidity within 2% of mid, when the system evaluates entry, then the market is not eligible for trading.
- **AC-02:** Given a market with $10,000 available liquidity and a proposed position of $150, when the system checks the cap, then the trade is allowed (1% = $100; $150 > $100 so either reject or cap at $100 — FR-02 says "capped at 1%", so position size must be reduced to $100).
- **AC-03:** Given a rolling 50-trade window with average slippage 1.2%, when the window is evaluated, then minimum liquidity threshold is increased by 25% (e.g. $5,000 → $6,250) and an alert is raised.
- **AC-04:** Given order book depth implying 0.6% price impact for the proposed size, when the system estimates impact before trade, then the trade is rejected.
- **AC-05:** Given a thinner market (e.g. lower historical liquidity), when per-market config is applied, then stricter min_liquidity_usd or lower position_cap_pct is used for that market.

## 8. Test Plan

### Unit Tests

- [ ] available_liquidity_usd computed correctly from book within 2% of mid
- [ ] Position cap: size reduced to min(requested_size, 0.01 * available_liquidity)
- [ ] Impact estimation: mock book → impact_pct; reject when > 0.5%
- [ ] Rolling slippage: 50 trades with given slippages → average; trigger when > 1%

### Integration Tests

- [ ] Strategy + liquidity filter: only signals for markets passing liquidity checks reach Executor
- [ ] After slippage breach, next cycle uses increased min_liquidity_usd for that market or globally

### E2E Tests

- [ ] Backtest with liquidity constraints: no trades in markets below threshold; position sizes respect cap; impact rejections logged

### Manual / Exploratory

- [ ] Verify 2% band and liquidity definition against Polymarket CLOB structure

## 9. Spec Mapping

| Spec | Relationship | Details |
|------|-------------|---------|
| STRAT-002: Strategy Signal Contract and Playbook | Depends on | Strategy layer consumes liquidity result to set expected_fill_prob and order_intent; Executor respects liquidity rejections |
| STRAT-003: Edge Model and Economics | Shares data | impact_bps and slippage_bps in cost model; max impact 0.5% and slippage monitoring align with this spec |
| STRAT-001: Alpha Hypotheses and Validation | Shares data | Validation outcomes depend on fill rates and liquidity regime |
| Architecture PRD §4 Feature 4 (Executor) | Depends on | Executor must not place orders that violate liquidity or impact rules; receives allowed size/eligibility from strategy or risk layer |
| Architecture SPEC-001 (Data Pipeline) | Shares data | Book depth and mid price source for liquidity and impact calculation |

## 10. Open Questions

| # | Question | Owner | Status |
|---|----------|-------|--------|
| 1 | Reject when impact >= 0.5% vs strictly > 0.5% | Product | Open |
| 2 | Rolling window: trigger 25% increase only after full 50 trades or allow smaller sample (e.g. 20)? | Strategy | Open |
| 3 | Definition of "available liquidity" (L2 sum, L3, etc.) and 2% band (of mid in price or in probability for binaries?) | Engineering | Open |
