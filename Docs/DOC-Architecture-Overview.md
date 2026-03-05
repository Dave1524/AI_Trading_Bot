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

---

## 5. Signal → trade flow (following activity)

Each **cycle** (default 5 minutes), agents run in order; Executor only acts when all are satisfied:

| Step | Redis / check | Blocker if missing / failed |
|------|----------------|-----------------------------|
| 1. Pipeline | Writes `pipeline:active_market_ids`, `pipeline:lifecycle`, `system:data_stale` | No markets → TA/Executor have nothing to process. Stale=1 → all agents skip. |
| 2. Lifecycle | Executor reads `pipeline:lifecycle`; **state must be `trading`** | `waiting` or `transitioning` (T-30s) → Executor skips cycle (no new orders). |
| 3. Risk | Executor reads `risk:portfolio` (status, max_size_pct) | status=veto → no orders. max_size_pct=0 → size=0 unless `paper_dev_min_ticket_usd` set. |
| 4. TA | Writes `signal:ta:{market_id}` (probability, confidence, ev_after_costs_bps, setup_id) | No signal or abstain → Executor skips that market. |
| 5. Executor | Fuses TA + Narrative, applies min_confidence_threshold and consumption rule (ev_after_costs_bps > min_edge_buffer_bps) | Abstain or EV below buffer → no order. Then places (paper/live) and writes `trade:log:{trade_id}`. |

**Diagnostic:** From project root, run  
`python scripts/diagnose_signal_chain.py`  
(or `.venv/bin/python scripts/diagnose_signal_chain.py`) to snapshot the chain from Redis and see blockers (no markets, lifecycle not trading, risk veto, size 0, or no TA signal).
