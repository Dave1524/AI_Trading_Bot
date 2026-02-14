# SPEC-001: Data Acquisition Pipeline

> **Status:** Draft
> **Author:** PolyScalper Team
> **Date:** 2026-02-14
> **PRD Reference:** [DOC-002 PolyScalper Architecture PRD](../DOC-002-PolyScalper_Architecture_PRD.md) §4.1 (Feature 1)

---

## 1. Context & Goal

The Data Acquisition Pipeline is the single source of market data and shared Redis state for all agents. It must provide Polymarket odds/liquidity/resolution via TheGraph, real-time crypto prices via WebSocket (with staleness handling), an explicit Redis key schema for agent read/write, and liquidity monitoring. Validating Polymarket and feed integrations early de-risks the timeline. Optional: social sentiment (X/Telegram) interface ready for MVP but can ship without active scraping.

---

## 2. Scope

### In Scope

- Polymarket API/subgraph integration for odds, liquidity, resolution (TheGraph on Polygon).
- WebSocket crypto prices (Binance/Bybit/Chainlink); staleness halt if data > 30s old.
- Redis memory store with explicit key schema for all pipeline writes (and agent reads per SPEC-000).
- Liquidity monitoring with min-liquidity config (e.g. > $5K within 2% of mid).
- Market universe: config (market IDs) or Polymarket active 1–5 min BTC/ETH markets; implementation-defined.
- Optional: social sentiment (X/Telegram) interface ready; active scraping can be deferred (low priority MVP).

### Out of Scope

- TA indicator computation (SPEC-002).
- Risk or execution logic (SPEC-003, SPEC-004).
- OpenRouter or LLM calls (SPEC-007); only data and Redis writes.

---

## 3. Functional Requirements

| ID | Requirement | Priority | Notes |
|----|-------------|----------|-------|
| FR-01 | Ingest Polymarket odds, liquidity, and resolution via TheGraph subgraph on Polygon RPC | Must | Spec 1.1; 2 weeks effort |
| FR-02 | Ingest WebSocket crypto prices (Binance/Bybit/Chainlink); support at least one primary and optional fallback | Must | Spec 1.2; 1 week |
| FR-03 | If price or Polymarket data is older than `stale_data_threshold` (default 30s), pipeline MUST signal halt (trading stops until fresh) | Must | Per SPEC-000; halt if > 30s |
| FR-04 | Write to Redis using key schema from SPEC-000: `market:{id}:odds`, `market:{id}:liquidity`, `price:btc:1m` (and similar), plus pipeline heartbeat to `system:health:{pipeline_agent}` | Must | Spec 1.4; 1 week |
| FR-05 | Liquidity monitoring: enforce min liquidity config (e.g. > $5K within 2% of mid); expose to Risk and Executor via `market:{id}:liquidity` | Must | Spec 1.5; 0.5 weeks; depends on 1.1 |
| FR-06 | Optional: social sentiment (X/Telegram) interface ready; ship without active scraping if needed | Could | Spec 1.3; low priority MVP |

---

## 4. Non-Functional Requirements

| ID | Requirement | Target | Notes |
|----|-------------|--------|-------|
| NFR-01 | Price feed ingestion latency | < 50ms | Async streaming; per SPEC-000 latency budget |
| NFR-02 | Redis write latency | < 10ms for state updates | So downstream sync reads stay within budget |
| NFR-03 | Availability | Align with 99% uptime (SPEC-000) | Reconnect and fallback feeds per failure table |
| NFR-04 | Price feed disconnect | Heartbeat miss > 5s → backup or halt; 3 healthy heartbeats to resume | Per SPEC-000 §5 |

---

## 5. Data Model & Contracts

### Data Model

- **Redis keys written by this pipeline (per SPEC-000):**
  - `market:{id}:odds` (Hash) — read by all agents.
  - `market:{id}:liquidity` (String) — read by Risk, Executor.
  - `price:btc:1m`, `price:eth:1m` (or equivalent) — Sorted Set by timestamp; read by TA.
  - `system:health:{pipeline_agent}` (String heartbeat) — read by Monitoring.

### API Contracts

- **Polymarket / TheGraph:** Subgraph queries for market odds, liquidity, resolution. Exact endpoints and query shapes to be defined in implementation; use versioned client to handle API changes (PRD §8 risk: Polymarket API changes).
- **WebSocket price feeds:** Connect to at least one of Binance/Bybit/Chainlink; subscribe to 1m (and 5m if needed) candles or tickers for BTC/ETH. Reconnect with backoff on disconnect.

### Events / Messages

- Pipeline may publish a “data ready” or “cycle complete” event on Redis pub/sub so TA or scheduler can trigger; exact channel name is an open question (SPEC-000). Alternatively, consumers poll Redis keys.

---

## 6. Edge Cases & Error Handling

| # | Scenario | Expected Behavior |
|---|----------|-------------------|
| 1 | Polygon RPC or TheGraph timeout | Retry with backoff; if persistent, mark Polymarket data stale → halt trading per SPEC-000 |
| 2 | WebSocket disconnect | Reconnect; use backup feed if configured; if no data for > 30s, signal halt |
| 3 | Redis unavailable | Per SPEC-000: pause all trading; auto-reconnect; resume when consistent |
| 4 | Liquidity below min_market_liquidity | Write current value to `market:{id}:liquidity`; Risk/Executor enforce no trade or size cap per SPEC-003, SPEC-004 |
| 5 | New market ID from Polymarket | Dynamically create `market:{id}:odds` and `market:{id}:liquidity`; schema unchanged |

---

## 7. Acceptance Criteria

- **AC-01:** Given Polymarket subgraph is reachable, when pipeline runs a cycle, then `market:{id}:odds` and `market:{id}:liquidity` are updated for active markets within 50ms of data receipt.
- **AC-02:** Given WebSocket price feed is connected, when a new 1m close arrives, then `price:btc:1m` (or equivalent) is updated within 50ms; when last update is > 30s old, then pipeline sets state so trading is halted.
- **AC-03:** Given Redis is available, when pipeline writes any key, then key pattern and type match SPEC-000 schema.
- **AC-04:** Given min_market_liquidity is $5K and market has $4K within 2% of mid, when liquidity is evaluated, then Executor/Risk can read value and reject or cap size per their specs.
- **AC-05:** Given price feed disconnect, when heartbeat is missed for > 5s, then backup feed is used or trading is halted until 3 healthy heartbeats.

---

## 8. Test Plan

### Unit Tests

- [ ] Staleness: data older than `stale_data_threshold` is detected and reported.
- [ ] Redis key names and types match SPEC-000 for all pipeline-written keys.

### Integration Tests

- [ ] Mock TheGraph + WebSocket: pipeline writes correct keys; downstream reader sees updates.
- [ ] Simulated disconnect: reconnect and backup path trigger correctly.

### E2E Tests

- [ ] Full pipeline with real Polygon RPC (testnet or mainnet read-only) and one WebSocket feed: keys populated within latency budget.

### Manual / Exploratory

- [ ] Validate Polymarket + feed integrations early (PRD: de-risk timeline).

---

## 9. Spec Mapping

| Spec | Relationship | Details |
|------|-------------|---------|
| SPEC-000: Architecture foundation | Depends on | Uses Redis key schema, config (`stale_data_threshold`, `min_market_liquidity`), failure behavior, latency budget from SPEC-000 |
| SPEC-002: Technical analyst agent | Blocks | TA reads `price:*`, `market:{id}:odds`; SPEC-002 cannot run without pipeline populating these |
| SPEC-003: Risk management agent | Blocks | Risk reads `market:{id}:liquidity`, portfolio context; depends on pipeline for liquidity and market data |
| SPEC-004: Trader/executor agent | Blocks | Executor reads market odds/liquidity for execution decisions |
| SPEC-005: Narrative detection agent | Blocks | Narrative may use pipeline or separate social data; interface only for MVP |
| SPEC-006: Meta-learner and backtester | Blocks | Backtester needs CLOB/market data; 6.0 records orderbook/trades; pipeline feeds market context |
| SPEC-008: Infrastructure and deployment | Shares data | Monitoring reads `system:health:*` including pipeline heartbeat |

---

## 10. Open Questions

| # | Question | Owner | Status |
|---|----------|-------|--------|
| 1 | Exact TheGraph subgraph URL and query set for Polymarket on Polygon | Data / Backend | Open |
| 2 | Which WebSocket feed is primary (Binance vs Bybit vs Chainlink) and fallback order | Data | Open |
| 3 | Pub/sub channel name for “data ready” or equivalent (or poll-only) | SPEC-000 / SPEC-001 | Open |
