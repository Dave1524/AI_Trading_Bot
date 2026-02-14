# PA & Scalping Master Checklist — Gap Analysis & Strategy Spec Updates

> **Status:** Deliverable
> **Date:** 2026-02-14
> **Purpose:** Hardening Strategy_Specs against Price Action & Scalping principles for autonomous, deterministic, codeable trading

---

## 1. Executive Summary

1. **Market state gating is missing** — No entry without explicit Range/Trend/Volatility Expansion/Compression classification; add `market_state` and gating rule: `market_state == undefined → NO TRADE`.
2. **Range definition is vague** — Add formal range spec: min bars N, ATR compression threshold, boundary tolerance, touch count; mid-range trades invalid by default.
3. **Failed-breakout preference is implicit** — Wyckoff Spring/Upthrust are failed-breakout setups; formalize codeable definition (break → reject → return within k bars) and add breakout-skepticism rule.
4. **Volume role is underspecified** — Volume must be confirmatory only; add rule: low-volume breakout → reduce confidence.
5. **Candle-behavior rules are absent** — Add wick/body ratios, close-location rules, absorption proxy.
6. **Setup registry needed** — Formal setup_id registry; 3–5 setups max; meta-learner reweights only.
7. **Time-in-trade invalidation missing** — Add: `if time_in_trade > T AND PnL ≤ 0 → exit`.
8. **Daily trade cap and no-trade rules incomplete** — Add daily_trade_cap, min_confidence_threshold, cooldown; document "no-trade is a trade."
9. **Journal/setup_id tagging** — Mandatory setup_id in every signal and trade log; reason codes for all exits.
10. **Backtest realism** — Explicit walk-forward and out-of-sample requirements; resolution-only backtests insufficient.

---

## 2. Coverage Matrix

| Principle | Covered? | Evidence | Gap / Risk | Required Change |
|-----------|----------|----------|------------|-----------------|
| **P1** Market context leading | No | STRAT-002 mentions "volatility regime filter"; no gating | Entries without market-state; discretionary | STRAT-001, STRAT-002: Add market_state enum; gating rule |
| **P2** Range-based thinking | Partial | Wyckoff sweep at swing low/high | No formal range definition; mid-range not invalid | STRAT-002: Add formal range spec; mid-range invalid default |
| **P3** Fake moves > clean breakouts | Partial | Spring/Upthrust = failed breakouts | No codeable failed-breakout def; BOS favored | STRAT-002: Failed-breakout def; breakout skepticism |
| **P4** Volume confirms, never triggers | Partial | "Volume/volatility spike" as confirmation | Volume can implicitly trigger; no low-vol rule | STRAT-002: Volume = confidence modifier only; low-vol reduces confidence |
| **P5** Simple candle behavior | No | None | No wick/body, close-location, absorption proxy | STRAT-002: Add wick/body ratios, close rules, absorption proxy |
| **P6** Few setups, repeated | Partial | 3 setups; tags exist | No setup_id registry; meta-learner scope unclear | STRAT-002: Setup registry; 3–5 max; meta reweight only |
| **P7** Trade management | Partial | 0.5% cap; invalidations mentioned | No "no averaging down"; invalidation schema TBD | STRAT-002, STRAT-003: No averaging; explicit invalidation schema |
| **P8** Small consistent wins | No | None | No target R range; no TP logic tied to range | STRAT-002, STRAT-003: Target R 0.2–0.6; TP/range logic |
| **P9** Time is risk factor | Partial | "Time expiry" in invalidations | No explicit time_in_trade + PnL exit rule | STRAT-002: Add time-based exit rule |
| **P10** No-trade is a trade | Partial | Confidence 0.58; cooldown in Risk | No daily trade cap in strategy layer | STRAT-002, STRAT-005: daily_trade_cap; cooldown documented |
| **P11** Psychology → rules | Yes | STRAT-003, SPEC-003: daily loss, drawdown, cooldown | — | Minor: Ensure all in strategy docs |
| **P12** Journal = feedback loop | Partial | Tags; trade log | setup_id mandatory; reason codes for all exits | STRAT-002, STRAT-005: Mandatory setup_id; exit reason codes |
| **R1** Execution awareness | Partial | STRAT-003/004: spread, depth, impact, fill_prob | Depth/imbalance as explicit features unclear | STRAT-003: Explicit depth, imbalance in cost model |
| **R2** Backtest realism | Partial | SPEC-006: CLOB replay, orderbook recording | Walk-forward + OOS not in strategy specs | STRAT-005: Add walk-forward, OOS requirements |
| **R3** Probabilistic outputs | Partial | probability, confidence, expected_edge_bps | p(up), p(down), EV after costs explicit | STRAT-002: Explicit EV_after_costs; p(up)/p(down) |
| **R4** Latency/staleness | Partial | 30s data staleness | Staleness at submit; replace/cancel logic | STRAT-002, Executor: Submit-time staleness; cancel logic |
| **R5** Consistency checks | Partial | Various | Trade freq, timeframes, fees cross-check | New section: Consistency matrix |

---

## 3. Strategy Spec Updates

### STRAT-001: Alpha Hypotheses and Validation

**What is wrong or missing:**
- No market-state requirement; hypotheses can fire without context.
- No link to setup registry or setup_id.
- Tie-breaking when multiple hypotheses fire is open; needs deterministic resolution.

**Exact spec text to ADD:**

```markdown
### 3.1 Market State Gating (NEW)

| ID | Requirement | Priority | Notes |
|----|-------------|----------|-------|
| FR-M1 | Each hypothesis SHALL be evaluated ONLY when market_state is defined | Must | Gating: if market_state == undefined → hypothesis inactive, NO TRADE |
| FR-M2 | market_state SHALL be one of: RANGE, TREND_UP, TREND_DOWN, VOLATILITY_EXPANSION, VOLATILITY_COMPRESSION | Must | Deterministic; source: range detector + ATR regime |
| FR-M3 | Market state classification SHALL be computed before hypothesis evaluation; stale or missing state SHALL block all signals | Must | |

### 3.2 Setup Registry (NEW)

| ID | Requirement | Priority | Notes |
|----|-------------|----------|-------|
| FR-S1 | System SHALL maintain a setup registry with setup_id for each named setup; MVP setup_ids: wyckoff_spring, upthrust, bos_retest | Must | Max 5 setups; meta-learner may reweight only |
| FR-S2 | Every signal and validation record SHALL include setup_id; no signal without setup_id | Must | Links to STRAT-002 tags |
```

**Rationale:** P1 and P6 require market-state gating and explicit setup registry. Without these, discretionary logic and unconstrained setup proliferation remain.

**Acceptance criteria:**
- AC-M1: Given market_state undefined, when hypothesis evaluator runs, then no hypothesis activates and no signal is emitted.
- AC-S1: Given a signal, when validated, then setup_id is present and in registry.

---

### STRAT-002: Strategy Signal Contract and Playbook

**What is wrong or missing:**
- No market_state in signal contract.
- No formal range definition; no mid-range invalidation.
- No codeable failed-breakout definition.
- Volume role not "confirmatory only."
- No wick/body, close-location, absorption proxy.
- No time-in-trade exit rule.
- No daily trade cap.
- Invalidation schema vague.
- No target R or TP/range logic.

**Exact spec text to ADD or MODIFY:**

```markdown
### 2.1 Strategy Signal Contract — REQUIRED FIELDS (ADD/EXTEND)

| Field | Type | Description |
|-------|------|-------------|
| market_state | enum | RANGE \| TREND_UP \| TREND_DOWN \| VOLATILITY_EXPANSION \| VOLATILITY_COMPRESSION; REQUIRED; if missing → signal invalid |
| setup_id | string | From setup registry; REQUIRED; e.g. wyckoff_spring, upthrust, bos_retest |
| p_up | float [0,1] | P(move up / YES); p_down = 1 - p_up |
| ev_after_costs_bps | number | expected_edge_bps - expected_cost_bps; MUST be > min_buffer for Executor to place |
| ... | ... | (retain existing: direction, probability, confidence, expected_edge_bps, expected_cost_bps, expected_fill_prob, time_horizon_sec, invalidations, order_intent, tags) |

### 2.2 Gating Rules (NEW)

- G1: if market_state == undefined → NO TRADE; do not emit signal to Executor.
- G2: if confidence < min_confidence_threshold (default 0.58) → NO TRADE.
- G3: if ev_after_costs_bps <= min_edge_buffer_bps → NO TRADE.
- G4: if daily_trades_today >= daily_trade_cap (default 50) → NO TRADE.
- G5: if in cooldown (e.g. loss-streak) → NO TRADE.

### 2.3 Formal Range Definition (NEW)

| Parameter | Default | Description |
|-----------|---------|-------------|
| range_min_bars | 5 | Minimum bars to establish range |
| range_atr_compression_threshold | 0.7 | ATR(14) / ATR(50) < this → compression |
| range_boundary_tolerance_pct | 0.002 | Price within 0.2% of boundary = at boundary |
| range_min_touch_count | 2 | Min touches of each boundary to confirm range |

- Mid-range trades: price not within boundary_tolerance of support or resistance → INVALID by default (no setup fires).

### 2.4 Failed-Breakout Definition (NEW)

- Failed breakout: price breaks beyond boundary by > breakout_threshold (e.g. 0.5×ATR) → rejects (returns inside range) within k_bars (default 3).
- Breakout skepticism: clean breakouts (no rejection) reduce confidence by breakout_skepticism_factor (default 0.8).

### 2.5 Volume Rules (NEW)

- Volume SHALL be used only as confidence modifier; volume MUST NOT be a primary entry trigger.
- Low-volume breakout: if volume < volume_ma_multiplier × MA(volume, N) at breakout → confidence *= low_volume_penalty (default 0.7).

### 2.6 Candle Behavior (NEW)

- Rejection: upper_wick_ratio = upper_wick / body; lower_wick_ratio = lower_wick / body; rejection_candle = (upper_wick_ratio > 2 OR lower_wick_ratio > 2).
- Close location: close_pct = (close - low) / (high - low); bullish_rejection: close_pct < 0.3 and lower_wick_ratio > 2.
- Absorption proxy: volume spike + price holds (range overlap < tolerance over N bars).

### 2.7 Time-Based Invalidation (NEW)

- Every setup SHALL include: if time_in_trade_sec > max_hold_sec AND unrealized_pnl_bps <= 0 → EXIT (invalidation).
- max_hold_sec SHALL be set per setup (e.g. 300 for 5m resolution).

### 2.8 Trade Management (NEW)

- No averaging down: system SHALL NOT add to losing positions.
- max_risk_per_trade_r: configurable (e.g. 0.5R = 0.5% of capital at 1:1 risk).

### 2.9 Invalidation Schema (REPLACE vague "rules")

Invalidations SHALL be structured:
```json
{
  "price_below": number | null,
  "price_above": number | null,
  "time_expiry_sec": number,
  "time_in_trade_exit_sec": number,
  "volatility_exceeds_atr_mult": number | null
}
```
All fields optional; at least one required per setup.
```

**Rationale:** Converts discretionary language into thresholds and rules. Every concept becomes codeable and testable.

**Acceptance criteria:**
- AC-G1: Given market_state undefined, signal not emitted.
- AC-R1: Given price in mid-range, no Wyckoff/BOS setup fires.
- AC-V1: Given low-volume breakout, confidence reduced by configured factor.
- AC-T1: Given time_in_trade > max_hold and PnL ≤ 0, invalidation triggers exit.

---

### STRAT-003: Edge Model and Economics

**What is wrong or missing:**
- Constant fee assumption risk; conditional cost model mostly present but depth/imbalance as explicit inputs unclear.
- No explicit "no averaging down" in economics.
- Target R range (0.2–0.6) not specified.

**Exact spec text to ADD:**

```markdown
### 3.1 Cost Model Inputs (EXTEND)

- Cost model SHALL accept: book_depth_bps, book_imbalance (bid_volume / (bid_volume + ask_volume)), order_size, order_intent.
- spread_bps, slippage_bps, impact_bps SHALL be functions of these; NO constant cost assumptions for scalping.

### 3.2 Target R and TP Logic (NEW)

| Parameter | Default | Description |
|-----------|---------|-------------|
| target_r_min | 0.2 | Minimum target R (e.g. 0.2R) |
| target_r_max | 0.6 | Maximum target R for mean-reversion setups |
| tp_tied_to_range | bool | If true, TP = range_boundary or ATR multiple; not open-ended |

- Small consistent wins: prefer target_r in [0.2, 0.6] for range/mean-reversion setups.
```

**Rationale:** R1 and P8 require conditional cost model and explicit target R. Removes "fantasy backtest" risk.

**Acceptance criteria:**
- AC-C1: Cost model uses book_depth and book_imbalance; output varies with inputs.
- AC-R2: Strategy outputs target_r in [0.2, 0.6] for applicable setups.

---

### STRAT-004: Liquidity Specification

**What is wrong or missing:**
- Already strong. Add: depth and imbalance as explicit fields for cost model (align with STRAT-003).

**Exact spec text to ADD:**

```markdown
### 5.1 LiquiditySnapshot (EXTEND)

| Field | Type | Description |
|-------|------|-------------|
| ... | ... | (existing) |
| depth_bps | number | Aggregate depth in bps from mid; for cost model |
| imbalance | float [0,1] | bid_volume / (bid_volume + ask_volume); for fill/cost model |
```

**Rationale:** R1 requires depth and imbalance as explicit features for execution awareness.

---

### STRAT-005: Success Metrics

**What is wrong or missing:**
- No daily trade cap metric.
- No walk-forward or out-of-sample backtest requirements.
- setup_id and exit reason codes in trade log not mandatory.

**Exact spec text to ADD:**

```markdown
### 3.1 Additional Metrics (NEW)

| ID | Requirement | Priority | Notes |
|----|-------------|----------|-------|
| FR-07 | daily_trade_cap SHALL be enforced and logged; metric: daily_trades_count vs cap | Must | |
| FR-08 | Trade log SHALL include setup_id and exit_reason_code for every trade | Must | exit_reason: filled_tp, filled_sl, time_stop, invalidation, manual, error |

### 7.1 Backtest Validation Requirements (NEW)

- Walk-forward: backtest SHALL use rolling train window (e.g. 4 weeks) and test window (e.g. 1 week); no overlap.
- Out-of-sample: final 20% of available data SHALL be held out; no strategy tuning on OOS.
- Resolution-only backtests are INSUFFICIENT; CLOB replay or orderbook-based fill simulation required for go-live.
```

**Rationale:** P12 and R2 require journal completeness and realistic backtest validation.

---

## 4. Final Strategy Signal Contract (Authoritative)

All setups MUST emit a signal conforming to this contract. Executor SHALL reject signals missing required fields.

```yaml
StrategySignal:
  required:
    market_state: RANGE | TREND_UP | TREND_DOWN | VOLATILITY_EXPANSION | VOLATILITY_COMPRESSION
    setup_id: string  # from registry: wyckoff_spring | upthrust | bos_retest
    direction: YES | NO
    probability: float [0, 1]   # P(win)
    confidence: float [0, 1]
    expected_edge_bps: number
    expected_cost_bps: number
    ev_after_costs_bps: number  # expected_edge_bps - expected_cost_bps
    expected_fill_prob: float [0, 1]
    time_horizon_sec: number
    invalidations: InvalidationRules  # structured schema
    order_intent: MAKER_LIMIT | TAKER_MARKET | TAKER_LIMIT
    tags: string[]  # includes setup_id

  invalidation_rules:
    price_below: number | null
    price_above: number | null
    time_expiry_sec: number
    time_in_trade_exit_sec: number  # if time_in_trade > this AND pnl <= 0 -> exit
    volatility_exceeds_atr_mult: number | null

  gating (Executor enforces):
    - market_state != undefined
    - confidence >= min_confidence_threshold (default 0.58)
    - ev_after_costs_bps > min_edge_buffer_bps
    - daily_trades_today < daily_trade_cap (default 50)
    - not in cooldown

  execution_assumptions:
    - Staleness check at submit time: if signal age > max_signal_age_sec, cancel or replace
    - No averaging down
```

---

## 5. Backtest & Validation Requirements

| Requirement | Description | Gate |
|-------------|-------------|------|
| CLOB replay or orderbook fill sim | Resolution-only backtests insufficient | Must pass before live |
| Walk-forward | Rolling train/test; no overlap | Required |
| Out-of-sample | 20% held out; no tuning on OOS | Required |
| 500+ simulated trades | Per STRAT-003 | Go-live |
| Monte Carlo 95th %ile EV > 0 | Per STRAT-003 | Go-live |
| Zero unrecoverable errors in 100 trades | Per STRAT-005 | Go-live |

---

## 6. Kill Switches & Operational Safety

| Kill Switch | Trigger | Action |
|-------------|---------|--------|
| Market state undefined | market_state == undefined | No new trades |
| Daily loss cap | daily_loss >= 3% | Halt new trades |
| Drawdown circuit breaker | 24h rolling loss > 5% | Safe mode |
| Loss-streak cooldown | 5 consecutive losses in 15 min | Pause 15 min |
| Daily trade cap | daily_trades >= cap | No new trades |
| Stale data | Last price update > 30s | Halt trading |
| LLM spend cap | Daily LLM spend >= cap | Block LLM; rule-based only |
| Learning divergence | Win rate drop / weight drift | Freeze learning; revert weights |

---

## 7. Open Questions (Max 7)

| # | Question | Owner |
|---|----------|-------|
| 1 | Exact p_break_even formula for Polymarket binary payoff | Quant |
| 2 | Gas lifecycle USD estimate source | Engineering |
| 3 | market_state classification: range detector algorithm (swing high/low, ATR) | Strategy |
| 4 | k_bars for failed-breakout definition: 3 vs 5 | Strategy |
| 5 | daily_trade_cap default: 50 vs 30 vs configurable | Product |
| 6 | Walk-forward window sizes (4w train / 1w test vs other) | Quant |
| 7 | "Unrecoverable error" definition for pre-live gate | Engineering |

---

## 8. Consistency Check (Trade Frequency, Timeframes, Fees)

| Parameter | Value | Source |
|-----------|-------|--------|
| Timeframes | 1m, 5m | Strategy PRD, Architecture |
| Max trades/day | 288 (1 per 5-min) or 50 (daily cap) | NFR; daily_trade_cap |
| Position size | 0.3–0.5% capital | STRAT-003, SPEC-003 |
| Fee model | Dynamic (maker/taker, config) | STRAT-003 |
| Break-even win rate | 53–54% | STRAT-003 |

**Note:** daily_trade_cap (50) overrides theoretical 288; ensures strategy does not over-trade. No contradiction if both documented.
