# PolyScalper AI — Strategy PRD

**Purpose:** What we trade, why, at what cost, and what the signal contract is.  
**Companion:** [DOC-002 Architecture PRD](./DOC-002-PolyScalper_Architecture_PRD.md) = how the system is built and operated.

**Use for spec writing:** Pull this doc when writing specs for: alpha hypotheses validation, Strategy Signal Contract, PA/Wyckoff playbook, cost/fee/spread/fill model, CLOB replay backtester, liquidity rules, or any component that computes `expected_edge_bps` / `expected_cost_bps` / `expected_fill_prob`. For Executor or pipeline integration points, cite Architecture PRD (e.g. §4 Feature 4, §9 Appendix).

---

Version 2.0 · February 2026 · CONFIDENTIAL — For Development Use

---

## 1. Alpha Hypotheses (PA/Wyckoff Scalping)

This section defines the specific mispricings (“alpha hypotheses”) the MVP will test. The goal is to keep scope tight by limiting the system to a small set of explicit, testable edges aligned with strict price-action (PA) and Wyckoff-style scalping.

Hypotheses must be expressed in a way that can be:

- detected deterministically (pattern rules + measurable features)
- validated via backtesting and paper trading
- linked to execution reality (fill probability and cost)

**Candidate hypotheses (MVP targets):**

1) **Odds-lag / microstructure mismatch**
   - Claim: On ultra-short horizons, Polymarket CLOB best-bid/best-ask (and implied probability) can lag the underlying spot move and orderbook pressure.
   - Test: Measure short-horizon prediction of next 1–5 minute move conditional on rapid spot move + CLOB book imbalance + recent trade aggressor flow.

2) **Liquidity sweep → mean-reversion (Wyckoff “spring / upthrust”)**
   - Claim: Thin books and clustered stops around visible levels cause brief overshoots (“sweeps”) that revert quickly; binaries price the overshoot too strongly.
   - Test: Define sweep/reclaim pattern; evaluate post-sweep reversion probability vs. baseline, net of execution cost.

3) **Break-of-structure + retest continuation (Wyckoff “SOS/SOW” style)**
   - Claim: Clean breaks with retest on 1m/5m (with volume/volatility filters) produce short continuation windows where the binary book underprices follow-through.
   - Test: Conditional win rate and EV for continuation entries; compare maker vs. taker policy outcomes.

**Non-goals:** If a hypothesis cannot be validated net of expected fill cost/slippage (Section 3), it should be dropped rather than “fixed” by adding complexity.

---

## 2. Strategy Layer Interface + Playbook (Deterministic PA/Wyckoff)

The strategy layer translates raw market data into deterministic, testable signals. It is intentionally separated from:

- **execution** (order creation, signing, placement, cancellation, monitoring) — see Architecture PRD §4 Feature 4
- **learning** (weight/parameter updates within bounded constraints) — see Architecture PRD §4 Feature 6

### 2.1 Strategy Signal Contract (Interface)

All strategies (TA, PA/Wyckoff patterns, narrative, etc.) must emit a normalized signal object with the following fields:

| Field | Type | Description |
| --- | --- | --- |
| `direction` | {YES, NO} | Long/short on the implied market direction |
| `probability` | 0.0 → 1.0 | Predicted win probability for the trade thesis |
| `confidence` | 0.0 → 1.0 | Confidence in the probability estimate (calibration/robustness) |
| `expected_edge_bps` | number | Expected edge in basis points before costs |
| `expected_cost_bps` | number | Expected total cost (spread/fees/slippage/impact) given market conditions and maker/taker policy |
| `expected_fill_prob` | 0.0 → 1.0 | Probability of fill within the allowed time window (critical for maker/limit orders) |
| `time_horizon_sec` | number | Intended holding horizon / resolution window |
| `invalidations` | rules | Deterministic invalidation rules (price/time/volatility conditions that negate the setup) |
| `order_intent` | MAKER_LIMIT \| TAKER_MARKET \| TAKER_LIMIT | Optional limit price guidance |
| `tags` | string[] | Pattern identifiers (e.g. `wyckoff_spring`, `bos_retest`) for auditability |

**Executor consumption rule (Architecture PRD §4 Feature 4):** The Executor must not place orders unless `expected_edge_bps - expected_cost_bps` is positive and exceeds a configurable minimum buffer.

### 2.2 PA/Wyckoff Playbook (MVP)

The MVP playbook codifies 2–3 patterns with strict, deterministic rules and explicit expected fill/cost outputs:

1) **Wyckoff Spring (sweep + reclaim)**
   - Setup: Price sweeps below a recent swing low/support by a configurable threshold (e.g. ATR-based), then reclaims within N bars.
   - Confirmation: Volume/volatility spike, plus orderbook imbalance shifting in favor of reversal.
   - Output: Bullish/YES bias, with `invalidations` = loss of reclaim level or time expiry.

2) **Upthrust (sweep + reject)**
   - Setup: Price pushes above a recent swing high/resistance and fails, reclaiming below within N bars.
   - Confirmation: Absorption signals in the book / reduced follow-through.
   - Output: Bearish/NO bias with explicit invalidation rules.

3) **Break-of-Structure + Retest (continuation)**
   - Setup: Clean break above/below structure with retest holding, filtered by volatility regime.
   - Confirmation: Retest holds on 1m/5m with supportive orderflow.
   - Output: Continuation bias with timeboxed validity and “no fill → no chase” rule.

**For each playbook entry, the system must compute and log:**

- signal inputs/features (what was measured)
- probability/confidence
- expected cost + expected fill probability (maker vs. taker)
- realized cost/fill after execution (for learning calibration)

---

## 3. Edge Model and Economics

This section is the quantitative foundation. The system is only viable if the expected value per trade is positive after all costs.

### 3.1 Cost Structure per Trade (Market-Condition Driven)

Constant cost assumptions are not sufficient for strict scalping. The system must model expected cost as a function of market conditions and execution policy (maker vs. taker).

**Required runtime cost model outputs (per market, per decision cycle):**

- `spread_bps`: current CLOB spread in bps (best ask vs best bid)
- `fee_bps`: platform + maker/taker fees in bps (policy-dependent; refresh periodically)
- `slippage_bps`: expected slippage given order type and size vs depth
- `impact_bps`: expected market impact (especially in thin books)
- `gas_usd`: estimated gas cost for the lifecycle (place/cancel/settle as applicable)
- `expected_cost_bps`: total expected cost (bps) for the proposed order intent

| Cost Component | How it is modeled (runtime) | Notes |
| --- | --- | --- |
| Spread | Compute from CLOB top-of-book (`best_ask`, `best_bid`) | Taker typically pays spread; maker depends on fill probability and adverse selection |
| Fees (platform + maker/taker) | Load from config/endpoint and apply per policy | Refresh daily/weekly; enforce periodic review logic |
| Slippage | Estimate from order size vs book depth (L2/L3) | Tied to continuous orderbook recording/replay (Architecture PRD §4 Feature 6) |
| Market impact | Estimate from liquidity + historical slippage | Reject trades exceeding configured impact bound |
| Gas | Estimate gas in USD and convert to bps vs position size | Treat conservatively for MVP |
| Total expected cost | `expected_cost_bps = spread_bps + fee_bps + slippage_bps + impact_bps + gas_bps` | Executor must log expected vs realized cost for calibration |

### 3.2 Expected Value Model

EV must be computed using the dynamic cost model in §3.1, not a constant “3–4% cost drag”.

- Position size per trade: e.g. $30 at 0.3% of $10,000.
- Let `p` = predicted win probability and `c_bps` = expected_cost_bps from §3.1.
- The system must validate: strategy-layer output satisfies `p > p_break-even(c_bps)`.

**Implementation guidance:**

- Report EV as a distribution across market condition buckets (tight vs wide spread, high vs low liquidity, maker vs taker).
- Make maker/taker policy explicit in EV reporting: maker can reduce explicit spread cost but introduces non-fill risk and adverse selection.

Monte Carlo simulation (Architecture PRD §4 Feature 6) must model: variable win rates (50–58%), position sizing, fee structures, drawdown sequences, bankroll depletion, and black swan events. Parameterize simulations to actual deployment capital.

### 3.3 LLM Cost Model

| Task | Model Tier | Cost/Call | Frequency | Amortized/Trade |
| --- | --- | --- | --- | --- |
| TA signal generation | Local (pandas/TA-Lib) | $0.00 | Every trade | $0.000 |
| Narrative analysis | Haiku-tier via OpenRouter | ~$0.02 | 1 per 10 trades | $0.002 |
| Complex reasoning | Opus-tier via OpenRouter | ~$0.10 | 1 per 20 trades | $0.005 |
| Risk assessment | Local rule-based | $0.00 | Every trade | $0.000 |

Target: &lt; $0.005 average LLM + API cost per trade. Guardrail: configurable daily LLM spend cap (e.g. $1/day).

### 3.4 Break-Even Analysis

The system MUST NOT go live until backtesting and paper trading demonstrate a win rate consistently above the break-even threshold (estimated 53–54%) over a minimum of 500 simulated trades. Monte Carlo must show positive expected value at the 95th percentile confidence interval.

Personal net-profit note: Optionally include estimated taxes (e.g. capital gains) for net profitability after all costs.

---

## 4. Liquidity Specification

The bot must be liquidity-aware to prevent self-defeating trades where its own orders move the market.

- **Minimum market liquidity:** Only enter markets with &gt; $5,000 in available liquidity within 2% of mid price.
- **Position cap relative to liquidity:** Position size capped at 1% of available liquidity to limit market impact.
- **Slippage monitoring:** Track expected vs. actual fill price per trade. If average slippage exceeds 1% over a rolling 50-trade window, increase minimum liquidity threshold by 25% and alert.
- **Market impact estimation:** Before each trade, estimate price impact from order book depth. Reject trades where estimated impact &gt; 0.5%.
- **Dynamic liquidity adjustments:** Liquidity thresholds and position caps adjustable per asset/market based on observed liquidity and slippage (stricter for thinner markets).

---

## 5. Success Metrics (Edge-Dependent)

Targets that depend on the Edge Model above. For system uptime, community, and reliability metrics see Architecture PRD.

| Metric | Target | Measurement Period |
| --- | --- | --- |
| Win rate | &gt; break-even rate per Edge Model (§3) | 1,000+ trades |
| Profitability | Net positive after all costs | First 30 days live |
| Cost per trade | &lt; $0.005 average (LLM + gas) | Rolling 7-day average |
| Learning improvement | +2% win rate over baseline via meta-learner | After 500+ trades |
| Reliability (personal) | Zero unrecoverable errors in 100 simulated trades | Pre-live gate |

---

END OF STRATEGY PRD
