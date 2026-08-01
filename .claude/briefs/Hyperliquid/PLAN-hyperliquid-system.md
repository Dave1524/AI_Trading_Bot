# PLAN — Hyperliquid BTC/ETH Perp Trading System (Intraday/Scalp)

Date: 2026-03-04  
Scope: Hyperliquid **BTC/ETH perps only**; intraday/scalp on **1m/5m/15m**  
Primary reference notes: `Docs/Hyperliquid/hyperliquid-integration.md`  
Official docs reviewed:  
- `https://hyperliquid.gitbook.io/hyperliquid-docs`  
- `https://hyperliquid.gitbook.io/hyperliquid-docs/builder-tools/hyperevm-tools`

---

## 0) Goals, constraints, and non-goals

### Goals
- Production-grade, end-to-end system: ingest → features → signals → risk → execution → storage → monitoring.
- Reliability and execution quality over cleverness.
- Config-driven; reproducible backtests; unit tests for risk + execution-critical logic.
- Validation: walk-forward, explicit OOS, realistic fees/slippage/funding, and standard metrics (Sharpe/Sortino/DD/etc).

### Non-goals (MVP)
- Altcoins; options; spot; on-chain MEV.
- Sub-second HFT; queue-position estimation.
- ML-heavy alpha search (start with deterministic baselines).
- HyperEVM builder tools (unless later needed for telemetry/indexing).

---

## 1) Architecture (production-grade)

### 1.1 Text architecture diagram

```
        ┌─────────────────────────────┐
        │ Hyperliquid API             │
        │ - WS: wss://.../ws          │
        │ - HTTP: /info, /exchange    │
        └─────────────┬───────────────┘
                      │
                      ▼
   ┌──────────────────────────┐
   │ HL WS Multiplexer         │  (1 connection, many subs, ping keepalive)
   │ - market subscriptions    │  trades/l2Book/bbo/candle/activeAssetCtx
   │ - user subscriptions      │  orderUpdates/userFills/userFundings
   │ - WS post requests (opt)  │  info+action via WS for latency
   └─────────────┬────────────┘
                 │ canonical events
                 ▼
        ┌──────────────────┐
        │ Event Bus         │  Redis Streams + durable raw writer
        └───────┬──────────┘
                │
   ┌────────────┴───────────────┐
   │ Data Normalizer + Dedupe    │  handle isSnapshot, trade-id uniqueness
   └────────────┬───────────────┘
                │
   ┌────────────┴───────────────┐
   │ Feature Engine (online)     │  bar + microstructure + funding/OI/oracle
   └────────────┬───────────────┘
                │
   ┌────────────┴───────────────┐
   │ Strategy Engine             │  signals on 1m/5m/15m
   └────────────┬───────────────┘
                │
   ┌────────────┴───────────────┐
   │ Risk Engine (hard gates)    │  daily loss, exposure, vol lockout, kill
   └────────────┬───────────────┘
                │ order intents (idempotent cloid)
                ▼
   ┌──────────────────────────┐
   │ Execution + OMS           │
   │ - pre-validate tick/lot   │
   │ - min notional            │
   │ - oracle distance guard   │
   │ - slippage/impact guard   │
   │ - nonce allocator         │
   │ - batcher (0.1s)          │
   │ - retries + error classes │
   └──────────────────────────┘
```

### 1.2 Hyperliquid integration: required behaviors (official docs + local notes)
- Maintain a WS connection with **ping/keepalive**; implement reconnect backoff; on reconnect expect/handle `isSnapshot`.
- Prefer WS subscriptions for low-latency market data; keep REST `/info` as a fallback under rate limits.
- Use a **metadata bootstrap** (`info.meta` and related) to avoid hardcoding asset IDs and to enforce size/price precision constraints.
- Execution reality:
  - “Market orders” are effectively IOC limit orders with a slippage price bound (per `hyperliquid-integration.md`).
  - Enforce **min notional** (commonly $10) and oracle-distance constraints to avoid rejects.
- Nonces and API wallets:
  - Allocate nonces robustly (atomic, per-signer); avoid replay/pruning pitfalls; treat agent wallet usage carefully.
- Rate limits:
  - Build a weight-budgeted polling fallback; do not spam `/info`.
  - Cap WS subscriptions and inflight WS “post” requests if used.

---

## 2) Repo folder structure (proposed; minimal disruption to existing repo)

```
src/
  venues/
    hyperliquid/
      __init__.py
      config.py               # endpoints/testnet/mainnet, topics, symbol mapping
      meta.py                 # info.meta bootstrap; caches tick/lot/decimals
      info_client.py          # read-only wrapper (REST + WS)
      exchange_client.py      # signing + order/cancel/modify/leverage
      ws_client.py            # reconnect/backoff, subscriptions, ping keepalive
      post.py                 # optional: WS method=post (info/action)
      models.py               # venue-specific DTOs
      normalize.py            # DTO -> canonical events
  domain/
    events.py                 # Trade, L2Book, Candle, Funding, OI, Fill, OrderAck
    types.py                  # Symbol, Side, Timeframe, Money, Bps, etc
    clock.py                  # monotonic + exchange time alignment
  market_data/
    collector.py              # subscribe, normalize, publish, raw-write
    orderbook.py              # in-memory L2 state, best bid/ask, depth
    candles.py                # 1m source + aggregate to 5m/15m deterministically
  features/
    registry.py               # feature definitions + dependencies
    online.py                 # streaming feature computation
    batch.py                  # parquet builds, backfill (post-MVP)
    microstructure.py         # spread, imbalance, OFI, depth metrics
    ta.py                     # ATR, EMA, VWAP, ADX, BBands, returns/vol
  strategy/
    base.py
    regimes.py
    trend.py
    mean_reversion.py
    breakout.py
  risk/
    limits.py
    sizing.py
    circuit_breakers.py
    kill_switch.py
  execution/
    oms.py
    router.py
    validate.py               # tick/lot/min-notional/oracle-distance checks
    slippage.py
    retry.py
    nonce.py                  # atomic nonce allocator; Redis-backed
    paper_sim.py
    errors.py                 # classify HL errors for retry vs stop
  backtest/
    replay.py
    simulator.py
    walkforward.py
    reports.py
  storage/
    raw_writer.py             # JSONL.gz rotation, integrity, manifest
    parquet_writer.py         # normalized datasets (later)
    run_store.py              # sqlite: runs/config/metrics pointers
  monitoring/
    metrics.py
    health.py
    alerts.py
config/
  defaults.yaml               # extend with hyperliquid + perp-specific risk/cost
  hyperliquid.yaml
Docs/
  Hyperliquid/
    hyperliquid-integration.md
    PLAN-hyperliquid-system.md
data/
  raw/hyperliquid/{trades,l2,bbo,candles,activeAssetCtx,userFills,orderUpdates}/...
  clean/hyperliquid/...
  features/...
  backtests/...
tests/
  unit/
  integration/
```

---

## 3) MVP-first roadmap (Phases 1–4)

### Phase 1 — data collection + schema + replay
- Implement canonical schemas; ingest WS market streams; store raw JSONL.gz; build replay runner; validate determinism and gap handling.

### Phase 2 — baseline strategies + backtest harness
- Add online feature engine; backtest simulator (IOC taker fills first); reports and metrics; walk-forward and OOS.

### Phase 3 — paper trading + execution simulator
- Run live ingestion + paper OMS; enforce all risk gates; validate fill quality metrics; latency monitoring.

### Phase 4 — small live deployment (strict risk limits)
- Add Exchange client with signing, robust nonces, idempotent `cloid`s, OMS reconciliation from user streams, kill switch, and alerting.

---

## 4) Two-week MVP sprint plan (decision-complete)

### Sprint goal (end of 2 weeks)
- Replayable dataset for BTC/ETH: candles + L2 + bbo + activeAssetCtx; deterministic replay.
- Backtest harness + 3 baseline strategies + required metrics.
- Paper trading loop using identical interfaces to live (but paper fills).

### Week 1 — Data + schema + replay
- Day 1: Canonical event models + time semantics + config additions.
- Day 2: `meta` bootstrap (asset IDs, decimals, tick/lot constraints) + WS client skeleton.
- Day 3: WS multiplexer: subscribe `trades`, `l2Book`, `bbo`, `candle(1m)`, `activeAssetCtx` for BTC/ETH; implement ping/keepalive + reconnect.
- Day 4: Raw writer JSONL.gz rotation + manifest; dedupe rules; handle `isSnapshot` on reconnect.
- Day 5: Replay runner with virtual clock; golden run validates stable outputs.

### Week 2 — Features + baselines + backtest + paper runner
- Day 6: Online features (bar + microstructure) + funding/OI/oracle/mark from `activeAssetCtx`.
- Day 7: Backtest simulator (IOC-only) + realistic fees/slippage; funding hook (enable if available).
- Day 8: Implement 3 baseline strategies + regime filters + signal logging.
- Day 9: Risk engine hard gates + kill switch + circuit breakers + unit tests.
- Day 10: Paper trading runner + monitoring metrics + report generator (Sharpe/Sortino/DD/etc).

---

## 5) Baseline strategies (concrete specs)

### Common primitives
- Timeframes: 1m entry/management, 5m structure, 15m regime.
- Execution (MVP): IOC-only with strict slippage cap; maker later.
- Risk: stop-distance sizing; max position; max exposure; daily loss cap; volatility lockout.

### 5.1 Trend continuation
Regime filter:
- 15m EMA(20) slope aligned with trade direction AND 15m ADX(14) above threshold.
- Spread <= max_spread_bps; no volatility lockout.

Entry (long):
- 5m EMA(9) > EMA(21).
- 1m close above VWAP after a pullback toward EMA(9).
- Microstructure confirmation: L2 imbalance > threshold OR spread tightening.

Exit:
- Stop = entry − k * ATR(14,1m).
- TP = entry + m * ATR (or partial at 1R, trail remainder via ATR or EMA(9)).

Invalidation:
- 5m close back below EMA(21), or sustained negative imbalance, or breaker triggers.

Risk controls:
- One position per symbol (MVP).
- Reduce size when realized vol rises; disable on spread expansion.

### 5.2 Mean reversion
Regime filter:
- 15m ADX(14) below threshold and realized vol below cap; “range” detected (price mean-reverting around VWAP).

Entry (long):
- 1m close below VWAP by z * ATR with exhaustion proxy: imbalance improving and spread not widening.

Exit:
- Target at VWAP (or mid); time stop if not reverting within N bars.

Invalidation:
- Volatility expansion / breakout: ATR expansion + close beyond range boundary; disable if spread widens.

Risk controls:
- Smaller max size than trend; tighter stop; disable during volatility spikes.

### 5.3 Breakout / volatility expansion
Setup:
- 5m/15m ATR compression (current ATR / rolling ATR < threshold) + narrow range.

Entry:
- IOC on break of range high/low with confirmation: spread stable, imbalance aligned, vol rising.

Exit:
- Partial at 1R; trail remainder using ATR trailing.
- Failed breakout: if close back inside range within M bars → reduce-only exit.

Invalidation:
- False break; immediate flatten; optional cooldown.

Risk controls:
- Strictest slippage cap; breaker on slippage breaches/reject spikes.

---

## 6) Risk requirements (non-negotiable; implemented as hard gates)

- Hard daily loss limit: realized day PnL <= −X% ⇒ halt new trades; optional flatten.
- Max position size + max concurrent exposure (portfolio-level and per-symbol).
- Max slippage threshold: reject if expected/realized slippage > cap; count toward circuit breaker.
- “Do not trade” filter:
  - MVP: endogenous volatility lockout (realized vol spike + spread widening) plus manual event windows in config.
- Circuit breaker + kill switch:
  - Triggers: stale data, repeated rejects, repeated slippage breaches, drawdown threshold, WS disconnect storms.
  - Kill switch cancels open orders + blocks new ones.

---

## 7) Validation requirements (built into backtest runner)

- Walk-forward testing: rolling windows per symbol; embargo between train/test; store params per run.
- OOS split: explicit OOS windows; no peeking.
- Costs: maker/taker fees, slippage model (bid/ask + size), funding if available.
- Report metrics:
  - Sharpe, Sortino, max DD, win rate, expectancy, turnover, capacity proxy.
  - Execution KPIs: slippage distribution, reject rate, fill latency.

---

## 8) Official-doc-driven adjustments (explicit)

### 8.1 WS protocol reliability
- Implement ping keepalive, reconnect backoff, snapshot semantics, and deterministic state rebuild from snapshots.

### 8.2 Rate limits
- Prefer WS; keep HTTP `/info` polling minimal and weight-budgeted; avoid heavy endpoints on tight loops.

### 8.3 Nonces and API wallets
- Build nonce allocator early (even if used in Phase 4) because it shapes execution interfaces.
- Treat agent wallets as operationally sensitive; do not rely on querying via agent address.

### 8.4 Tick/lot + formatting pitfalls
- Pre-trade validation enforces rounding/decimals; reject locally to prevent venue rejects.
- Ensure string formatting does not introduce trailing zeros or precision mismatch.

### 8.5 Error handling
- Parse error vectors from batched actions; classify retryable vs deterministic rejects vs risk-stop.

---

## 9) Storage plan

Raw (authoritative):
- Per stream per symbol per day: JSONL.gz + manifest with schema version and capture metadata.

Clean:
- Deterministic normalized datasets (parquet later) for backtests.

Features:
- Feature snapshots per bar; include funding/OI/oracle/mark context.

Backtests:
- Run artifacts: config, code version, data hashes, metrics, equity curve, trade ledger.

---

## 10) Monitoring/alerting (MVP set)
- Latency: ingest→feature→signal→order intent→fill (paper) histograms.
- Execution quality: slippage, rejects, IOC hit rate, spread at entry.
- Risk: daily loss proximity, exposure, breaker counts, stale data flags.
- Infra: WS reconnects, subscription drops, queue lag, Redis health.

---

## 11) First implementation tasks (priority order)
1) Canonical event schemas + time semantics + serialization.
2) Hyperliquid `meta` bootstrap (asset IDs, decimals) and cache.
3) WS multiplexer (subs + ping + reconnect + snapshot handling).
4) Raw writer + manifest + dedupe rules.
5) Replay runner (virtual clock, deterministic ordering).
6) Online feature engine (bar + microstructure + activeAssetCtx).
7) Backtest simulator (IOC taker model) + fee/slippage/funding hooks.
8) 3 baseline strategies + regime filters + signal logs.
9) Risk engine hard gates + kill switch + unit tests.
10) Paper trading runner + monitoring metrics + reports.

---

## 12) Assumptions / defaults
- MVP execution is IOC-only (taker) for determinism; maker added after measuring fill/adverse selection.
- News filter MVP = endogenous vol/spread lockout + manual windows.
- Historical depth beyond local capture is optional; do not block MVP on it.

