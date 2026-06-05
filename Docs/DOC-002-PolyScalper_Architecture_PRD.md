# PolyScalper AI — Architecture PRD

**Purpose:** How the system is built, who does what, and how we deploy/operate.  
**Companion:** [DOC-003 Strategy PRD](./DOC-003-PolyScalper_Strategy_PRD.md) = what we trade, why, at what cost, and the signal contract.

**Use for spec writing:** Pull this doc when writing specs for: agents, data pipeline, Redis, Executor/CLOB, Risk Manager, Meta-Learner, OpenRouter, Docker/monitoring, failure modes, NFRs, roadmap, or Appendix (keys, config). For signal contract, cost model, playbook, or liquidity rules, cite Strategy PRD (§1–§5).

---

Version 2.0 · February 2026 · CONFIDENTIAL — For Development Use

---

## 1. Product Overview

### 1.1 Product Name

PolyScalper AI (tentative; open-source project name to be finalized, e.g. via GitHub community vote). Perform an early trademark / naming collision check before publicly branding.

### 1.2 Product Description

PolyScalper AI is an open-source, modular multi-agent AI system for automated trading on Polymarket’s 1-minute and 5-minute binary prediction markets. The system operates autonomously 24/7 via scheduled cycles and event-driven triggers, with small-position trades and a swarm of agents for data, technical analysis, risk management, execution, and continuous learning.

- **Communication:** Agents publish events and share state via Redis (pub/sub + key/value). Agents can invoke other agents asynchronously (e.g. TA publishes `signal:ready` → Risk Manager; Meta-Learner publishes weights → Executor).
- **Key differentiators:** Open-source (GitHub, MIT/Apache 2.0), multi-agent + OpenRouter, ultra-short horizons only, risk-first (tiny bets, hard limits, abstinence).
- **Minimum local deployment:** Quad-core CPU, 8GB RAM, stable broadband; optional always-on host or low-cost cloud VM.

### 1.3 Business Objectives

- Sustainable win rate above break-even (Strategy PRD §3), compounding small edges.
- Personal milestone: +1% monthly return on initial capital before open-source promotion.
- Community evolution via pull requests; minimize cost via OpenRouter and local ML; compliance (no financial advice).

### 1.4 Scope

**In Scope (MVP):** Agent swarm, Polymarket API, real-time data feeds, OpenRouter LLM routing, basic backtesting, simulation mode, deployment tools. MVP includes basic learning loops (rolling parameter optimization / weight updates) as critical.

**Out of Scope:** Full frontend (CLI/Streamlit only initially), GPU clusters, non-Polymarket without extensions, coding agent swarm (post-launch), advanced RL (deferred if beyond MVP).

### 1.5 What We Are Not Building (MVP)

No portfolio management across strategies; no margin/leverage; no custody; no guaranteed-returns claims; no frontend beyond CLI/Streamlit; no markets longer than 5 minutes; no coding agents that deploy code into live system; no OpenClaw (24/7 via Docker+Redis+async). Simple tool invocation for learning (APIs, backtest scripts) is allowed if it does not modify production code paths.

### 1.6 Assumptions and Dependencies

- Polymarket API/subgraph on Polygon; reliable real-time price feeds (Chainlink, Pyth, CEX WebSocket); fallback feeds for fail-safe or backup.
- OpenRouter API key; users provide own wallet/funds (execution only, not custody); secure wallet setup guidance (hardware wallet, encrypted keystores).
- Python 3.10+, ethers.py, LangChain/LangGraph. Historical data: BTC/ETH 1-min available; Polymarket binary resolution may be synthetically reconstructed (see Feature 6).

### 1.7 Success Metrics

Edge-dependent metrics (win rate, profitability, cost per trade, learning improvement, reliability) are in **Strategy PRD §5**. Additional targets: system uptime &gt; 99% (30-day rolling), community adoption (5+ contributors, 3+ extensions in first 6 months).

---

## 2. User Personas

| Persona | Description | Primary Needs |
| --- | --- | --- |
| Developer/Builder | Open-source contributor tweaking agents or adding features | Clean API boundaries, documentation, plugin hooks |
| Trader/User | Deploys bot, configures risk, monitors PnL | Easy setup, clear risk controls, reliable execution |
| Researcher | Backtester for strategy R&D | Data access, simulation tools, reproducibility |
| Beginner Enthusiast (Solo) | Personal local deployment, guided setup | Tutorials, pre-configured risk, simple monitoring of decisions and learning |

---

## 3. System Architecture

### 3.1 Agent Communication Protocol

- **Primary pipeline (sync, critical path):** Data Ingestion → Technical Analyst → Risk Manager → Executor.
- **Async enrichment:** Narrative Detection, LLM reasoning, Meta-Learner write to shared Redis; pipeline reads from cache.
- **Transport:** Redis pub/sub for events and invocation; key/value for shared state. No in-process direct calls; message-driven for 24/7 autonomy and loose coupling.

### 3.2 Latency Budget

Critical path &lt; 500ms. LLM calls never on critical path.

| Component | Latency | Sync/Async | Fallback |
| --- | --- | --- | --- |
| Price feed ingestion | &lt; 50ms | Async streaming | Stale check; halt if &gt; 30s old |
| TA indicator calc | &lt; 100ms | Sync | Reduced indicator set |
| Redis state read | &lt; 10ms | Sync | Last known values |
| Risk check | &lt; 50ms | Sync | REJECT |
| Signal fusion + decision | &lt; 100ms | Sync | Abstain if incomplete |
| On-chain execution | &lt; 3000ms | Async (fire) | Retry, nonce management |
| LLM reasoning | &lt; 2000ms | Async | Rule-based fallback |
| Narrative analysis | &lt; 5000ms | Async (periodic) | Skip; weight = 0 |

Include hardware benchmark script and doc expected latencies. If critical path exceeds budget, skip cycle (abstain) to preserve 24/7 reliability.

---

## 4. Feature Specifications

Total MVP estimate: 5–6 weeks (small team); solo 8–10 weeks (24/7 autonomy, inter-agent invocation, learning loop).

### 4.1 Feature 1: Data Acquisition Pipeline

| Spec | Description | Priority | Effort | Dependencies |
| --- | --- | --- | --- | --- |
| 1.1 | Polymarket API/subgraph for odds, liquidity, resolution via TheGraph | High | 2 weeks | Polygon RPC |
| 1.2 | WebSocket crypto prices (Binance/Bybit/Chainlink); staleness halt if &gt; 30s | High | 1 week | None |
| 1.3 | Social sentiment (X/Telegram) — OPTIONAL MVP; interface ready, ship without active scraping | Low | 2 weeks | OpenRouter |
| 1.4 | Redis memory store; explicit key schema for all agent read/write | High | 1 week | None |
| 1.5 | Liquidity monitoring; min-liquidity config (e.g. &gt; $5K within 2% of mid) | High | 0.5 weeks | Spec 1.1 |

Validate Polymarket + feed integrations early to de-risk timeline.

### 4.2 Feature 2: Technical Analyst Agent

| Spec | Description | Priority | Effort | Dependencies |
| --- | --- | --- | --- | --- |
| 2.1 | Lightweight indicators (RSI, EMA, volume) via TA-Lib/pandas-ta; &lt; 100ms | High | 1.5 weeks | Feature 1 |
| 2.1a | Configurable indicator set and parameters per strategy profile (config) | High | 0.5 weeks | Spec 2.1 |
| 2.2 | Polymarket crowd odds as features (e.g. contrarian when odds diverge from TA) | High | 1 week | Feature 1 |
| 2.3 | Micro ML (e.g. gradient-boosted trees); LSTM deferred | Medium | 2 weeks | Spec 2.1 |
| 2.4 | Complex reasoning (regime detection) via OpenRouter; async only, write to Redis | Medium | 1 week | OpenRouter |

Output must conform to **Strategy PRD §2** (Strategy Signal Contract).

### 4.3 Feature 3: Risk Management and Position Sizing Agent

VETO POWER over all trades.

| Spec | Description | Priority | Effort | Dependencies |
| --- | --- | --- | --- | --- |
| 3.1 | Kelly + edge estimates; hard cap 0.5% capital/trade; cap 1% of market liquidity | High | 1 week | None |
| 3.2 | Daily loss cap (3%), consecutive loss cooldown (5/15 min), per-market exposure | High | 1 week | Feature 1 |
| 3.2a | Time-based exposure: max 10% capital at risk simultaneously; exposure decay | High | 0.5 weeks | Spec 3.2 |
| 3.3 | Paper trading mode; full pipeline, log only; MUST validate before live | High | 1.5 weeks | Feature 4 |
| 3.4 | Drawdown circuit breaker: 24h rolling &gt; 5% → safe mode | High | 0.5 weeks | Spec 3.2 |

### 4.4 Feature 4: Trader/Executor Agent

Aggregates signals and executes on Polymarket. Must consume **Strategy PRD §2** (signal contract, `expected_cost_bps`, `expected_fill_prob`).

| Spec | Description | Priority | Effort | Dependencies |
| --- | --- | --- | --- | --- |
| 4.1 | Signal fusion: weighted voting; abstinence if aggregated confidence ≤ 58%; weights from Meta-Learner | High | 1.5 weeks | Features 2–3, 6 |
| 4.2 | Polymarket CLOB execution: create, sign, submit, cancel, monitor using official CLOB client; EIP-712-style signing, nonces/salts/expirations, market IDs | High | 2 weeks | User wallet, CLOB client |
| 4.2a | Order lifecycle: idempotent place/cancel/replace, nonce management, retry queue, reconciliation vs local intent | High | 1 week | Spec 4.2 |
| 4.3 | Slippage protection: reject if slippage &gt; 1% | High | 0.5 weeks | Spec 4.2 |
| 4.4 | Logging (structured JSON); optional Telegram/Discord | Medium | 1 week | None |

Executor must support maker/taker policy per trade and record realized fill cost. If CLOB/signing cannot be validated end-to-end, remain in paper mode.

### 4.5 Feature 5: Narrative Detection Agent (Optional MVP)

Interface and agent contract; validate separately whether social signals add edge at 1–5 min.

| Spec | Description | Priority | Effort | Dependencies |
| --- | --- | --- | --- | --- |
| 5.1 | Semantic search (X/Reddit) keywords, velocity scoring | Medium | 2 weeks | Feature 1 |
| 5.2 | LLM sentiment via OpenRouter; async 30–60s loop; write bias to Redis | Medium | 1.5 weeks | OpenRouter |
| 5.3 | Directional bias to shared state; fusion weight starts at 0 until validated | Low | 0.5 weeks | Specs 5.1–5.2 |

### 4.6 Feature 6: Meta-Learner and Backtester Agent

MVP-critical learning loop; near-real-time where practical; circuit breakers and conservative updates.

| Spec | Description | Priority | Effort | Dependencies |
| --- | --- | --- | --- | --- |
| 6.0 | **Continuous CLOB orderbook recording (MVP):** per-market snapshots/deltas + trades + bot order intents/fills with timestamps | High | 1 week | Feature 1, CLOB market data |
| 6.1 | **CLOB replay backtester:** replay orderbook/trade stream; simulate maker/taker; output expected vs realized cost_bps, fill_prob by condition | High | 2 weeks | Spec 6.0 |
| 6.1a | Baseline backtester: synthetic binary outcomes from BTC/ETH 1-min; no dependency on Polymarket historical dumps | Medium | 2 weeks | Feature 1 |
| 6.2 | Monte Carlo: win rates, sizing, fees, drawdowns, black swan; confidence intervals (Strategy PRD §3) | High | 1 week | None |
| 6.3 | Rolling parameter optimization: bounded, reversible, tied to replay/backtest; NOT RL prompt tuning | High | 1 week | Spec 6.1 or 6.1a |
| 6.4 | Regime change detection (trending/ranging/volatile) | Low | 1 week | Spec 6.1 or 6.1a |
| 6.5 | Post-trade reflection (LLM summaries); never on critical path | Medium | 1 week | Feature 7 |
| 6.6 | Learning visualizations: equity curve, win rate trend, weight drift, learning health | Medium | 0.5 weeks | Feature 8 |

### 4.7 Feature 7: OpenRouter Integration

| Spec | Description | Priority | Effort | Dependencies |
| --- | --- | --- | --- | --- |
| 7.1 | OpenRouter API wrapper; route by complexity (Claude vs Haiku vs local) | High | 1 week | OpenRouter key |
| 7.2 | Cost/performance: auto-select per task; align with Strategy PRD §3.3 (LLM Cost Model); log cost/call | Medium | 1 week | Spec 7.1 |
| 7.3 | Fallback: rule-based only if unreachable; exponential backoff; alert if &gt; 5 min | Medium | 0.5 weeks | Spec 7.1 |

### 4.8 Feature 8: Infrastructure and Deployment

| Spec | Description | Priority | Effort | Dependencies |
| --- | --- | --- | --- | --- |
| 8.1 | Docker + docker-compose: Redis, monitoring, all agents | High | 1.5 weeks | None |
| 8.2 | Dashboard (Grafana/Streamlit): PnL, agent health, cost, trade log, positions | Medium | 1 week | Feature 4 |
| 8.3 | Docs: setup, architecture, contribution, API reference | Medium | 1 week | All features |
| 8.4 | Alerts: Email/SMS/push for failures and periodic performance summaries | Medium | 0.5 weeks | Spec 8.2 |

---

## 5. Failure Modes and Recovery

Safe state on any failure: no open trades, no lost funds. Default to HALT.

| Failure | Detection | Response | Recovery |
| --- | --- | --- | --- |
| Redis unavailable | Health check 1s | Pause all trading | Auto-reconnect, resume when consistent |
| OpenRouter timeout | &gt; 3s | Rule-based only; LLM weight 0 | Retry, backoff; alert if &gt; 5 min |
| Polymarket API stale | Last update &gt; 30s | Halt trading | Resume when fresh |
| Wallet nonce | Rejection/timeout | Queue, nonce resync | Retry, max 3 then alert |
| Cascading agent failures | 3x consecutive fail | Safe mode | Manual restart or 15 min cooldown |
| Price feed disconnect | Heartbeat miss &gt; 5s | Backup or halt | Reconnect, 3 healthy heartbeats |
| Unexpected drawdown | 24h loss &gt; 5% | Safe mode | Manual review |
| LLM hallucination | Validation/anomaly fail | LLM weight 0 | Log, investigate, re-enable after stable window |
| Learning divergence | Win rate drop / weight drift | Freeze learning; revert weights | Circuit breakers; manual or N stable trades |

---

## 6. Non-Functional Requirements

| Category | Requirement | Details |
| --- | --- | --- |
| Performance | &lt; 500ms critical path | Per decision cycle (§3.2) |
| Performance | Up to 288 trades/day | 1 per 5-min cycle |
| Security | No custody; encrypted keys; execution audit | Env/keystore; no commit of keys |
| Scalability | Modular agents; cloud-agnostic | Plugin interface; Docker |
| Reliability | 99% uptime | 30-day rolling |
| Accessibility | CLI-first; optional Streamlit; themes | Light/dark, readability |
| Privacy | Anonymize logs | No keys/PII; configurable retention |
| Testing | 100% critical paths; &gt; 80% overall | Invocation, learning, execution safety |
| Testing | Paper trading | Min 500 simulated trades before live |

---

## 7. Development Roadmap

- **Phase 1 (Weeks 1–2):** Monte Carlo (Spec 6.2); validate edge (Strategy PRD §3); data pipeline (1.1–1.2, 1.4–1.5); Redis schema; OpenRouter (7.1). Prioritize learning validation in Monte Carlo.
- **Phase 2 (Weeks 3–5):** TA (2.1–2.2), Risk (3.x), Executor (4.x); paper mode; backtester (6.1 or 6.1a). Inter-agent invocation testing.
- **Phase 3 (Weeks 5–6):** 500+ then extend toward 1,000+ paper trades; learning improvements; stress failure modes; Docker/monitoring; go/no-go.
- **Phase 4 (Weeks 7–10):** Week 8: deploy with minimal capital (e.g. $100) after gates; rolling optimization (6.3); optional Narrative (5).
- **Post-launch:** ML/LSTM, regime (6.4), multi-asset, LLM optimization, coding agent (experimental). OpenClaw only if needed for chat-based monitoring.

---

## 8. Risks and Mitigations

| Risk | Likelihood | Impact | Mitigation |
| --- | --- | --- | --- |
| Edge does not exist after costs | Medium | Critical | Monte Carlo Phase 1; kill if no break-even |
| Insufficient liquidity | Medium | High | Strategy PRD §4; auto-scaling; diversify |
| Volatility / flash crashes | High | Medium | Small size, circuit breaker, abstinence |
| Polymarket API changes | Low | High | Versioned integrations; adapter pattern |
| LLM cost overrun | Medium | Medium | Strategy PRD §3.3; downgrade; alerts |
| OpenRouter downtime | Low | Medium | Rule-based fallback; multi-provider |
| Hardware failure (24/7) | Medium | Medium | Reliable host; watchdogs; backups; cloud failover |
| Over-reliance on learning | Medium | High | Circuit breakers; bounded updates; revert |
| Regulatory | Low | High | No financial advice; no guarantees; geo-compliance |
| Bot as large participant | Low | High | Liquidity cap; impact estimation |
| Social signal latency | High | Medium | Narrative optional; zero weight until validated |

---

## 9. Appendix

### 9.1 Redis Key Schema (Draft)

| Key Pattern | Type | Written By | Read By |
| --- | --- | --- | --- |
| market:{id}:odds | Hash | Data Pipeline | All agents |
| market:{id}:liquidity | String | Data Pipeline | Risk, Executor |
| price:btc:1m | Sorted Set (ts) | Data Pipeline | TA |
| signal:ta:{market_id} | Hash | TA | Executor |
| signal:narrative:{market_id} | Hash | Narrative | Executor |
| risk:portfolio | Hash | Risk Manager | Executor |
| trade:log:{trade_id} | Hash | Executor | Meta-Learner |
| learner:weights:current | Hash | Meta-Learner | Executor, Monitoring |
| learner:weights:history | List | Meta-Learner | Monitoring, Research |
| learner:baseline | Hash | Meta-Learner | Monitoring |
| learner:health | Hash | Meta-Learner | Monitoring, Risk |
| system:health:{agent} | String (heartbeat) | All agents | Monitoring |

### 9.2 Configuration Parameters (Defaults)

| Parameter | Default | Description |
| --- | --- | --- |
| max_position_pct | 0.3% | Max position % of capital |
| max_position_pct_hard_cap | 0.5% | Hard cap |
| daily_loss_cap_pct | 3% | Daily loss before halt |
| consecutive_loss_cooldown | 5 losses / 15 min | Pause after N losses |
| min_confidence_threshold | 0.58 | Min aggregated confidence to trade |
| min_market_liquidity | $5,000 | Min liquidity within 2% of mid |
| max_liquidity_pct | 1% | Max position % of liquidity |
| max_slippage_pct | 1% | Max acceptable slippage |
| stale_data_threshold | 30s | Halt if data older |
| drawdown_circuit_breaker | 5% | 24h drawdown → safe mode |
| llm_daily_spend_caps | $1.00/feature | Per-feature daily LLM caps (narrative, regime_bias, attribution, filter, default); unknown feature → default |
| learning_window_trades | 250 | Optimization window |
| learning_update_interval | 50 trades | Bounded weight update frequency |
| learning_max_weight_delta | 0.05 | Max per-update weight change |

### 9.3 Architecture Diagram (Agent Flows + Invocation)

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

### 9.4 Glossary

- **Binary market:** Two outcomes (e.g. BTC &gt; $X at T: Yes/No).
- **Abstinence:** Skip trade cycle when confidence below threshold.
- **Signal fusion:** Combine agent signals into one decision (weighted voting).
- **Safe mode:** No new trades; triggered by failures or drawdown.
- **Edge:** Win rate minus break-even; profitability over many trades.
- **Kelly criterion:** Optimal bet size from edge and odds.
- **OpenRouter:** LLM routing service, multiple models, one API.

---

END OF ARCHITECTURE PRD
