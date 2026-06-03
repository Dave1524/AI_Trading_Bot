# Hyperliquid Sprint — Component Architecture

**Status:** Living document. Updated as PRs land. **Created:** 2026-03-04

---

## 1. Purpose and Scope

The Hyperliquid sprint builds a real-time perpetuals trading adapter on top of the existing PolyScalper infrastructure. It is a **parallel track** — independent of the Polymarket agents, sharing only `src/domain/`, `src/redis_layer/`, and the `system:data_stale` safety key.

**Goal:** Stable WebSocket feed → canonical domain events → Redis streams → HL-specific TA + Risk + Executor pipeline capable of placing and managing perpetual orders on Hyperliquid DEX.

---

## 2. Full Component Pipeline

```
Hyperliquid Exchange
  │
  │  WebSocket (wss://api.hyperliquid.xyz/ws)
  ▼
WsClient  [src/venues/hyperliquid/ws_client.py]
  │  Responsibilities:
  │    - Maintain persistent async WS connection
  │    - Exponential backoff on disconnect (cap: 60s)
  │    - Re-subscribe to channels on reconnect
  │    - Pass raw JSON messages to FeedParser
  │
  ▼
FeedParser  [src/venues/hyperliquid/feed_parser.py]
  │  Responsibilities:
  │    - Decode raw WS payload → domain event dataclass
  │    - Apply SystemClock.align(exchange_ts_ms) to normalise timestamps
  │    - Emit: Trade, L2Book, Candle, Funding, OI, Fill, OrderAck
  │    - Drop or log malformed messages (never crash the feed loop)
  │
  ▼
StreamWriter  [src/venues/hyperliquid/stream_writer.py]
  │  Responsibilities:
  │    - Write domain events to Redis Streams via redis_layer.operations
  │    - Key schema: hl:stream:{symbol}:{event_type}  (e.g. hl:stream:BTC:trade)
  │    - Trim streams to configured max length (default: 10 000 entries)
  │    - Update SystemClock from each event's exchange_ts; call skew_ok()
  │
  ▼
Redis Streams  (shared redis_layer — same instance as Polymarket)
  │
  ├──▶ HL TA Agent  [src/agents/hl_ta_agent.py]
  │      Reads: hl:stream:{symbol}:trade, hl:stream:{symbol}:l2book
  │      Writes: hl:signal:ta:{symbol}
  │      SLA: < 100ms
  │
  ├──▶ HL Risk Agent  [src/agents/hl_risk_agent.py]
  │      Reads: hl:signal:ta:{symbol}, hl:position:{symbol}
  │      Writes: hl:risk:portfolio
  │      Enforces: position size caps, daily loss cap, liquidation proximity guard
  │
  └──▶ HL Executor  [src/agents/hl_executor_agent.py]
         Reads: hl:signal:ta:{symbol}, hl:risk:portfolio
         Writes: hl:trade:log:{trade_id}, hl:position:{symbol}
         Via: HLOrderClient → Hyperliquid CLOB (EIP-712 signed)
```

**Goal-aware gates (HL Sprint 2, 2026-06-03).** `HLExecutorAgent` owns the session-drawdown auto-pause: it captures a per-UTC-day equity baseline on the first fill and, each cycle, sets `hl:executor:paused` (TTL → midnight UTC) when equity drops ≥ `session_drawdown_pause_pct` (2%) of capital from that baseline; `HLRiskAgent` vetoes new entries while paused (reject reason `executor_paused`) — open-position exits never traverse risk. `HLRiskAgent` also rejects a proposed entry whose size exceeds `position_size_anomaly_multiplier` (3×) the rolling `position_size_anomaly_window` (50) median of approved sizes (reject reason `position_size_anomaly`). `HLTAAgent` raises its effective confidence threshold by `contrarian_signal_delta` (0.05) for a candidate that contradicts the open position's direction.

---

## 3. Supporting Components

### Already implemented

| Component | Location | Status |
|-----------|----------|--------|
| Domain event types | `src/domain/events.py` | HL-PR-01 ✓ |
| Typed primitives | `src/domain/types.py` | HL-PR-01 ✓ |
| `SystemClock` | `src/domain/clock.py` | HL-PR-11 ✓ |
| `HLConfig` / `load_hl_config` | `src/venues/hyperliquid/config.py` | HL-PR-02 ✓ |
| `HLMeta` / `load_meta` | `src/venues/hyperliquid/meta.py` | HL-PR-02 ✓ |
| `HLInfoClient` (REST) | `src/venues/hyperliquid/info_client.py` | HL-PR-02 ✓ |

### Planned (future PRs)

| Component | Location | Purpose |
|-----------|----------|---------|
| `WsClient` | `src/venues/hyperliquid/ws_client.py` | Async WS connection + reconnect |
| `FeedParser` | `src/venues/hyperliquid/feed_parser.py` | Raw payload → domain event |
| `StreamWriter` | `src/venues/hyperliquid/stream_writer.py` | Domain event → Redis Stream |
| `HLOrderClient` | `src/venues/hyperliquid/order_client.py` | EIP-712 signed order placement |
| `HLTaAgent` | `src/agents/hl_ta_agent.py` | TA signals from HL streams |
| `HLRiskAgent` | `src/agents/hl_risk_agent.py` | HL-specific risk management |
| `HLExecutorAgent` | `src/agents/hl_executor_agent.py` | Signal → order → trade log |

---

## 4. Redis Key Schema (HL)

All HL keys use the `hl:` namespace to avoid collision with Polymarket keys.

| Key | Type | Writer | Reader(s) |
|-----|------|--------|-----------|
| `hl:stream:{symbol}:{type}` | Stream | StreamWriter | HL TA Agent |
| `hl:signal:ta:{symbol}` | Hash | HL TA Agent | HL Executor |
| `hl:risk:portfolio` | Hash | HL Risk Agent | HL Executor |
| `hl:trade:log:{trade_id}` | Hash | HL Executor | HL Risk, Dashboard |
| `hl:position:{symbol}` | Hash | HL Executor | HL Risk Agent |
| `system:data_stale` | String | SystemClock (skew) | All agents (shared) |

---

## 5. Configuration

- `config/hyperliquid.yaml` — mainnet/testnet endpoints, tracked symbols
- `HLConfig.testnet = True` until production-ready; tests always use testnet or mocked HTTP/WS
- `HLConfig.api_url` / `.ws_url` properties route to correct endpoint based on the `testnet` flag
- Asset metadata (`AssetConfig`) loaded once at startup via `load_meta(api_base)`, cached in `HLMeta`

---

## 5.1 Data feeds and portal alignment

The **Hyperliquid Terminal** UI (Mark, Oracle, order book, VWAP, candles) is wired to the [official Hyperliquid Info API](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/info-endpoint) so displayed values match [app.hyperliquid.xyz](https://app.hyperliquid.xyz):

| Display | Source | Info endpoint |
|--------|--------|----------------|
| Order book (bids/asks) | REST preferred | `POST /info` — `type: "l2Book"`, `coin: symbol`; response `levels[0]=bids`, `levels[1]=asks` (`px`, `sz`, `n`) |
| Mark / last price / VWAP tile | REST | Mid from l2Book, or `type: "allMids"` fallback; else oracle/mark from Redis |
| Candles (chart) | REST | `type: "candleSnapshot"`, `req: { coin, interval, startTime, endTime }`; response `t`, `o`, `h`, `l`, `c`, `v` |

- **Config:** `config/hyperliquid.yaml` → `mainnet_api: "https://api.hyperliquid.xyz/info"` (or testnet); `testnet` flag selects endpoint.
- **Headers:** All Info requests use `Content-Type: application/json` per the docs.
- **Fallback:** If REST fails (e.g. config not found), order book and price fall back to Redis (WebSocket pipeline); display then prefers `oracle_px` over `mark_px` when available so numbers stay close to the portal.

Implementation: `src/dashboard_api/routes/hyperliquid.py` (see module docstring and `_fetch_remote_order_book`, `_fetch_remote_mid`, `_fetch_remote_candles`).

---

## 6. Track Boundary

The HL track shares infrastructure but is strictly separated from Polymarket agents:

| | HL track | Polymarket track |
|---|---|---|
| Event types | `src/domain/` | `src/contracts/` |
| Agents | `src/agents/hl_*.py` | `src/agents/` (non-hl) |
| Venue adapters | `src/venues/hyperliquid/` | `src/data_pipeline/` |
| Redis namespace | `hl:*` | `market:*`, `signal:*`, etc. |
| Shared | `src/redis_layer/`, `src/domain/`, `system:data_stale` | ← same |

**Hard rules (also in CLAUDE.md):**
- HL code never imports from `src/contracts/`
- Polymarket code never imports from `src/venues/`

---

## 7. Hyperliquid Startup Workflow

For development, the Hyperliquid track runs as a plain Python process alongside the existing Polymarket Docker stack. Redis is the shared message bus.

- **Startup (HL only, Redis already running)**  
  - `cd /Users/davehamelink/dev/AI_Trading_Bot`  
  - `./scripts/start_hl.sh [--config config/hyperliquid.yaml] [--capital 10000] [--symbols BTC ETH]`
  - The script:
    - Resolves the Python interpreter (prefers `.venv/bin/python`)
    - Verifies `config/hyperliquid.yaml` exists
    - Verifies Redis connectivity via `RedisConfig`/`RedisClient`
    - Starts `scripts/run_hl.py` in **paper mode** on **testnet** in the background
    - Writes a PID to `.hl/hl_agent.pid` and logs to `logs/hl_agent.log`

- **Stop HL agent**  
  - `./scripts/start_hl.sh --stop`  
  - Reads `.hl/hl_agent.pid`, sends `SIGTERM` to the process, and cleans up the PID file (stale PID files are handled gracefully).

- **Coexistence with Polymarket stack**
  - Polymarket stack: `./scripts/start.sh` (Docker) → agents + dashboard API.
  - HL stack: `./scripts/start_hl.sh` (non-Docker) → runs the decomposed HL stack (`HLDataPipelineAgent` + `HLTAAgent` + `HLRiskAgent` + `HLExecutorAgent`).
  - Both share the same Redis instance and **do not** share keys except for the global `system:data_stale` safety flag.

Recommended shell aliases (optional, in your shell profile):

- `HCD='cd /Users/davehamelink/dev/AI_Trading_Bot'`
- `Hstart='HCD && ./scripts/start_hl.sh'`
- `Hstop='HCD && ./scripts/start_hl.sh --stop'`

This keeps the ergonomics parallel to `Pstart`/`Pstop` while respecting the separation between the HL and Polymarket tracks.

---

## 8. Go-Live Gate (HL)

Before enabling live HL order placement:

| Criterion | Threshold |
|-----------|-----------|
| Stable WS connection | 24h testnet uptime; reconnect tested |
| Feed latency (P95) | `SystemClock.now_ms() − exchange_ts` < 50ms |
| Zero data gaps | No gap > 5s over any 1h window |
| Order round-trip | Place + ack + cancel on testnet; all fields validated |
| Clock skew | `SystemClock.skew_ok(threshold_ms=100)` passes consistently |
| `system:data_stale` gate | Never stuck at `"1"` in normal operation |
