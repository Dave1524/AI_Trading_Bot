# STRAT-002: Strategy Signal Contract and PA/Wyckoff Playbook

> **Status:** Draft
> **Author:** Spec Writer (from Strategy PRD)
> **Date:** 2026-02-14
> **PRD Reference:** [PolyScalper Strategy PRD](../Docs/PolyScalper_Strategy_PRD.md) §2

---

## 1. Context & Goal

The strategy layer translates raw market data into deterministic, testable signals. It is separate from execution (Architecture PRD §4 Feature 4) and learning (Architecture PRD §4 Feature 6). This spec defines the normalized signal contract all strategies must emit and the MVP PA/Wyckoff playbook (2–3 patterns) with strict, deterministic rules and explicit expected fill/cost outputs. The Executor consumes these signals and must not place orders unless edge minus cost exceeds a configurable minimum buffer.

## 2. Scope

### In Scope

- Strategy Signal Contract: field names, types, semantics (direction, probability, confidence, expected_edge_bps, expected_cost_bps, expected_fill_prob, time_horizon_sec, invalidations, order_intent, tags)
- Executor consumption rule: do not place unless `expected_edge_bps - expected_cost_bps` > configurable minimum buffer
- MVP playbook: Wyckoff Spring, Upthrust, Break-of-Structure + Retest — setup, confirmation, output (bias + invalidations)
- Per-playbook logging: signal inputs/features, probability/confidence, expected cost + expected fill probability (maker vs taker), realized cost/fill after execution

### Out of Scope

- Order creation, signing, placement, cancellation, monitoring — Architecture PRD §4 Feature 4
- Weight/parameter updates (meta-learner) — Architecture PRD §4 Feature 6
- How expected_cost_bps and expected_fill_prob are computed — STRAT-003, STRAT-004
- Alpha hypothesis definitions and validation — STRAT-001

## 3. Functional Requirements

| ID | Requirement | Priority | Notes |
|----|-------------|----------|-------|
| FR-01 | All strategies SHALL emit a normalized signal object with the fields defined in §2.1 of the Strategy PRD | Must | Table: direction, probability, confidence, expected_edge_bps, expected_cost_bps, expected_fill_prob, time_horizon_sec, invalidations, order_intent, tags |
| FR-02 | `direction` SHALL be one of {YES, NO} (long/short on implied market direction) | Must | |
| FR-03 | `probability` SHALL be in [0.0, 1.0]; `confidence` SHALL be in [0.0, 1.0] | Must | |
| FR-04 | `expected_edge_bps` and `expected_cost_bps` SHALL be numbers (basis points); Executor SHALL not place orders unless `expected_edge_bps - expected_cost_bps` > configurable minimum buffer | Must | Architecture PRD §4 Feature 4 |
| FR-05 | `expected_fill_prob` SHALL be in [0.0, 1.0]; required for maker/limit order viability | Must | |
| FR-06 | `invalidations` SHALL be deterministic rules (price/time/volatility conditions that negate the setup) | Must | |
| FR-07 | `order_intent` SHALL be one of MAKER_LIMIT, TAKER_MARKET, TAKER_LIMIT (optional limit price guidance) | Must | |
| FR-08 | `tags` SHALL be string[] pattern identifiers (e.g. wyckoff_spring, bos_retest) for auditability | Must | |
| FR-09 | MVP playbook SHALL implement Wyckoff Spring (sweep + reclaim): setup (sweep below swing low by ATR-based threshold, reclaim within N bars), confirmation (volume/volatility spike, orderbook imbalance), output (bullish/YES, invalidations = loss of reclaim level or time expiry) | Must | §2.2 (1) |
| FR-10 | MVP playbook SHALL implement Upthrust (sweep + reject): setup (push above swing high, fail, reclaim below within N bars), confirmation (absorption in book), output (bearish/NO with explicit invalidation rules) | Must | §2.2 (2) |
| FR-11 | MVP playbook SHALL implement Break-of-Structure + Retest: setup (clean break with retest holding, volatility regime filter), confirmation (retest holds 1m/5m, supportive orderflow), output (continuation bias, timeboxed validity, "no fill → no chase") | Must | §2.2 (3) |
| FR-12 | For each playbook entry the system SHALL compute and log: signal inputs/features, probability/confidence, expected cost + expected fill probability (maker vs taker), and after execution: realized cost/fill | Must | §2.2 last paragraph |
| FR-13 | Signal SHALL include market_state and setup_id; if market_state undefined → do not emit | Must | PA-Scalping P1 |
| FR-14 | Signal SHALL include ev_after_costs_bps = expected_edge_bps - expected_cost_bps | Must | Executor gating |
| FR-15 | Invalidations SHALL use structured InvalidationRules schema including time_in_trade_exit_sec | Must | PA-Scalping P9 |
| FR-16 | System SHALL enforce daily_trade_cap; no signal if daily_trades_today >= cap | Must | PA-Scalping P10 |
| FR-17 | Volume SHALL be confirmatory only; low-volume breakout SHALL reduce confidence | Must | PA-Scalping P4 |
| FR-18 | System SHALL NOT add to losing positions (no averaging down) | Must | PA-Scalping P7 |
| FR-19 | When multiple patterns fire for same market, emit single signal: highest confidence wins; if tie, use configurable setup_priority_order | Must | Deterministic tie-break |

## 4. Non-Functional Requirements

| ID | Requirement | Target | Notes |
|----|-------------|--------|-------|
| NFR-01 | Determinism | Same market data + config → same signal output | Required for backtest reproducibility |
| NFR-02 | Latency | Signal computation within decision cycle budget (see Architecture PRD for pipeline timing) | |

## 5. Data Model & Contracts

### Data Model

**StrategySignal** (normalized contract):

| Field | Type | Description |
|-------|------|-------------|
| market_state | enum | RANGE \| TREND_UP \| TREND_DOWN \| VOLATILITY_EXPANSION \| VOLATILITY_COMPRESSION; REQUIRED; if missing → signal invalid |
| setup_id | string | From setup registry; REQUIRED; e.g. wyckoff_spring, upthrust, bos_retest |
| direction | enum { YES, NO } | Long/short on implied market direction |
| probability | float [0.0, 1.0] | Predicted win probability for the trade thesis |
| confidence | float [0.0, 1.0] | Confidence in the probability estimate |
| expected_edge_bps | number | Expected edge in bps before costs |
| expected_cost_bps | number | Expected total cost (spread/fees/slippage/impact) per STRAT-003 |
| ev_after_costs_bps | number | expected_edge_bps - expected_cost_bps; MUST be > min_buffer for Executor |
| expected_fill_prob | float [0.0, 1.0] | Probability of fill within allowed time window |
| time_horizon_sec | number | Intended holding horizon / resolution window |
| invalidations | InvalidationRules | Structured schema (see §5.2); deterministic price/time/volatility |
| order_intent | enum { MAKER_LIMIT, TAKER_MARKET, TAKER_LIMIT } | Optional limit price guidance |
| tags | string[] | Pattern identifiers; MUST include setup_id |

**PlaybookEntry**: pattern_id, setup_rules, confirmation_rules, output_bias (YES/NO), invalidation_rules, time_horizon_sec, order_intent_default.

**InvalidationRules** (structured schema; at least one required per setup):
| Field | Type | Description |
|-------|------|-------------|
| price_below | number \| null | Exit if price < this |
| price_above | number \| null | Exit if price > this |
| time_expiry_sec | number | Absolute expiry from signal time |
| time_in_trade_exit_sec | number | If time_in_trade > this AND unrealized_pnl_bps ≤ 0 → EXIT |
| volatility_exceeds_atr_mult | number \| null | Exit if ATR spike exceeds threshold |

**Gating Rules** (Executor enforces; NO TRADE if any fail):
- G1: market_state != undefined
- G2: confidence >= min_confidence_threshold (default 0.58)
- G3: ev_after_costs_bps > min_edge_buffer_bps
- G4: daily_trades_today < daily_trade_cap (default 50)
- G5: not in cooldown (loss-streak, etc.)

**Formal Range Definition** (for range-based setups):
| Parameter | Default | Description |
|-----------|---------|-------------|
| range_min_bars | 5 | Minimum bars to establish range |
| range_atr_compression_threshold | 0.7 | ATR(14)/ATR(50) < this → compression |
| range_boundary_tolerance_pct | 0.002 | Price within 0.2% of boundary = at boundary |
| range_min_touch_count | 2 | Min touches of each boundary to confirm range |

- Mid-range: price not within boundary_tolerance of support/resistance → INVALID by default (no setup fires).

**Failed-Breakout Definition** (codeable):
- Failed breakout: price breaks beyond boundary by > breakout_threshold (e.g. 0.5×ATR) → rejects (returns inside range) within k_bars (default 3).
- Breakout skepticism: clean breakouts (no rejection) reduce confidence by breakout_skepticism_factor (default 0.8).

**Volume Rules**:
- Volume SHALL be used only as confidence modifier; volume MUST NOT be primary entry trigger.
- Low-volume breakout: if volume < volume_ma_multiplier × MA(volume, N) → confidence *= low_volume_penalty (default 0.7).

**Candle Behavior** (codeable proxies):
- Rejection: upper_wick_ratio = upper_wick/body; lower_wick_ratio = lower_wick/body; rejection_candle = (upper_wick_ratio > 2 OR lower_wick_ratio > 2).
- Close location: close_pct = (close - low)/(high - low); bullish_rejection: close_pct < 0.3 and lower_wick_ratio > 2.
- Absorption proxy: volume spike + price holds (range overlap < tolerance over N bars).

**Trade Management**:
- No averaging down: system SHALL NOT add to losing positions.
- max_risk_per_trade_r: configurable (e.g. 0.5R).

### API Contracts

- Strategy layer exposes a single output contract: **StrategySignal**. Consumed by Executor (Architecture PRD §4 Feature 4). No HTTP API; in-process or message/event.
- Config: minimum edge buffer (bps) for Executor to allow placement; playbook parameters (e.g. ATR multiplier, N bars, volatility regime thresholds).

### Events / Messages

- Emit signal events with full StrategySignal payload when a playbook pattern triggers. Executor subscribes; trade log (for meta-learner) records signal + realized cost/fill.

## 6. Edge Cases & Error Handling

| # | Scenario | Expected Behavior |
|---|----------|-------------------|
| 1 | Multiple patterns fire for same market | Single signal emitted; tie-break by confidence or priority order (configurable); document in open questions |
| 2 | expected_fill_prob = 0 or very low for MAKER_LIMIT | Executor may still receive; Executor policy (Architecture) should reject or downgrade to taker if fill prob too low |
| 3 | Invalidations trigger mid-hold | Executor/cancel logic (Architecture) handles; strategy layer does not re-emit opposite signal unless new setup |
| 4 | Missing required field in signal | Signal invalid; do not pass to Executor; log error |
| 5 | expected_edge_bps - expected_cost_bps <= minimum buffer | Executor must not place; strategy may still emit for logging/learning |

## 7. Acceptance Criteria

- **AC-01:** Given raw market data and playbook config, when a Wyckoff Spring setup and confirmation are satisfied, then the system emits a StrategySignal with direction=YES, tags containing wyckoff_spring, and invalidations set to loss of reclaim level or time expiry.
- **AC-02:** Given raw market data, when an Upthrust setup and confirmation are satisfied, then the system emits a StrategySignal with direction=NO and explicit invalidation rules.
- **AC-03:** Given raw market data, when a BOS+Retest setup and confirmation are satisfied, then the system emits a StrategySignal with continuation bias, time_horizon_sec set, and "no fill → no chase" reflected in order_intent or Executor contract.
- **AC-04:** Given any emitted signal, when the Executor receives it, then the signal contains all required fields and expected_edge_bps, expected_cost_bps, expected_fill_prob are present and numeric.
- **AC-05:** Given a trade that was executed, when the trade is settled or cancelled, then the system logs the realized cost and fill outcome and associates them with the original signal (for STRAT-006 / meta-learner calibration).
- **AC-06:** Given market_state undefined, signal is not emitted.
- **AC-07:** Given price in mid-range (not at boundary), no range-based setup fires.
- **AC-08:** Given time_in_trade > time_in_trade_exit_sec and unrealized_pnl_bps ≤ 0, invalidation triggers exit.

## 8. Test Plan

### Unit Tests

- [ ] Signal builder: all required fields set, types and ranges validated
- [ ] Each playbook pattern: mock OHLCV + book → expected direction and tags
- [ ] Invalidation rules: when price/time/volatility conditions hit, signal is invalidated (no longer active)

### Integration Tests

- [ ] Strategy layer → Executor: signal with edge > cost + buffer results in order intent; signal with edge <= cost + buffer results in no order
- [ ] Logging: every emitted signal and subsequent fill/cost written to trade log in agreed schema

### E2E Tests

- [ ] Backtest: playbook patterns produce signals; backtester records expected vs realized cost per STRAT-003

### Manual / Exploratory

- [ ] Visual review of pattern detection on historical charts

## 9. Spec Mapping

| Spec | Relationship | Details |
|------|-------------|---------|
| STRAT-001: Alpha Hypotheses and Validation | Depends on | Playbook patterns implement the three hypotheses; tags align with hypothesis IDs |
| STRAT-003: Edge Model and Economics | Depends on | expected_cost_bps and expected_fill_prob come from STRAT-003; break-even and EV feed Executor rule |
| STRAT-004: Liquidity Specification | Shares data | Liquidity and position caps affect order_intent and fill probability inputs |
| Architecture PRD §4 Feature 4 (Executor) | Blocks | Executor consumes this contract; must not place unless edge - cost > buffer |
| Architecture PRD §4 Feature 6 (Meta-Learner) | Shares data | Trade log stores signal + realized cost/fill for calibration |

## 10. Open Questions

| # | Question | Owner | Status |
|---|----------|-------|--------|
| 1 | Exact limit price guidance format when order_intent = MAKER_LIMIT or TAKER_LIMIT | Strategy | Open |
| 2 | Tie-breaking: when multiple patterns fire, emit single signal with highest confidence; if tie, use setup_priority_order (config: [wyckoff_spring, upthrust, bos_retest]) | Strategy | Resolved per PA-Scalping |
| 3 | Schema for "invalidations" | Engineering | Resolved: structured InvalidationRules (see §5 Data Model) |
