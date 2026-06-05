# SPEC-000: Architecture Foundation and Conventions

> **Status:** Draft
> **Author:** PolyScalper Team
> **Date:** 2026-02-14
> **PRD Reference:** [DOC-002 PolyScalper Architecture PRD](../DOC-002-PolyScalper_Architecture_PRD.md) §3, §5, §6, §9

---

## 1. Context & Goal

PolyScalper AI is a multi-agent trading system where agents communicate only via Redis (pub/sub + key/value). No in-process direct calls. This spec defines the shared architecture: agent communication protocol, Redis key schema, latency budget, failure modes and recovery, configuration defaults, and global NFRs. All feature specs (SPEC-001 through SPEC-008) depend on this foundation so that contracts (keys, events, config names) are consistent and failure behavior is unambiguous. Safe state on any failure: no open trades, no lost funds; default to HALT.

---

## 2. Scope

### In Scope

- Agent communication protocol (sync critical path, async enrichment, Redis transport).
- Latency budget table per component and fallbacks when exceeded.
- Redis key schema (key patterns, types, written-by/read-by) for all agents.
- Failure modes table: detection, response, recovery for Redis, OpenRouter, Polymarket API, wallet, price feed, drawdown, LLM, learning.
- Configuration parameter names and defaults (risk, liquidity, learning, LLM, etc.).
- Global non-functional requirements (performance, security, reliability, testing).
- Glossary terms (binary market, abstinence, signal fusion, safe mode, edge, Kelly, OpenRouter).
- Brief roadmap and risk summary (for project context; details in PRD §7, §8).

### Out of Scope

- Implementation of any specific agent (see SPEC-001–SPEC-008).
- Strategy signal contract and cost model (Strategy PRD §1–§5).
- API or client details for Polymarket, OpenRouter, or price feeds (covered in feature specs).

---

## 3. Functional Requirements

| ID | Requirement | Priority | Notes |
|----|-------------|----------|-------|
| FR-01 | All agents MUST use Redis pub/sub for events and invocation; key/value for shared state; no in-process direct calls | Must | Message-driven for 24/7 autonomy and loose coupling |
| FR-02 | Critical path MUST be Data Ingestion → TA → Risk Manager → Executor (sync); LLM and Narrative MUST be async only | Must | LLM calls never on critical path |
| FR-03 | When critical path exceeds 500ms total, system MUST skip cycle (abstain) to preserve reliability | Must | Per §3.2 |
| FR-04 | On any defined failure (Redis down, API stale, drawdown, etc.), system MUST enter safe state: no new trades | Must | Per §5 |
| FR-05 | All agents MUST write heartbeat to `system:health:{agent}`; monitoring reads these | Must | Per §9.1 |
| FR-06 | Config parameters MUST use the canonical names and defaults defined in this spec (§9.2) | Should | Env or config file; no commit of secrets |
| FR-07 | Hardware benchmark script and doc of expected latencies MUST be provided | Should | Validate latency budget |

---

## 4. Non-Functional Requirements

| ID | Requirement | Target | Notes |
|----|-------------|--------|-------|
| NFR-01 | Critical path latency | < 500ms per decision cycle | Per §3.2; sum of sync components |
| NFR-02 | System uptime | 99% (30-day rolling) | Per §6 |
| NFR-03 | Throughput | Up to 288 trades/day | 1 per 5-min cycle |
| NFR-04 | Security | No custody; encrypted keys; execution audit; no keys in repo | Env/keystore |
| NFR-05 | Scalability | Modular agents; cloud-agnostic; plugin interface; Docker | Per §6 |
| NFR-06 | Accessibility | CLI-first; optional Streamlit; light/dark themes | Readability |
| NFR-07 | Privacy | Anonymize logs; no keys/PII; configurable retention | Per §6 |
| NFR-08 | Test coverage | 100% critical paths; > 80% overall | Invocation, learning, execution safety |
| NFR-09 | Paper trading gate | Min 500 simulated trades; CLOB/signing validated; Monte Carlo break-even per Strategy PRD §3 | Per §6; consolidated |

---

## 5. Data Model & Contracts

### Data Model

Redis key schema (authoritative). All agents MUST use these key patterns; types and writers/readers are contractual.

| Key Pattern | Type | Written By | Read By |
|-------------|------|-------------|---------|
| `market:{id}:odds` | Hash | Data Pipeline | All agents |
| `market:{id}:liquidity` | String | Data Pipeline | Risk, Executor |
| `price:btc:1m` (and similar) | Sorted Set (ts) | Data Pipeline | TA |
| `signal:ta:{market_id}` | Hash | TA | Executor |
| `signal:narrative:{market_id}` | Hash | Narrative | Executor |
| `risk:portfolio` | Hash | Risk Manager | Executor |
| `trade:log:{trade_id}` | Hash | Executor | Risk, Meta-Learner |
| `learner:weights:current` | Hash | Meta-Learner | Executor, Monitoring |
| `learner:weights:history` | List | Meta-Learner | Monitoring, Research |
| `learner:baseline` | Hash | Meta-Learner | Monitoring |
| `learner:health` | Hash | Meta-Learner | Monitoring, Risk |
| `system:health:{agent}` | String (heartbeat) | All agents | Monitoring |

### 5.1 Redis Key Schemas (Canonical Fields)

Minimal fields for cross-spec contracts. Implementations may add fields; these are required.

| Key | Required Fields | Notes |
|-----|-----------------|-------|
| `risk:portfolio` | status (approved\|veto), max_size_pct, reason, timestamp | Executor parses status; reason = daily_cap, cooldown, drawdown, size_cap, liquidity |
| `trade:log:{trade_id}` | market_id, direction, size, outcome (win\|loss\|abstain), pnl_pct, timestamp_placed, expected_cost_bps, realized_cost_bps | Risk reads for PnL; Learner reads for weights |
| `signal:narrative:{market_id}` | bias (YES\|NO\|neutral), confidence, timestamp | Executor optional; weight 0 until validated |

### 5.2 Orchestration

- **Cycle cadence:** 5 minutes (configurable). One decision cycle per cadence.
- **Trigger:** Poll-based MVP. Data Pipeline writes keys; TA polls (or subscribes to `cycle:start`). Alternatively: Pipeline publishes `cycle:data_ready` → TA runs → TA publishes `cycle:ta_ready` → Risk runs → Risk publishes `cycle:risk_ready` → Executor runs.
- **Event names (canonical):** `cycle:data_ready`, `cycle:ta_ready`, `cycle:risk_ready`. Implementations may use polling if events are deferred.
- **Heartbeat interval:** 1s default. Feature specs may override for lightweight agents.

### 5.3 Cold Start

When `learner:weights:current` is empty (no trades yet): Executor uses default weights TA=1.0, Narrative=0, Learner=0. Meta-Learner populates after first `learning_update_interval` trades.

### API Contracts

No HTTP API is defined in this spec; agents interact only via Redis. External APIs (Polymarket, OpenRouter, price feeds) are specified in SPEC-001, SPEC-004, SPEC-007.

### Events / Messages

- **Transport:** Redis pub/sub for events and invocation.
- **Critical path events (conceptual):** Data Pipeline publishes `cycle:data_ready` → TA runs → TA publishes `cycle:ta_ready` → Risk runs → Risk publishes `cycle:risk_ready` → Executor runs. Poll-based MVP acceptable.
- **Async:** Narrative Detection, LLM reasoning, Meta-Learner write to Redis; pipeline reads from cache.

---

## 6. Edge Cases & Error Handling

| # | Scenario | Expected Behavior |
|---|----------|-------------------|
| 1 | Redis unavailable | Health check within 1s; pause all trading; auto-reconnect; resume when consistent |
| 2 | OpenRouter timeout (> 3s) | Rule-based only; LLM weight 0; retry with backoff; alert if unreachable > 5 min |
| 3 | Polymarket API stale (last update > 30s) | Halt trading; resume when fresh |
| 4 | Wallet nonce rejection/timeout | Queue; nonce resync; retry max 3 then alert |
| 5 | Cascading agent failures (3x consecutive) | Safe mode; manual restart or 15 min cooldown |
| 6 | Price feed disconnect (heartbeat miss > 5s) | Use backup or halt; reconnect; require 3 healthy heartbeats before resume |
| 7 | Unexpected drawdown (24h loss > 5%) | Safe mode; manual review |
| 8 | LLM hallucination / validation anomaly | LLM weight 0; log; investigate; re-enable after stable window |
| 9 | Learning divergence (win rate drop / weight drift) | Freeze learning; revert weights; circuit breakers; manual or N stable trades to re-enable |

---

## 7. Acceptance Criteria

- **AC-01:** Given Redis is down, when any agent performs a health check, then trading is paused and no new orders are sent.
- **AC-02:** Given a decision cycle, when the sum of sync steps (price read, TA, Redis read, risk check, signal fusion) exceeds 500ms, then the cycle is skipped (abstain) and no order is placed.
- **AC-03:** Given any agent starts, when it runs, then it writes a heartbeat to `system:health:{agent}` at an interval defined by the feature spec.
- **AC-04:** Given configuration is loaded, when an agent reads risk or learning limits, then it uses parameter names from §9.2 (e.g. `max_position_pct_hard_cap`, `daily_loss_cap_pct`).
- **AC-05:** Given 24h rolling loss exceeds 5%, when risk or monitoring evaluates, then system enters safe mode (no new trades) until manual review.

---

## 8. Test Plan

### Unit Tests

- [ ] Config loader returns correct defaults for all parameters in §9.2.
- [ ] Latency budget math: sum of sync components never exceeds 500ms in test harness.

### Integration Tests

- [ ] Redis disconnect/reconnect: agents pause and resume without placing orders during outage.
- [ ] Simulated critical path > 500ms results in abstain (no Executor call).

### E2E Tests

- [ ] Full pipeline with mock Redis: heartbeat keys present for each agent after one cycle.

### Manual / Exploratory

- [ ] Run hardware benchmark script and document expected latencies per environment.

---

## 9. Spec Mapping

| Spec | Relationship | Details |
|------|-------------|---------|
| SPEC-001: Data acquisition pipeline | Blocks | Data Pipeline implements keys `market:*`, `price:*` and heartbeat; all other specs depend on SPEC-000 + SPEC-001 for data |
| SPEC-002: Technical analyst agent | Depends on | TA reads from Redis keys defined here; writes `signal:ta:*` |
| SPEC-003: Risk management agent | Depends on | Risk reads portfolio/data; writes `risk:portfolio`; enforces config from this spec |
| SPEC-004: Trader/executor agent | Depends on | Executor reads signals, risk, learner weights; writes `trade:log:*`; obeys latency and failure behavior |
| SPEC-005: Narrative detection agent | Depends on | Narrative writes `signal:narrative:*`; async only |
| SPEC-006: Meta-learner and backtester | Depends on | Learner reads `trade:log:*`; writes `learner:*`; uses config params and circuit breakers from this spec |
| SPEC-007: OpenRouter integration | Depends on | OpenRouter wrapper used by TA, Narrative, Learner; fallback and alert behavior per §5 |
| SPEC-008: Infrastructure and deployment | Depends on | Docker/monitoring deploy all agents; dashboard reads `system:health:*`, `learner:*`, etc. |

All feature specs depend on SPEC-000 for protocol, key schema, failure table, and config defaults.

---

## 10. Open Questions

| # | Question | Owner | Status |
|---|----------|-------|--------|
| 1 | Exact heartbeat interval (e.g. 1s vs 5s) for `system:health:{agent}` | Infra / Agent owners | Resolved: 1s default per §5.2 |
| 2 | Formal event names for pub/sub (e.g. `signal:ready` vs `ta:signal:ready`) | SPEC-002, SPEC-004 | Resolved: `cycle:data_ready`, `cycle:ta_ready`, `cycle:risk_ready` per §5.2 |
| 3 | Whether to version Redis key namespace (e.g. `v1:market:{id}:odds`) for future migrations | Architecture | Deferred to post-MVP |

---

## Appendix: Configuration Parameters (Defaults)

| Parameter | Default | Description |
|-----------|---------|-------------|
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
| learner_weight_default_ta | 1.0 | Default TA weight when learner empty (cold start) |
| learner_weight_default_narrative | 0.0 | Default Narrative weight |
| learner_weight_default_learner | 0.0 | Default Learner weight until populated |

## Appendix: Latency Budget (from PRD §3.2)

| Component | Latency | Sync/Async | Fallback |
|-----------|---------|------------|----------|
| Price feed ingestion | < 50ms | Async streaming | Stale check; halt if > 30s old |
| TA indicator calc | < 100ms | Sync | Reduced indicator set |
| Redis state read | < 10ms | Sync | Last known values |
| Risk check | < 50ms | Sync | REJECT |
| Signal fusion + decision | < 100ms | Sync | Abstain if incomplete |
| On-chain execution | < 3000ms | Async (fire) | Retry, nonce management |
| LLM reasoning | < 2000ms | Async | Rule-based fallback |
| Narrative analysis | < 5000ms | Async (periodic) | Skip; weight = 0 |

## Appendix: Glossary

- **Binary market:** Two outcomes (e.g. BTC > $X at T: Yes/No).
- **Abstinence:** Skip trade cycle when confidence below threshold.
- **Signal fusion:** Combine agent signals into one decision (weighted voting).
- **Safe mode:** No new trades; triggered by failures or drawdown.
- **Edge:** Win rate minus break-even; profitability over many trades.
- **Kelly criterion:** Optimal bet size from edge and odds.
- **OpenRouter:** LLM routing service, multiple models, one API.
