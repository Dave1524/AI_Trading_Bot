POLYSCALPER AI

Product Requirements Document

Open-Source AI Agent Trading Bot for Polymarket Ultra-Short-Term Markets

Version 2.0

February 2026

CONFIDENTIAL — For Development Use

## 1. Product Overview

### 1.1 Product Name

PolyScalper AI (tentative; open-source project name to be finalized, e.g., via GitHub community vote).

Note: Perform an early trademark / naming collision check before publicly branding to reduce rebranding risk.

### 1.2 Product Description

PolyScalper AI is an open-source, modular multi-agent AI system designed for automated, high-frequency trading on Polymarket’s 1-minute and 5-minute binary prediction markets (e.g., up/down binaries for cryptocurrencies like Bitcoin). The system operates autonomously 24/7, running unprompted via scheduled cycles (e.g., every 60 seconds / every 5 minutes) and event-driven triggers, focusing exclusively on small-position trades to minimize risk while compounding edges over thousands of cycles. It leverages a swarm of specialized AI agents for data ingestion, technical analysis, risk management, execution, and continuous learning.

Multi-agent autonomy details (explicit):

- Agents communicate by publishing events and sharing state via Redis (pub/sub + key/value state).
- Agents can invoke other agents asynchronously by emitting “work requests” (e.g., TA Agent publishes a `signal:ready` event that triggers the Risk Manager; Meta-Learner publishes updated weights that the Executor consumes on the next cycle).
- The system is designed to keep operating safely without user input, with monitoring/alerts for exceptions.

Key differentiators:

Open-Source Built: Hosted on GitHub under MIT/Apache 2.0 license, encouraging community contributions for agent improvements, backtests, and integrations.

Multi-Agent Architecture: Inspired by frameworks like LangGraph or CrewAI, with agents powered by LLMs via OpenRouter for model-agnostic routing (e.g., Claude for reasoning, cost-effective alternatives like Llama for lightweight tasks).

OpenRouter Integration: Central LLM router to access diverse models, optimizing for cost, speed, and reliability without vendor lock-in.

Focus on Ultra-Short Horizons: Trades only on 1-min/5-min charts, abstaining during low-confidence periods.

Risk-First Design: Enforces tiny bets (0.1–0.5% of capital), hard loss limits, and abstinence thresholds to prioritize capital preservation over aggressive gains.

Target users: Crypto traders, AI developers, DeFi enthusiasts, and Polymarket power users seeking automated scalping strategies.

Minimum local deployment guidance (personal use first):

- Recommended baseline: quad-core CPU, 8GB RAM, stable broadband connection
- Optional: always-on host (NUC / home server) or low-cost cloud VM for 24/7 operation

### 1.3 Business Objectives

Achieve a sustainable win rate above break-even (see Section 2 Edge Model for quantified targets), compounding small edges into meaningful returns.

Personal milestone (pre-open-source): Achieve a consistent +1% monthly return on initial capital in paper/live micro-deployments before promoting broad open-source adoption.

Foster an open-source community to evolve the system via pull requests for new agents or model integrations.

Minimize operational costs through efficient LLM usage via OpenRouter and local ML models.

Ensure compliance with Polymarket’s terms and regional regulations (no promotion as financial advice).

Disclaimer: This project is for personal experimentation and software engineering. It is NOT financial advice and makes no guarantees of profit.

### 1.4 Scope

In Scope (MVP): Agent swarm development, Polymarket API integration, real-time data feeds, OpenRouter LLM routing, basic backtesting, simulation mode, and deployment tools. The MVP explicitly includes basic learning loops (e.g., rolling parameter optimization / weight updates) as a critical component for compounding small edges over time.

Out of Scope: Full-fledged frontend UI (initially CLI/dashboard via Streamlit), advanced hardware optimization (e.g., GPU clusters), support for non-Polymarket markets without community extensions, coding agent swarm (deferred to post-launch), and advanced reinforcement learning (RL) approaches (deferred if they exceed MVP timelines).

### 1.5 What We Are Not Building (MVP)

To protect scope and prevent feature creep, the following are explicitly excluded from MVP:

No portfolio management across multiple strategies.

No margin or leverage.

No custody of user funds.

No guaranteed-returns claims in any documentation.

No frontend beyond CLI and basic Streamlit dashboard.

No support for markets longer than 5 minutes.

No coding agents that dynamically generate and deploy code into the live trading system.

No RL-style fine-tuning of agent prompts (replaced by simpler rolling parameter optimization).

No OpenClaw integration in MVP. 24/7 autonomy is achieved via Docker + Redis + async pipelines; new orchestration frameworks are explicitly deferred unless a clear incremental benefit is proven.

No “coding agent” behavior, but simple tool invocation is allowed when required for the learning loop (e.g., calling external data APIs, running local backtest scripts, generating reports), as long as it does not modify production code paths autonomously.

### 1.6 Assumptions and Dependencies

Access to Polymarket API/subgraph on Polygon.

Reliable real-time price feeds (e.g., Chainlink, Pyth, or CEX WebSocket proxies).

Fallback feeds are available (multiple providers / redundant integrations). If the primary feed degrades, the system fails safe (halt) or switches to a backup feed.

OpenRouter API key for LLM routing.

Users provide their own wallet/funds; system handles execution but not custody.

Wallet setup must include secure-key handling guidance (e.g., hardware wallet support where feasible; encrypted keystores; least-privilege operational wallets).

Python 3.10+ environment with dependencies like ethers.py, LangChain/LangGraph.

Historical data availability: BTC/ETH price data at 1-min granularity is readily available; Polymarket binary resolution history at 1–5 min granularity may need to be synthetically reconstructed from price data (see Section 9, Feature 6).

### 1.7 Success Metrics

All targets are derived from the Edge Model in Section 2.

| Metric | Target | Measurement Period |
| --- | --- | --- |
| Win rate | > break-even rate per Edge Model | 1,000+ trades |
| Profitability | Net positive after all costs | First 30 days live |
| Cost per trade | < $0.005 average (LLM + gas) | Rolling 7-day average |
| System uptime | > 99% continuous operation | 30-day rolling window |
| Community adoption | 5+ external contributors with merged PRs | First 6 months |
| Community extensions | 3+ community-built agent modules | First 6 months |
| Learning improvement | +2% win rate over baseline via meta-learner | After 500+ trades |
| Reliability (personal) | Zero unrecoverable errors in 100 simulated trades | Pre-live gate |

## 2A. Alpha Hypotheses (PA/Wyckoff Scalping)

This section defines the specific mispricings (“alpha hypotheses”) the MVP will test. The goal is to keep scope tight by limiting the system to a small set of explicit, testable edges aligned with strict price-action (PA) and Wyckoff-style scalping.

Hypotheses must be expressed in a way that can be:

- detected deterministically (pattern rules + measurable features)
- validated via backtesting and paper trading
- linked to execution reality (fill probability and cost)

Candidate hypotheses (MVP targets):

1) Odds-lag / microstructure mismatch
   - Claim: On ultra-short horizons, Polymarket CLOB best-bid/best-ask (and implied probability) can lag the underlying spot move and orderbook pressure.
   - Test: Measure short-horizon prediction of next 1–5 minute move conditional on rapid spot move + CLOB book imbalance + recent trade aggressor flow.

2) Liquidity sweep → mean-reversion (Wyckoff “spring / upthrust”)
   - Claim: Thin books and clustered stops around visible levels cause brief overshoots (“sweeps”) that revert quickly; binaries price the overshoot too strongly.
   - Test: Define sweep/reclaim pattern; evaluate post-sweep reversion probability vs. baseline, net of execution cost.

3) Break-of-structure + retest continuation (Wyckoff “SOS/SOW” style)
   - Claim: Clean breaks with retest on 1m/5m (with volume/volatility filters) produce short continuation windows where the binary book underprices follow-through.
   - Test: Conditional win rate and EV for continuation entries; compare maker vs. taker policy outcomes.

Non-goals: If a hypothesis cannot be validated net of expected fill cost/slippage (Section 2), it should be dropped rather than “fixed” by adding complexity.

## 2B. Strategy Layer Interface + Playbook (Deterministic PA/Wyckoff)

The strategy layer translates raw market data into deterministic, testable signals. It is intentionally separated from:

- execution (which handles order creation, signing, placement, cancellation, and monitoring)
- learning (which adjusts weights/parameters within bounded constraints)

### Strategy Signal Contract (Interface)

All strategies (TA, PA/Wyckoff patterns, narrative, etc.) must emit a normalized signal object with the following fields:

- `direction`: {YES, NO} (or equivalently long/short on the implied market direction)
- `probability`: \(0.0 \rightarrow 1.0\) predicted win probability for the trade thesis
- `confidence`: \(0.0 \rightarrow 1.0\) confidence in the probability estimate (calibration/robustness)
- `expected_edge_bps`: expected edge in basis points before costs
- `expected_cost_bps`: expected total cost in basis points (spread/fees/slippage/impact) given current market conditions and maker/taker policy
- `expected_fill_prob`: probability of fill within the allowed time window (especially important for maker/limit orders)
- `time_horizon_sec`: intended holding horizon / resolution window
- `invalidations`: deterministic invalidation rules (price/time/volatility conditions that negate the setup)
- `order_intent`: {MAKER_LIMIT, TAKER_MARKET, TAKER_LIMIT} + optional limit price guidance
- `tags`: pattern identifiers (e.g., `wyckoff_spring`, `bos_retest`) and feature flags for auditability

Executor consumption rule: the Executor must not place orders unless \( \text{expected_edge_bps} - \text{expected_cost_bps} \) is positive and exceeds a configurable minimum buffer.

### PA/Wyckoff Playbook (MVP)

The MVP playbook codifies 2–3 patterns with strict, deterministic rules and explicit expected fill/cost outputs:

1) Wyckoff Spring (sweep + reclaim)
   - Setup: price sweeps below a recent swing low/support by a configurable threshold (e.g., ATR-based), then reclaims within N bars.
   - Confirmation: volume/volatility spike, plus orderbook imbalance shifting in favor of reversal.
   - Output: bullish/YES bias, with `invalidations` = loss of reclaim level or time expiry.

2) Upthrust (sweep + reject)
   - Setup: price pushes above a recent swing high/resistance and fails, reclaiming below within N bars.
   - Confirmation: absorption signals in the book / reduced follow-through.
   - Output: bearish/NO bias with explicit invalidation rules.

3) Break-of-Structure + Retest (continuation)
   - Setup: clean break above/below structure with retest holding, filtered by volatility regime.
   - Confirmation: retest holds on 1m/5m with supportive orderflow.
   - Output: continuation bias with timeboxed validity and “no fill → no chase” rule.

For each playbook entry, the system must compute and log:

- signal inputs/features (what was measured)
- probability/confidence
- expected cost + expected fill probability (maker vs. taker)
- realized cost/fill after execution (for learning calibration)

## 2. Edge Model and Economics

This section provides the quantitative foundation that all other design decisions build upon. The system is only viable if the expected value per trade is positive after all costs.

### 2.1 Cost Structure per Trade (Market-Condition Driven)

Constant cost assumptions are not sufficient for strict scalping. The system must model expected cost as a function of market conditions and execution policy (maker vs. taker).

Required runtime cost model outputs (per market, per decision cycle):

- `spread_bps`: current CLOB spread in bps (best ask vs best bid)
- `fee_bps`: platform + maker/taker fees in bps (policy-dependent; refresh periodically)
- `slippage_bps`: expected slippage given order type and size vs depth
- `impact_bps`: expected market impact (especially in thin books)
- `gas_usd`: estimated gas cost for the lifecycle (place/cancel/settle as applicable)
- `expected_cost_bps`: total expected cost (bps) for the proposed order intent

| Cost Component | How it is modeled (runtime) | Notes |
| --- | --- | --- |
| Spread | Compute from CLOB top-of-book (`best_ask`, `best_bid`) | For taker, spread is typically paid; for maker, expected spread capture depends on fill probability and adverse selection |
| Fees (platform + maker/taker) | Load from config/endpoint and apply per policy | Fees may vary; refresh daily/weekly; enforce periodic review logic |
| Slippage | Estimate from order size vs book depth (L2/L3) | Must be tied to continuous orderbook recording/replay (Feature 6) |
| Market impact | Estimate from liquidity + historical slippage | Reject trades exceeding configured impact bound |
| Gas | Estimate gas in USD and convert to bps vs position size | Some actions may be amortized; treat conservatively for MVP |
| Total expected cost | \( \text{expected_cost_bps}=\text{spread_bps}+\text{fee_bps}+\text{slippage_bps}+\text{impact_bps}+\text{gas_bps} \) | The Executor must log expected vs realized cost for calibration |

### 2.2 Expected Value Model

EV must be computed using the dynamic cost model in Section 2.1 rather than assuming constant “3–4% cost drag”.

For even-money binary outcomes at 0.3% position sizing on a $10,000 bankroll:

- Position size per trade: $30
- Let `p` = predicted win probability and `c_bps` = expected_cost_bps from Section 2.1
- The system must validate that the strategy-layer output satisfies: \( p > p_{break-even}(c_{bps}) \)

Implementation guidance:

- Report EV as a distribution across market condition buckets (tight vs wide spread, high vs low liquidity, maker vs taker).
- Make maker/taker policy explicit in EV reporting: maker can reduce explicit spread cost but introduces non-fill risk and adverse selection.

These projections must be validated via Monte Carlo simulation during Phase 1 development. The simulation should model: variable win rates (50–58%), variable position sizing, fee structures, drawdown sequences, bankroll depletion scenarios, and black swan events (e.g., flash crashes / sudden volatility spikes).

Personalization: Simulations should be parameterized to your actual deployment capital (not just the $10,000 example) for realistic drawdown and survivability analysis.

### 2.3 LLM Cost Model

OpenRouter routing strategy is driven directly by this cost budget:

| Task | Model Tier | Cost/Call | Frequency | Amortized/Trade |
| --- | --- | --- | --- | --- |
| TA signal generation | Local (pandas/TA-Lib) | $0.00 | Every trade | $0.000 |
| Narrative analysis | Haiku-tier via OpenRouter | ~$0.02 | 1 per 10 trades | $0.002 |
| Complex reasoning | Opus-tier via OpenRouter | ~$0.10 | 1 per 20 trades | $0.005 |
| Risk assessment | Local rule-based | $0.00 | Every trade | $0.000 |

Target: < $0.005 average LLM + API cost per trade.

Guardrail: Add a configurable daily LLM spend cap (e.g., $1/day) to prevent runaway costs during personal testing.

### 2.4 Break-Even Analysis

The system MUST NOT go live until backtesting and paper trading demonstrate a win rate consistently above the break-even threshold (estimated 53–54%) over a minimum of 500 simulated trades. The Monte Carlo simulation should show positive expected value at the 95th percentile confidence interval.

Personal net-profit note: Break-even analysis for personal deployment should optionally include estimated taxes (e.g., capital gains) to reflect net profitability after all costs.

## 3. User Personas

| Persona | Description | Primary Needs |
| --- | --- | --- |
| Developer/Builder | Open-source contributor tweaking agents or adding features | Clean API boundaries, documentation, plugin hooks |
| Trader/User | Deploys the bot on their machine/cloud, configures risk params, monitors PnL | Easy setup, clear risk controls, reliable execution |
| Researcher | Uses backtester for strategy R&D on historical data | Data access, simulation tools, reproducible experiments |
| Beginner Enthusiast (Solo) | Personal user deploying locally first (guided setup, low-risk defaults) | Guided tutorials, pre-configured risk profiles, simple monitoring of decisions + learning progress |

## 4. System Architecture

### 4.1 Agent Communication Protocol

The system uses a pipeline architecture with async enrichment. This is the primary communication pattern; all agents must conform to it.

Primary pipeline (synchronous, critical path): Data Ingestion → Technical Analyst → Risk Manager → Executor

Async enrichment (writes to shared state): Narrative Detection Agent, LLM reasoning agent, and Meta-Learner write to a shared Redis state store. The pipeline reads from this cache rather than waiting for inference.

All inter-agent communication flows through a shared Redis instance using:

- pub/sub topics for events and asynchronous invocation (“agent A triggers agent B” by publishing a command/event that agent B subscribes to)
- key/value storage for shared state (signals, weights, portfolio state)

Agents do not directly import/call each other in-process; invocation is message-driven to support 24/7 autonomous operation, resilience, and loose coupling.

### 4.2 Latency Budget

Total decision cycle must complete within 500ms on the critical path. LLM calls are NEVER in the synchronous critical path.

| Component | Latency Budget | Sync/Async | Fallback |
| --- | --- | --- | --- |
| Price feed ingestion | < 50ms | Async streaming | Stale data check; halt if > 30s old |
| TA indicator calc | < 100ms | Sync | Reduced indicator set |
| Redis state read | < 10ms | Sync | Use last known values |
| Risk check | < 50ms | Sync | Default to REJECT |
| Signal fusion + decision | < 100ms | Sync | Abstain if incomplete |
| On-chain execution | < 3000ms | Async (fire) | Retry with nonce management |
| LLM reasoning (enrichment) | < 2000ms | Async (pre-computed) | Rule-based fallback |
| Narrative analysis | < 5000ms | Async (periodic) | Skip; weight = 0 |

Personal hardware validation: Include a lightweight benchmark script and document expected latencies on typical personal hardware. If the critical path exceeds budget, the system may skip the current cycle (abstain) to preserve 24/7 reliability and avoid operating on stale data.

## 5. Feature Specifications

Features are organized by development priority. Each includes specs, effort estimates, and dependencies. Total estimated MVP development: 5–6 weeks for a small team (2–3 devs).

Solo estimate (personal build): 8–10 weeks, prioritizing robust 24/7 autonomy, inter-agent invocation testing, and learning loop integration as MVP-critical.

### 5.1 Feature 1: Data Acquisition Pipeline

Real-time ingestion of market data, sentiment, and on-chain events to feed other agents.

| Spec | Description | Priority | Effort | Dependencies |
| --- | --- | --- | --- | --- |
| 1.1 | Integrate Polymarket API/subgraph for fetching current odds, liquidity, and resolution events via TheGraph queries | High | 2 weeks | Polygon RPC access |
| 1.2 | WebSocket feeds for crypto prices (e.g., Binance/Bybit spot as proxy, Chainlink oracles). Must include staleness detection: halt trading if last price update > 30 seconds. | High | 1 week | None |
| 1.3 | Social sentiment scraping (X/Twitter, Telegram) using APIs or semantic search tools. OPTIONAL for MVP — build the interface but ship without active scraping. | Low | 2 weeks | OpenRouter |
| 1.4 | Shared Redis memory store for agent communication. Define explicit key schema for all agent read/write operations. | High | 1 week | None |
| 1.5 | Liquidity monitoring: Track available liquidity per market. Expose min-liquidity threshold config (default: > $5K within 2% of mid price). | High | 0.5 weeks | Spec 1.1 |

Note: Data acquisition effort is frequently underestimated. Validate Polymarket + feed integrations early to de-risk the entire MVP timeline.

### 5.2 Feature 2: Technical Analyst Agent

Performs technical analysis on 1-min/5-min charts to generate trading signals.

| Spec | Description | Priority | Effort | Dependencies |
| --- | --- | --- | --- | --- |
| 2.1 | Lightweight indicators (RSI, EMA, volume analysis) using TA-Lib or pandas-ta. Must compute within 100ms. | High | 1.5 weeks | Feature 1 |
| 2.1a | Configurable indicator set: Users can enable/disable indicators and tune parameters per strategy profile (stored in config). | High | 0.5 weeks | Spec 2.1 |
| 2.2 | Incorporate Polymarket crowd odds as features (e.g., contrarian signals when odds diverge from TA). | High | 1 week | Feature 1 |
| 2.3 | Micro ML models (e.g., gradient-boosted trees for pattern recognition) trained on historical data. Start with simple models; LSTM deferred to beta. | Medium | 2 weeks | Spec 2.1 |
| 2.4 | Route complex reasoning (e.g., regime detection) to LLM via OpenRouter. Async only — writes to Redis, never blocks pipeline. | Medium | 1 week | OpenRouter |

### 5.3 Feature 3: Risk Management and Position Sizing Agent

Ensures all trades are small and within risk limits. This agent has VETO POWER over all trades.

| Spec | Description | Priority | Effort | Dependencies |
| --- | --- | --- | --- | --- |
| 3.1 | Dynamic sizing based on Kelly criterion and edge estimates. Hard cap: max 0.5% of capital per trade. Position size also capped at 1% of available market liquidity to limit market impact. | High | 1 week | None |
| 3.2 | Hard guards: daily loss cap (default 3% of capital), consecutive loss cooldown (pause after 5 consecutive losses for 15 min), per-market exposure limits. | High | 1 week | Feature 1 |
| 3.2a | Time-based exposure limit: cap total simultaneous capital-at-risk (e.g., max 10% across all open positions) and enforce exposure decay (reduce risk after prolonged volatility). | High | 0.5 weeks | Spec 3.2 |
| 3.3 | Simulation/paper trading mode. Bot runs full pipeline but logs trades without executing on-chain. MUST be validated before any live trading. | High | 1.5 weeks | Feature 4 |
| 3.4 | Drawdown circuit breaker: If rolling 24h drawdown exceeds 5%, system enters safe mode (no new trades, existing positions held to resolution). | High | 0.5 weeks | Spec 3.2 |

### 5.4 Feature 4: Trader/Executor Agent

Aggregates signals from all agents and executes trades on Polymarket.

| Spec | Description | Priority | Effort | Dependencies |
| --- | --- | --- | --- | --- |
| 4.1 | Signal fusion: Weighted voting from all active agents. Abstinence threshold: only trade when aggregated confidence > 58%. Weights configurable per agent and dynamically updated by the Meta-Learner. | High | 1.5 weeks | Features 2–3, Feature 6 |
| 4.2 | Polymarket CLOB execution (operationalized): Create, sign, submit, cancel, and monitor CLOB orders using the supported Polymarket CLOB client/library for the target language/runtime. Must handle order creation/signing complexity (e.g., typed data signing / EIP-712 style flows where applicable), nonces/salts/expirations, and market identifiers. | High | 2 weeks | User wallet, Polymarket CLOB client |
| 4.2a | Order lifecycle reliability: idempotent place/cancel/replace, nonce management, retry queue, and reconciliation loop that continuously verifies open orders/positions vs. local intent. | High | 1 week | Spec 4.2 |
| 4.3 | Slippage protection: Check expected vs. actual fill price. Reject if slippage > 1%. | High | 0.5 weeks | Spec 4.2 |
| 4.4 | Logging and alerting: All trades logged to structured JSON. Optional Telegram/Discord notifications for trade outcomes and system alerts. | Medium | 1 week | None |

Execution requirements (MVP, scalping-grade):

- The Executor must consume the Strategy Signal Contract (Section 2B) including `expected_cost_bps` and `expected_fill_prob`.
- The Executor must support explicit maker/taker policy selection per trade and record realized fill cost for calibration.
- If the required order-signing/client integration is unstable or cannot be validated end-to-end, the system must remain in paper trading mode.

### 5.5 Feature 5: Narrative Detection Agent (Optional for MVP)

Identifies emerging crypto narratives from social media to predict short-term momentum. NOTE: This agent is optional for MVP. Build the interface and agent contract but validate separately whether social signals produce edge at 1–5 minute timescales.

| Spec | Description | Priority | Effort | Dependencies |
| --- | --- | --- | --- | --- |
| 5.1 | Semantic search on X/Reddit for keywords (e.g., whale alerts, large transfer events) with velocity scoring. | Medium | 2 weeks | Feature 1 |
| 5.2 | LLM-powered sentiment/polarity analysis routed via OpenRouter. Runs async on a periodic loop (every 30–60 seconds), writes directional bias scores to Redis. | Medium | 1.5 weeks | OpenRouter |
| 5.3 | Output directional bias scores (e.g., +0.7 bullish for next 5 min) to shared state. Weight in signal fusion starts at 0 until validated. | Low | 0.5 weeks | Specs 5.1–5.2 |

### 5.6 Feature 6: Meta-Learner and Backtester Agent

MVP-critical learning and feedback loop for agent improvement. The system should learn from outcomes quickly enough to compound small edges over time (near-real-time where practical), while remaining safe via circuit breakers and conservative updates.

| Spec | Description | Priority | Effort | Dependencies |
| --- | --- | --- | --- | --- |
| 6.0 | Continuous CLOB orderbook recording (MVP): record per-market orderbook snapshots/deltas + trades with timestamps, plus the bot’s own order intents and fills. This becomes the ground truth for fill-cost modeling and replay backtests. | High | 1 week | Feature 1, Polymarket CLOB market data |
| 6.1 | CLOB replay backtester (preferred): replay recorded orderbook/trade stream to simulate maker/taker policies, expected fill probability, and realized cost. Must output expected vs realized `cost_bps` and `fill_prob` by condition bucket. | High | 2 weeks | Spec 6.0 |
| 6.1a | Baseline backtesting engine (fallback): synthetic binary outcomes reconstructed from historical BTC/ETH price data at 1-min granularity. Do NOT depend on Polymarket historical dumps (availability unconfirmed). | Medium | 2 weeks | Feature 1 |
| 6.2 | Monte Carlo simulation: Model variable win rates (50–58%), position sizing, fee structures, drawdown sequences, and black swan events. Output: confidence intervals on expected returns. | High | 1 week | None |
| 6.3 | Rolling parameter optimization: Adjust strategy weights/parameters based on trailing performance windows (configurable). Must be bounded, reversible, and tied to replay/backtest outcomes; NOT RL-based prompt tuning. | High | 1 week | Spec 6.1 (or 6.1a fallback) |
| 6.4 | Regime change detection: Classify market conditions (trending/ranging/volatile) and adapt strategy weights accordingly. | Low | 1 week | Spec 6.1 (or 6.1a fallback) |
| 6.5 | Post-trade reflection: Generate structured summaries of wins/losses (optionally LLM-assisted) and store them for learning diagnostics and debugging (never on the synchronous critical path). | Medium | 1 week | Feature 7 |
| 6.6 | Learning visualizations: Equity curve, win rate trend, weight drift, and “learning health” indicators surfaced in the monitoring dashboard. | Medium | 0.5 weeks | Feature 8 |

### 5.7 Feature 7: OpenRouter Integration

Central hub for LLM routing to enable model-agnostic agent reasoning.

| Spec | Description | Priority | Effort | Dependencies |
| --- | --- | --- | --- | --- |
| 7.1 | API wrapper for OpenRouter. Route queries based on task complexity: high-complexity to Claude-tier, low-latency to Haiku-tier, lightweight to local models. | High | 1 week | OpenRouter API key |
| 7.2 | Cost/performance optimization: Auto-select models based on task type and LLM Cost Model (Section 2.3). Log cost per call for monitoring. | Medium | 1 week | Spec 7.1 |
| 7.3 | Fallback mechanisms: If OpenRouter is unreachable, fall back to rule-based signals only. Retry with exponential backoff. Alert if fallback sustained > 5 min. | Medium | 0.5 weeks | Spec 7.1 |

### 5.8 Feature 8: Infrastructure and Deployment

Tools for running the system reliably in production.

| Spec | Description | Priority | Effort | Dependencies |
| --- | --- | --- | --- | --- |
| 8.1 | Docker containers with docker-compose for single-command deployment. Include Redis, monitoring, and all agents. | High | 1.5 weeks | None |
| 8.2 | Monitoring dashboard (Grafana or Streamlit): PnL curve, agent health, cost tracking, trade log, current positions. | Medium | 1 week | Feature 4 |
| 8.3 | Open-source documentation: Setup guide, architecture overview, contribution guidelines, and API reference on GitHub. | Medium | 1 week | All features |
| 8.4 | Failure/performance alerts: Email/SMS (and/or push) notifications for system failures, extended fallback modes, and periodic performance summaries to support 24/7 monitoring without constant oversight. | Medium | 0.5 weeks | Spec 8.2 |

## 6. Failure Modes and Recovery

Every operational failure must result in a safe state (no open trades, no lost funds). The system defaults to HALT rather than guess.

| Failure Scenario | Detection | Response | Recovery |
| --- | --- | --- | --- |
| Redis unavailable | Connection health check (1s interval) | Pause all trading immediately. Hold no new positions. | Auto-reconnect with backoff. Resume only after state is confirmed consistent. |
| OpenRouter timeout | Request timeout > 3s | Fall back to rule-based signals only (no LLM enrichment). Set LLM weight to 0 in signal fusion. | Retry with exponential backoff. Alert if sustained > 5 min. |
| Polymarket API stale data | Staleness check: last update > 30s | Halt all trading. Log stale data event. | Resume when fresh data confirmed. Discard stale signals. |
| Wallet nonce issues | Transaction rejection or timeout | Queue failed transaction. Automatic nonce resync. | Retry with corrected nonce. Max 3 retries before alert. |
| Cascading agent failures | Any agent fails 3x consecutively | Circuit breaker: system enters safe mode. No new trades. | Require manual restart or auto-recovery after 15 min cooldown. |
| Price feed disconnection | WebSocket heartbeat miss > 5s | Switch to backup feed. If no backup, halt trading. | Auto-reconnect to primary. Resume after 3 consecutive healthy heartbeats. |
| Unexpected drawdown | Rolling 24h loss > 5% of capital | Immediate safe mode. No new positions. | Manual review required before re-enabling trading. |
| LLM hallucination / bad reasoning | Output validation fails (schema/constraints) or anomaly detection flags inconsistent narrative | Do not allow LLM outputs to bypass rule-based checks. Set LLM weight to 0 temporarily. | Log + alert; investigate prompts/models; re-enable only after stability window. |
| Learning divergence | Win rate trend drops below baseline or weights drift beyond bounds | Freeze learning updates; revert to last known-good weights; enter “conservative mode”. | Manual review or automatic recovery after N stable trades; circuit breakers on optimization. |

## 7. Non-Functional Requirements

| Category | Requirement | Details |
| --- | --- | --- |
| Performance | < 500ms critical path latency | Per decision cycle; see Latency Budget (Section 4.2) |
| Performance | Handle up to 288 trades/day | One trade per 5-min cycle |
| Security | No fund custody | Users provide and control their own wallets |
| Security | Encrypted wallet keys | Use environment variables or encrypted keystore; never commit to repo |
| Security | Execution code audit | All on-chain execution paths must be code-reviewed before live deployment |
| Scalability | Modular agent addition | New agents can be added via plugin interface without modifying core pipeline |
| Scalability | Cloud-agnostic | Docker-based; runs on any Linux host or cloud provider |
| Reliability | 99% uptime target | Over 30-day rolling window |
| Accessibility | CLI-first interface | Optional Streamlit web dashboard |
| Privacy | Anonymize logs by default | Avoid leaking keys/PII; redact sensitive payloads; configurable retention |
| Accessibility | Themes / readability options | Dashboard themes (light/dark), clear typography, colorblind-friendly charts |
| Testing | 100% coverage for critical paths | Agent invocation, learning loop updates, and execution safety checks must be fully covered; broader codebase target remains > 80% |
| Testing | Paper trading validation | Minimum 500 simulated trades before live |

## 8. Liquidity Specification

The bot must be liquidity-aware to prevent self-defeating trades where its own orders move the market.

Minimum market liquidity: Bot will only enter markets with > $5,000 in available liquidity within 2% of mid price.

Position cap relative to liquidity: Position size is capped at 1% of available liquidity to limit market impact.

Slippage monitoring: Expected vs. actual fill price is tracked per trade. If average slippage exceeds 1% over a rolling 50-trade window, the bot increases minimum liquidity threshold by 25% and alerts the operator.

Market impact estimation: Before each trade, estimate price impact based on order book depth. Reject trades where estimated impact > 0.5%.

Dynamic liquidity adjustments: Liquidity thresholds and position caps should be adjustable per asset/market based on observed liquidity and slippage (e.g., stricter thresholds for thinner markets).

## 9. Development Roadmap

### 9.1 Phase 1: Foundation (Weeks 1–2)

Build the quantitative foundation before writing any trading logic.

Build Monte Carlo simulation engine (Feature 6, Spec 6.2).

Validate edge model assumptions against historical data.

Prioritize learning validation early: Ensure the Monte Carlo + backtest framework can measure learning improvements and guard against learning divergence.

Establish data pipeline (Feature 1, Specs 1.1–1.2, 1.4–1.5).

Set up Redis state store with defined key schema.

Implement OpenRouter wrapper (Feature 7, Spec 7.1).

### 9.2 Phase 2: Core Trading Loop (Weeks 3–5)

Build and validate the synchronous pipeline.

Technical Analyst Agent (Feature 2, Specs 2.1–2.2).

Risk Management Agent (Feature 3, all specs).

Trader/Executor Agent (Feature 4, all specs).

Paper trading mode with full pipeline.

Backtesting engine (Feature 6, Spec 6.1; or Spec 6.1a fallback).

Integrate inter-agent invocation testing (message-driven triggers) as part of integration testing during this phase.

### 9.3 Phase 3: Validation (Weeks 5–6)

Extensive testing before any real capital is at risk.

Run 500+ paper trades across varying market conditions.

Extend paper trading toward 1,000+ trades focusing on learning improvements (win rate lift vs. baseline and stable weight updates).

Validate win rate exceeds break-even threshold from Edge Model.

Stress-test failure modes and recovery procedures.

Docker deployment and monitoring setup (Feature 8).

Go/no-go decision for live trading based on quantitative evidence.

### 9.4 Phase 4: Live + Iteration (Weeks 7–10)

Personal milestone (Week 8 target): Deploy with minimal capital (e.g., $100) after paper-trading gates are passed.

Monitor and compare live performance vs. paper trading.

Implement rolling parameter optimization (Feature 6, Spec 6.3).

Optionally enable Narrative Detection Agent (Feature 5) and validate its contribution.

### 9.5 Post-Launch (Community-Driven)

ML model improvements (LSTM, transformer-based pattern recognition).

Regime change detection (Feature 6, Spec 6.4).

Multi-asset support via community extensions.

Advanced LLM reasoning optimization.

Coding agent swarm (originally Feature 7 in v1; deferred as experimental research track).

Optional extension: Consider OpenClaw only if it provides clear value for chat-based monitoring/interaction (e.g., WhatsApp status queries). It is not required for core 24/7 trading autonomy.

## 10. Risks and Mitigations

| Risk | Likelihood | Impact | Mitigation |
| --- | --- | --- | --- |
| Edge does not exist after costs | Medium | Critical | Monte Carlo validation in Phase 1. Kill project if break-even not achievable. |
| Insufficient market liquidity | Medium | High | Liquidity specification (Section 8). Auto-scaling thresholds. Diversify across market pairs. |
| Market volatility / flash crashes | High | Medium | Small position sizes, drawdown circuit breaker, abstinence during detected volatility regime. |
| Polymarket API changes | Low | High | Versioned integrations. Community monitoring. Adapter pattern for API layer. |
| LLM costs exceed budget | Medium | Medium | Cost model enforcement (Section 2.3). Automatic downgrade to cheaper models. Cost alerts. |
| OpenRouter downtime | Low | Medium | Rule-based fallback signals. Multiple provider routing. Graceful degradation. |
| Hardware failure for 24/7 operation | Medium | Medium | Run on reliable host; watchdogs; automated restarts; backups; optionally fail over to a cloud VM with restored config/state. |
| Over-reliance on learning without oversight | Medium | High | Circuit breakers on optimization; bounded weight updates; revert-to-baseline; require stability windows before applying new parameters. |
| Regulatory action | Low | High | Disclaimer in all docs: not financial advice. No guaranteed return claims. Geo-restriction compliance. |
| Bot becomes significant market participant | Low | High | Position-to-liquidity ratio cap. Market impact estimation pre-trade. |
| Social signal latency at 1–5 min timescale | High | Medium | Narrative agent is optional. Zero weight until validated. Pure TA as primary signal source. |

## 11. Appendix

### 11.1 Redis Key Schema (Draft)

| Key Pattern | Type | Written By | Read By |
| --- | --- | --- | --- |
| market:{id}:odds | Hash | Data Pipeline | All agents |
| market:{id}:liquidity | String | Data Pipeline | Risk Manager, Executor |
| price:btc:1m | Sorted Set (ts) | Data Pipeline | TA Agent |
| signal:ta:{market_id} | Hash | TA Agent | Executor |
| signal:narrative:{market_id} | Hash | Narrative Agent | Executor |
| risk:portfolio | Hash | Risk Manager | Executor |
| trade:log:{trade_id} | Hash | Executor | Meta-Learner |
| learner:weights:current | Hash | Meta-Learner | Executor, Monitoring |
| learner:weights:history | List | Meta-Learner | Monitoring, Research |
| learner:baseline | Hash | Meta-Learner | Monitoring |
| learner:health | Hash | Meta-Learner | Monitoring, Risk Manager |
| system:health:{agent} | String (heartbeat) | All agents | Monitoring |

### 11.2 Configuration Parameters (Defaults)

| Parameter | Default | Description |
| --- | --- | --- |
| max_position_pct | 0.3% | Maximum position size as % of capital |
| max_position_pct_hard_cap | 0.5% | Absolute hard cap on position size |
| daily_loss_cap_pct | 3% | Maximum daily loss before halt |
| consecutive_loss_cooldown | 5 losses / 15 min | Pause after N consecutive losses |
| min_confidence_threshold | 0.58 | Minimum aggregated confidence to trade |
| min_market_liquidity | $5,000 | Minimum liquidity within 2% of mid |
| max_liquidity_pct | 1% | Max position as % of available liquidity |
| max_slippage_pct | 1% | Maximum acceptable slippage |
| stale_data_threshold | 30s | Halt trading if data older than this |
| drawdown_circuit_breaker | 5% | 24h rolling drawdown to trigger safe mode |
| llm_daily_spend_caps | $1.00/feature | Per-feature daily LLM spend caps (narrative, regime_bias, attribution, filter, default); unknown feature → default |
| learning_window_trades | 250 | Window size used for learning/optimization |
| learning_update_interval | 50 trades | How often to apply bounded weight updates |
| learning_max_weight_delta | 0.05 | Max per-update weight change (bounded learning) |

### 11.3 Architecture Diagram (Agent Flows + Invocation)

```mermaid
flowchart LR
  A[Scheduler / Event Loop] -->|cycle tick| D[Data Ingestion]
  D --> TA[Technical Analyst]
  TA -->|signal ready event| RM[Risk Manager]
  RM -->|approve/veto| EX[Executor]

  ND[Narrative Detection] -.->|async enrichment| R[(Redis State Store)]
  LLM[LLM Reasoning] -.->|async enrichment| R
  ML[Meta-Learner] -.->|weights + learning state| R

  D <--> R
  TA <--> R
  RM <--> R
  EX <--> R

  EX -->|trade log| R
```

### 11.4 Glossary

Binary market: A prediction market with two outcomes (e.g., BTC > $X at time T: Yes/No).

Abstinence: The bot’s decision to skip a trade cycle when confidence is below threshold.

Signal fusion: The process of combining multiple agent signals into a single trade decision using weighted voting.

Safe mode: System state where no new trades are opened; triggered by failure conditions or excessive drawdown.

Edge: The statistical advantage (win rate minus break-even rate) that makes the system profitable over many trades.

Kelly criterion: A formula for optimal bet sizing based on estimated edge and odds.

OpenRouter: An LLM routing service that provides access to multiple AI models through a single API.

END OF DOCUMENT
