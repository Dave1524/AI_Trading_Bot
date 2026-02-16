# PolyScalper AI — Architecture Overview

**Purpose:** High-level architecture; references SPEC-000 (foundation) and SPEC-001–SPEC-008.  
**References:** DOC-002 Architecture PRD, DOC-004 Development Plan.

---

## 1. Agent Diagram

```
                    ┌─────────────────┐
                    │  Data Pipeline  │  (SPEC-001)
                    │  Odds, prices   │
                    └────────┬────────┘
                             │
              ┌──────────────┼──────────────┐
              ▼              ▼              ▼
       ┌──────────┐   ┌──────────┐   ┌──────────┐
       │    TA    │   │ Narrative│   │  Risk    │  (SPEC-002, 005, 003)
       │ Wyckoff  │   │  (LLM)   │   │  Veto    │
       └────┬─────┘   └────┬─────┘   └────┬─────┘
            │              │              │
            └──────────────┼──────────────┘
                           ▼
                    ┌─────────────┐
                    │  Executor   │  (SPEC-004)
                    │ Order/log   │
                    └──────┬──────┘
                           │
                    ┌──────▼──────┐
                    │   Meta-     │  (SPEC-006)
                    │  Learner    │
                    └─────────────┘
```

---

## 2. Specs

| Spec | Component | Description |
|------|-----------|-------------|
| SPEC-000 | Foundation | Redis schema, contracts, config, failure modes |
| SPEC-001 | Data Pipeline | Polymarket odds, Binance price feed |
| SPEC-002 | TA Agent | Wyckoff patterns, indicators |
| SPEC-003 | Risk Manager | Position sizing, loss caps, drawdown |
| SPEC-004 | Executor | Signal fusion, CLOB adapter, trade log |
| SPEC-005 | Narrative Agent | LLM sentiment (async) |
| SPEC-006 | Meta-Learner | Weight calibration, Monte Carlo |
| SPEC-007 | OpenRouter | LLM routing, cost cap |
| SPEC-008 | Infrastructure | Docker, dashboard, alerts |

---

## 3. Redis Schema (SPEC-000)

| Key Pattern | Type | Writer | Reader |
|-------------|------|--------|--------|
| `market:{id}:odds` | Hash | Data Pipeline | TA, Executor |
| `market:{id}:liquidity` | String | Data Pipeline | Risk |
| `price:btc:1m` | Sorted Set | Data Pipeline | TA |
| `system:data_stale` | String | Data Pipeline | Risk, Executor |
| `signal:ta:{market_id}` | Hash | TA | Executor |
| `signal:narrative:{market_id}` | Hash | Narrative | Executor |
| `risk:portfolio` | Hash | Risk | Executor |
| `trade:log:{trade_id}` | Hash | Executor | Risk, Learner |
| `learner:weights:current` | Hash | Learner | Executor |
| `learner:health` | String | Learner | Dashboard |
| `system:health:{agent}` | String (TTL) | All agents | Dashboard |

---

## 4. Critical Path

**Sync path (< 500ms):** Data → TA → Risk → Executor.  
**Async:** Narrative, Meta-Learner, OpenRouter (never on critical path).
