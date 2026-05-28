# Trading Tracks: Polymarket vs Hyperliquid — Reality Check

**Purpose:** One place to see what runs where, which Redis keys belong to which track, and how to monitor so you can tell "am I trading Poly or HL?" and do proper issue identification.

---

## 1. Two Tracks (Designed Separately)

| | **Polymarket** | **Hyperliquid** |
|---|----------------|------------------|
| **Product** | Binary outcome markets (e.g. "BTC up/down 5m") | Perpetual futures (BTC, ETH, SOL, …) |
| **Data source** | Data Pipeline agent: Gamma/CLOB APIs, Binance price feeds | HL agent: Hyperliquid WebSocket (trades, L2, candles) |
| **Signal keys** | `signal:ta:{market_id}` (hash, one per market) | `hl:signals:{symbol}` (Redis **Stream**; only when a strategy fires) |
| **Risk state** | `risk:portfolio` (hash: status, max_size_pct) | No `hl:risk:portfolio` yet (HL Risk Agent is future) |
| **Execution / trades** | Executor agent → `trade:log:{trade_id}` (hash) | HL agent OMS → `hl:trade_log:{trade_id}` (hash) + SQLite `hl_fills` |
| **How you run it** | `docker compose up` (data_pipeline, ta, risk, executor, …) | **Separate process:** `python scripts/run_hl.py` (not in docker-compose) |
| **Heartbeats** | `system:health:data_pipeline`, `ta`, `risk`, `executor`, … | `system:health:hl_data_pipeline`, `hl_ta`, `hl_risk`, `hl_executor` — each decomposed agent extends `BaseAgent` and publishes its own heartbeat |

**Critical:** The Polymarket **TA, Risk, and Executor agents do not look at Hyperliquid data or keys.** They only read/write Polymarket keys (`pipeline:active_market_ids`, `signal:ta:*`, `risk:portfolio`, `trade:log:*`). So if you are "trading Hyperliquid," only the **HL agent** (run_hl.py) is relevant; the Docker Polymarket agents are a separate pipeline.

---

## 2. "Which Track Am I Trading?"

- **Polymarket:** You care about `pipeline:active_market_ids`, `signal:ta:*`, `risk:portfolio`, `trade:log:*`. Run `docker compose up`; use `/monitor poly` or full (Poly is always checked in full).
- **Hyperliquid:** You care about `hl:stream:*`, `hl:signals:*`, `hl:trade_log:*`, `hl:monitoring:metrics`. Run `python scripts/run_hl.py` (and optionally dashboard API for UI). Use `/monitor hl` or full (HL section in monitor).

If you run only Docker and never start `run_hl.py`, **no HL data is produced** — no HL streams, no HL signals, no HL trades. The dashboard may show HL panels empty because the HL agent is not running.

---

## 3. Redis Keys by Track

### Polymarket (Docker agents)

| Key pattern | Type | Written by | Read by |
|------------|------|------------|--------|
| `pipeline:active_market_ids` | string (JSON array) | data_pipeline | ta, risk, executor |
| `market:{id}:odds`, `market:{id}:liquidity` | hash / string | data_pipeline | ta, risk, executor |
| `signal:ta:{market_id}` | hash | ta_agent | risk_agent, executor_agent |
| `risk:portfolio` | hash | risk_agent | executor_agent |
| `trade:log:{trade_id}` | hash | executor_agent | learner, dashboard |
| `system:health:{agent}` | string (JSON) | each Poly agent | monitor, dashboard |

### Hyperliquid (run_hl.py only)

| Key pattern | Type | Written by | Read by |
|------------|------|------------|--------|
| `hl:stream:{symbol}:trade` | stream | StreamWriter (inside HL agent) | (future HL TA) / monitoring |
| `hl:stream:{symbol}:l2book` | stream | StreamWriter | (future HL TA) / monitoring |
| `hl:signals:{symbol}` | stream | Strategy layer (`publish_signal`) | Dashboard, OMS path |
| `hl:trade_log:{trade_id}` | hash | OMS (on fill) | Dashboard, API |
| `hl:monitoring:metrics` | hash | MetricsEmitter | Dashboard, monitor |
| `hl:features:{symbol}:latest` | string (JSON) | OnlineFeatureEngine | — |
| `system:data_stale` | string | SystemClock (shared) | All agents |

---

## 4. How to Monitor Each Track

- **Full check (both):** Use `/monitor` with no args (or "full"). The monitor runs both Polymarket and HL sections; report should show Poly agents + HL streams/signals/trades.
- **Poly only:** `/monitor poly` — skip HL stream/signal/trade checks.
- **HL only:** `/monitor hl` — skip Poly pipeline/signal/risk/trade:log; only HL streams, `hl:signals:*`, `hl:trade_log:*`, `hl:monitoring:metrics`.

**HL decomposed stack writes four heartbeats** — `system:health:hl_data_pipeline`, `hl_ta`, `hl_risk`, and `hl_executor`. The "Agent Health" table shows one row per agent; HL liveness combines those heartbeats with HL stream growth and `hl:monitoring:metrics` updates.

---

## 5. Why "No Trades" / "No Signals" — By Track

### Polymarket

- **No TA signals for pipeline markets:** Risk only considers markets in `pipeline:active_market_ids`. If none of those have a `signal:ta:*` key, risk writes `approved` with `max_size_pct=0` → executor places nothing. See monitor report: "Pipeline vs TA signal overlap."
- **Data stale:** If `system:data_stale=1`, trading is halted.

### Hyperliquid

- **No signals:** Strategies write to `hl:signals:{symbol}` only when they fire (regime + entry conditions). So "zero signals" often means no strategy has emitted yet (ADX/regime, volatility lockout, or warmup). See **Docs/HL-24h-Data-and-Signals.md**.
- **No fills (paper):** In current code, OMS is called with `l2_snapshot=None` at bar-close, so the paper simulator always rejects → no `hl:trade_log:*` and no SQLite fills. Fix: pass a real L2 snapshot into `submit(..., l2_snapshot=...)` at bar-close. Also in **Docs/HL-24h-Data-and-Signals.md**.
- **Fills on one symbol, FLAT on another:** `hl:monitoring:metrics` counters are **global** across symbols, but `hl:trade_log:*` hashes are **per fill symbol**. The HL terminal position panel only reflects trade logs for the **selected** symbol — if the agent filled **ETH** but you are viewing **BTC**, you will see fills in totals yet FLAT locally. The terminal shows a **bootstrap hint** in that case; `/api/hl/fills` merges **SQLite + Redis** so the API matches Redis paper logs when the dashboard container has no shared `data/hl_trading.db`.

---

## 6. Target: Unified Agents (Config to Switch Venue)

The agents (TA, Risk, Executor, Strategy) were built as the core decision layer. They should **not** be Polymarket-only; the goal is **one set of agents** with a **config switch** to turn on/off trading for Polymarket and/or Hyperliquid — not a second system.

- **Current state:** Poly agents are wired only to the Polymarket pipeline; HL is a separate process and code path (run_hl.py). This was a gap in prior plans/PRs.
- **Target state:** Same TA, Risk, Executor; venue-agnostic data and execution adapters; config (e.g. `trading.venues: [polymarket]` or `[hyperliquid]` or both) controls which venue(s) are active. See **`Docs/Unified-Agents-Roadmap.md`** for the roadmap, config approach, and next steps.
- **Snag:** DOC-010 item #39 tracks this architectural gap until unified agents are implemented.

For now, use this doc + `/monitor` (full or `hl`/`poly`) to identify which track you’re running and where the issue is (Poly pipeline vs HL agent vs HL paper OMS bug).
