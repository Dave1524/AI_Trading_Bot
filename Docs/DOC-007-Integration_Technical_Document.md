# PolyScalper AI — Integration Technical Document

**Purpose:** System-level view of how components connect, data flows, and failure cascades. Bridges PRDs/specs and implementation.

**References:** [SPEC-000](./Architecture_Specs/SPEC-000-architecture-foundation.md), [DOC-002 Architecture PRD](./DOC-002-PolyScalper_Architecture_PRD.md), [DOC-003 Strategy PRD](./DOC-003-PolyScalper_Strategy_PRD.md).

---

## 1. System Overview

PolyScalper is a multi-agent trading system. Agents communicate **only via Redis** (pub/sub + key/value). No in-process direct calls. All external integrations (Polymarket, OpenRouter, price feeds) are accessed by specific agents; others consume data from Redis.

```
┌─────────────────────────────────────────────────────────────────────────────────┐
│                           EXTERNAL SYSTEMS                                        │
├──────────────┬──────────────────┬──────────────────┬─────────────────────────────┤
│ Polymarket   │ Price Feeds      │ OpenRouter       │ Polygon RPC                 │
│ (CLOB/subgraph)│ (Binance/Bybit) │ (LLM routing)   │ (TheGraph, chain)           │
└──────┬───────┴────────┬─────────┴────────┬────────┴─────────────┬───────────────┘
       │                │                  │                      │
       ▼                ▼                  │                      ▼
┌──────────────────────────────────────────────────────────────────────────────────┐
│                              REDIS (message bus + state)                          │
│  market:{id}:odds │ market:{id}:liquidity │ price:btc:1m │ signal:* │ risk:* │ ... │
└──────┬───────────────────────────────────────────────────────────────────────────┘
       │
       ▼
┌──────────────────────────────────────────────────────────────────────────────────┐
│                               AGENTS (read/write Redis)                           │
│  Data Pipeline  →  TA  →  Risk  →  Executor  (critical path, sync)                │
│  Narrative (async)  │  Meta-Learner (async)  │  Monitoring (read-only)            │
└──────────────────────────────────────────────────────────────────────────────────┘
```

---

## 2. Critical Path (Sync)

The critical path is the synchronous decision pipeline. **Total budget: &lt; 500ms.** If exceeded, the cycle is skipped (abstain).

```
┌──────────────┐     ┌──────────────┐     ┌──────────────┐     ┌──────────────┐
│ Data         │     │ Technical    │     │ Risk         │     │ Executor     │
│ Pipeline     │────▶│ Analyst      │────▶│ Manager      │────▶│              │
│              │     │ (TA)         │     │              │     │              │
└──────────────┘     └──────────────┘     └──────────────┘     └──────────────┘
       │                     │                     │                     │
       │ writes              │ reads price,        │ reads risk,         │ reads signals,
       │ market:*,           │ odds; writes        │ writes              │ risk, learner;
       │ price:*             │ signal:ta:*         │ risk:portfolio      │ writes trade:log
       ▼                     ▼                     ▼                     ▼
   ┌─────────────────────────────────────────────────────────────────────────────┐
   │                              REDIS                                            │
   └─────────────────────────────────────────────────────────────────────────────┘
```

**Latency budget (sum &lt; 500ms):**

| Step | Component | Latency | Fallback |
|------|-----------|---------|----------|
| 1 | Price feed ingestion | &lt; 50ms (async) | Halt if &gt; 30s stale |
| 2 | TA indicator calc | &lt; 100ms | Reduced indicator set |
| 3 | Redis state read | &lt; 10ms | Last known values |
| 4 | Risk check | &lt; 50ms | REJECT |
| 5 | Signal fusion + decision | &lt; 100ms | Abstain if incomplete |

**Latency overrun and data feed failure:** On critical-path latency overrun or data feed failure (e.g. staleness &gt; 30s), the system **skips the cycle** or **abstains** (no new trades). Data Pipeline sets `system:data_stale`; TA, Risk, and Executor all check it and skip or veto. Optional redundant price source is post-MVP (DOC-017).

---

## 3. Sequence Diagram: One Decision Cycle

```mermaid
sequenceDiagram
    participant DP as Data Pipeline
    participant R as Redis
    participant TA as Technical Analyst
    participant Risk as Risk Manager
    participant Exec as Executor
    participant CLOB as Polymarket CLOB

    DP->>R: write market:{id}:odds, market:{id}:liquidity, price:btc:1m
    DP->>R: write system:health:pipeline

    Note over TA,R: TA polls or subscribes to price/market updates
    TA->>R: read price:*, market:*
    TA->>R: write signal:ta:{market_id}

    Risk->>R: read signal:ta:*, market:{id}:liquidity, trade history
    Risk->>R: write risk:portfolio (approved|veto)

    Exec->>R: read signal:ta:*, risk:portfolio, learner:weights:current
    alt risk:approved AND confidence > 0.58 AND edge > cost
        Exec->>CLOB: create, sign, submit order (or log in paper mode)
        Exec->>R: write trade:log:{trade_id}
    else risk:veto OR confidence <= 0.58 OR edge <= cost
        Exec->>R: (abstain; no order)
    end

    Exec->>R: write system:health:executor
```

---

## 4. Async Enrichment Paths

These agents run **off the critical path**. They write to Redis; the pipeline reads from cache. LLM and Narrative must **never** block the sync path.

| Agent | Trigger | Writes | Read By |
|-------|---------|--------|---------|
| **Narrative** | Periodic / event | `signal:narrative:{market_id}` | Executor (optional; weight 0 until validated) |
| **Meta-Learner** | Trade log update | `learner:weights:current`, `learner:health`, etc. | Executor, Risk, Monitoring |
| **Monitoring** | Poll | — | Reads `system:health:*`, `learner:*`, trade log |

```
     ┌─────────────┐                    ┌─────────────┐
     │ Narrative   │ ──OpenRouter──▶    │ Redis       │
     │ (async)     │   (LLM)            │ signal:narrative:*
     └─────────────┘                    └──────┬──────┘
                                               │
     ┌─────────────┐     trade:log:*     ┌─────▼─────┐
     │ Executor    │ ──────────────────▶ │ Meta-     │
     │             │                     │ Learner   │
     └──────┬──────┘                     └─────┬─────┘
            │                                  │ learner:weights:*
            │◀─────────────────────────────────┘
            │ (Executor reads weights for fusion)
```

---

## 5. Integration Map (External Systems)

| External System | Used By | Purpose | Failure Behavior |
|-----------------|---------|---------|------------------|
| **Polymarket CLOB** | Executor (SPEC-004) | Create, sign, submit, cancel orders | Remain in paper mode if signing invalid |
| **Polymarket / TheGraph** | Data Pipeline (SPEC-001) | Odds, liquidity, resolution | Stale &gt; 30s → halt trading |
| **Price feeds** (Binance/Bybit/Chainlink) | Data Pipeline | Real-time BTC/ETH prices | Disconnect → backup or halt; 3 healthy heartbeats to resume |
| **Polygon RPC** | Data Pipeline | TheGraph subgraph, chain reads | Dependency for Polymarket data |
| **OpenRouter** | TA (regime), Narrative, Meta-Learner (reflection) | LLM routing | Timeout &gt; 3s → rule-based fallback; LLM weight 0; alert if unreachable &gt; 5 min |
| **User wallet** | Executor | Sign orders (EIP-712) | Nonce error → retry max 3 then alert |

---

## 6. Redis Key Flow (Data Flow)

```
WRITERS                                    READERS
─────────────────────────────────────────────────────────────────────────
Data Pipeline   →  market:{id}:odds         →  All agents
Data Pipeline   →  market:{id}:liquidity    →  Risk, Executor
Data Pipeline   →  price:btc:1m (etc.)      →  TA
Data Pipeline   →  system:health:pipeline   →  Monitoring

TA             →  signal:ta:{market_id}     →  Executor
Narrative      →  signal:narrative:{market_id} →  Executor (optional)
Risk           →  risk:portfolio            →  Executor
Executor       →  trade:log:{trade_id}      →  Meta-Learner
Meta-Learner   →  learner:weights:current   →  Executor
Meta-Learner   →  learner:health            →  Monitoring, Risk
All agents     →  system:health:{agent}     →  Monitoring
```

---

## 7. Failure Cascade

| Failure | Detection | Response | Recovery |
|---------|-----------|----------|----------|
| **Redis down** | Health check within 1s | Pause all trading | Auto-reconnect; resume when consistent |
| **OpenRouter timeout** (&gt; 3s) | Call timeout | Rule-based only; LLM weight 0 | Retry with backoff; alert if unreachable &gt; 5 min |
| **Polymarket API stale** | Last update &gt; 30s | Halt trading | Resume when fresh |
| **Price feed disconnect** | Heartbeat miss &gt; 5s | Backup or halt | 3 healthy heartbeats before resume |
| **Wallet nonce rejection** | CLOB/wallet error | Queue, nonce resync | Retry max 3 then alert |
| **24h drawdown &gt; 5%** | Risk evaluation | Safe mode (no new trades) | Manual review |
| **Cascading agent failures** (3×) | Monitoring | Safe mode | Manual restart or 15 min cooldown |
| **Learning divergence** | Win rate drop / weight drift | Freeze learning; revert weights | Manual or N stable trades to re-enable |

**Safe state on any failure:** No open trades, no lost funds; default to HALT.

---

## 8. Paper vs Live Mode

| Mode | Critical Path | Executor Behavior | CLOB Submit |
|------|---------------|-------------------|-------------|
| **Paper** | Full pipeline | Log order intent | No |
| **Live** | Full pipeline | Place orders | Yes |

**Gate:** System remains in paper mode until CLOB/signing validated end-to-end and 500+ paper trades pass STRAT-003 gate (break-even, Monte Carlo 95th %ile).

---

## 9. Document References

| Topic | Document |
|-------|----------|
| Redis key schema, config, failure table | [SPEC-000](./Architecture_Specs/SPEC-000-architecture-foundation.md) |
| Data Pipeline | [SPEC-001](./Architecture_Specs/SPEC-001-data-acquisition-pipeline.md) |
| TA, Risk, Executor, Narrative, Learner | SPEC-002 through SPEC-006 |
| OpenRouter | [SPEC-007](./Architecture_Specs/SPEC-007-openrouter-integration.md) |
| Infrastructure | [SPEC-008](./Architecture_Specs/SPEC-008-infrastructure-deployment.md) |
| Strategy signal contract | [DOC-003 Strategy PRD](./DOC-003-PolyScalper_Strategy_PRD.md) §2 |
