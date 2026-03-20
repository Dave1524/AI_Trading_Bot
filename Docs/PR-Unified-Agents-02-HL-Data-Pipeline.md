# Pull Request: Unified Agents — Phase 2 — HL Data Pipeline Extraction

**Branch:** `feature/unified-agents-02-hl-data-pipeline`
**Target:** `master`
**Status:** Draft
**References:** `Docs/Unified-Agents-Roadmap.md`, `Docs/PR-Unified-Agents-01-Config-and-Abstractions.md`, DOC-010 #39

---

## Summary

This PR extracts the **data ingestion seam** from the `HLTradingAgent` monolith into a standalone `HLDataPipelineAgent` that extends `BaseAgent` and writes market data to Redis. It also implements the first concrete adapter: `HLMarketListSource` (the `MarketListSource` Protocol from Phase 1). After this PR, HL market data flows through a proper agent with heartbeat, health checks, and staleness monitoring — while the monolith continues to function unchanged for TA, risk, and execution.

**What changes:**
1. New `HLDataPipelineAgent` in `src/agents/hl_data_pipeline.py` — owns WS client, normalizer, stream writer, feature engine, raw writer, staleness monitor, and clock updates.
2. New `HLMarketListSource` in `src/venues/hyperliquid/adapters.py` — first concrete `MarketListSource` implementation; returns the configured HL symbols.
3. `HLTradingAgent` modified to **optionally** receive pre-computed features from Redis instead of running its own WS + feature engine, enabling a gradual cutover.
4. Updated `scripts/run_hl.py` to launch the data pipeline agent alongside the monolith.

**After this PR:** The monolith can run in either mode — self-contained (current behavior, default) or consuming data from the extracted pipeline agent. Both paths produce identical feature snapshots. The old path is the default until Phase 3 extracts TA.

---

## Motivation

### The Problem

`HLTradingAgent._on_message` (line 162–189) is the data ingestion layer — it receives raw WS events, writes to Redis Streams, updates the feature engine, tracks clock skew, and dispatches bar-close processing. This code has no business living inside a trading agent:

```python
# Current: everything in one method, one class
def _on_message(self, raw_event, snapshot=False):
    self._health.record_event()
    self._stream_writer.write(raw_event)        # ← data pipeline
    self._feature_engine.on_event(raw_event)     # ← data pipeline
    self._clock.update_from_exchange(_ts)        # ← data pipeline
    self._clock.skew_ok()                        # ← data pipeline
    if isinstance(raw_event, Candle) and ...:
        self._on_bar_close(raw_event.market)     # ← TA + risk + execution
```

Problems with this design:
- **No lifecycle management:** The data pipeline has no heartbeat, no health status, no independent monitoring. If it fails silently, the trading loop starves with no signal.
- **No independent restartability:** A WS reconnect restarts the entire trading agent, not just the data feed.
- **Shared failure domain:** A bug in feature computation crashes the WS consumer (and vice versa).
- **Cannot test data ingestion in isolation** without instantiating risk components, OMS, strategies, and a paper simulator.
- **Blocks unified agents:** TA, Risk, and Executor agents cannot consume HL data until it's published to Redis by a standalone pipeline.

### The Target

```
Phase 2 target:

HLDataPipelineAgent (new — extends BaseAgent)
  │  Owns: HLWebSocketClient, StreamWriter, OnlineFeatureEngine,
  │        RawWriter, SystemClock, staleness monitor
  │  Writes: hl:stream:{symbol}:{type}, hl:features:{symbol}:latest
  │  Heartbeat: system:health:hl_data_pipeline
  │
  ▼
Redis (hl:stream:*, hl:features:*)
  │
  ▼
HLTradingAgent (modified — reads features from Redis OR runs own WS)
  │  Mode A (default, Phase 2): self-contained (unchanged behavior)
  │  Mode B (opt-in): reads hl:features:{symbol}:latest from Redis,
  │          skips own WS/feature engine, only runs TA + risk + execution
  │
  ▼
[Phase 3: extract TA into standalone agent]
```

This is the **first cut** of the monolith. The seam is clean because data ingestion writes to well-defined Redis keys (`hl:stream:*`, `hl:features:*`) that already exist. No new Redis schema is needed.

---

## Architectural Decisions

| # | Decision | Rationale |
|---|----------|-----------|
| 1 | **HLDataPipelineAgent extends BaseAgent** | Gets heartbeat, health checks, latency tracking, safe state, signal handlers for free. Consistent with all other agents. |
| 2 | **Agent wraps async WS in sync run_cycle via bridge** | BaseAgent.run_cycle is sync. The agent starts the async WS event loop in a background thread; run_cycle checks health and staleness on each tick. WS events write to Redis via callbacks (same pattern as today). |
| 3 | **Feature engine stays in the data pipeline, not in TA** | OnlineFeatureEngine is a stateful streaming computation that must see every event in order. It belongs with the data consumer, not with the periodic TA agent. TA will read the computed feature snapshot from Redis. |
| 4 | **Dual-mode monolith (Mode A / Mode B) during transition** | `HLTradingAgent` gains a `use_pipeline: bool` constructor flag (default `False`). When `False`, behavior is identical to today. When `True`, it reads `hl:features:{symbol}:latest` from Redis instead of running its own WS + feature engine. This lets us validate the extracted pipeline against the monolith before cutting over. |
| 5 | **MarketListSource for HL returns `HLConfig.symbols`** | Simple, correct, and matches how the monolith works today. No dynamic symbol discovery needed — the configured symbols are the active symbols. |
| 6 | **RawWriter moves to the data pipeline agent** | RawWriter (durable JSONL.gz persistence) is a data ingestion concern. It does not belong in a trading agent. |
| 7 | **MarketDataCollector is superseded, not extended** | `src/market_data/collector.py` already partially extracts this seam but is not a proper agent. `HLDataPipelineAgent` replaces its functionality with proper agent lifecycle. `MarketDataCollector` can be deprecated after Phase 2 validates. |
| 8 | **No new Redis keys** | The data pipeline writes to exactly the same keys the monolith writes today: `hl:stream:{symbol}:{type}` and `hl:features:{symbol}:latest`. Downstream readers are unaffected. |

---

## What This PR Introduces

### 1. `HLDataPipelineAgent` (`src/agents/hl_data_pipeline.py`)

A new agent that owns the full data ingestion lifecycle:

```python
class HLDataPipelineAgent(BaseAgent):
    """HL data pipeline: WS → normalize → features → Redis.

    Extends BaseAgent for heartbeat, health, latency, safe state.
    """

    def __init__(
        self,
        config: GlobalConfig,
        hl_config: HLConfig,
        meta: HLMeta,
        redis_client: RedisClient,
        raw_data_dir: str = "data/raw",
    ) -> None:
        super().__init__("hl_data_pipeline", config, redis_client)
        self._hl_config = hl_config
        self._meta = meta

        # Data components (moved from HLTradingAgent)
        self._stream_writer = StreamWriter(self.redis_ops)
        self._feature_engine = OnlineFeatureEngine(self.redis_ops)
        self._raw_writer = RawWriter(raw_data_dir, self.redis_ops)
        self._clock = SystemClock(self.redis_ops)

        # WS client with self._on_ws_event as callback
        self._ws = HLWebSocketClient(hl_config, self._on_ws_event)

        # Staleness tracking
        self._last_event_ts: float = 0.0

        # Async event loop (WS runs in a background thread)
        self._ws_loop: asyncio.AbstractEventLoop | None = None
        self._ws_thread: threading.Thread | None = None

    def _initialize(self) -> None:
        """Subscribe to feeds and start WS in background thread."""
        for symbol in self._hl_config.symbols:
            self._ws.subscribe("l2Book", symbol)
            self._ws.subscribe("trades", symbol)
            self._ws.subscribe("candle", symbol, interval="1m")
            self._ws.subscribe("activeAssetCtx", symbol)

        # Start async WS in a daemon thread
        self._ws_thread = threading.Thread(
            target=self._run_ws_loop, daemon=True, name="hl-data-ws"
        )
        self._ws_thread.start()

    def run_cycle(self) -> None:
        """Check staleness and report health (WS events handled async)."""
        self._check_staleness()
        self._raw_writer.rotate_if_needed()

    def _cleanup(self) -> None:
        """Stop WS and flush raw writer manifests."""
        if self._ws_loop is not None:
            asyncio.run_coroutine_threadsafe(
                self._ws.disconnect(), self._ws_loop
            )
        self._raw_writer.flush_manifest()

    # --- WS event handler (called from WS thread) ---

    def _on_ws_event(self, event: object, snapshot: bool = False) -> None:
        """WS callback: stream write + feature engine + clock + raw write."""
        self._last_event_ts = time.time()

        if not snapshot:
            self._stream_writer.write(event)

        self._feature_engine.on_event(event)

        # Clock skew tracking
        ts = getattr(event, "exchange_ts", None)
        if ts is None and isinstance(event, list) and event:
            ts = getattr(event[0], "exchange_ts", None)
        if ts is not None:
            self._clock.update_from_exchange(ts)
            self._clock.skew_ok()

        # Durable raw write
        event_dict = event.to_dict()
        if snapshot:
            event_dict["_snapshot"] = True
        stream = type(event).__name__.lower()
        symbol = event.market
        self._raw_writer.write(stream, symbol, event_dict)

    # --- Staleness ---

    def _check_staleness(self) -> None:
        """Set system:data_stale if no events received for >30s."""
        if self._last_event_ts == 0.0:
            return  # No events yet — startup
        if time.time() - self._last_event_ts > 30.0:
            self.redis_ops.string_set(system_data_stale(), "1")
        else:
            self.redis_ops.string_set(system_data_stale(), "0")

    # --- Async bridge ---

    def _run_ws_loop(self) -> None:
        """Run asyncio event loop for WS client in a background thread."""
        self._ws_loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._ws_loop)
        self._ws_loop.run_until_complete(self._ws.connect())
        self._ws_loop.run_forever()
```

**Key design choices:**
- **Async-sync bridge:** The WS client is async (websockets library). BaseAgent is sync (thread-based run loop). The agent starts an asyncio event loop in a daemon thread for the WS, while `run_cycle` runs health/staleness checks on the BaseAgent's sync cadence.
- **Feature engine ownership:** The feature engine runs synchronously inside the `_on_ws_event` callback (same as today in `HLTradingAgent._on_message`). It writes snapshots to `hl:features:{symbol}:latest` on each bar close and L2/OI update.
- **Heartbeat via BaseAgent:** `system:health:hl_data_pipeline` is written every 1s automatically.

### 2. `HLMarketListSource` (`src/venues/hyperliquid/adapters.py`)

First concrete adapter implementation. Satisfies the `MarketListSource` Protocol from Phase 1:

```python
from adapters.interfaces import MarketListSource
from venues.hyperliquid.config import HLConfig


class HLMarketListSource:
    """MarketListSource for Hyperliquid — returns configured symbols."""

    def __init__(self, hl_config: HLConfig) -> None:
        self._config = hl_config

    def get_active_ids(self) -> list[str]:
        """Return actively tracked HL symbols (e.g. ["BTC", "ETH"])."""
        return list(self._config.symbols)
```

**Why this is correct:** HL's "active markets" are the configured symbols in `config/hyperliquid.yaml`. Unlike Polymarket (where markets have lifecycle — created, trading, resolved), HL perpetual markets are continuous. The set of tracked symbols is static configuration, not a dynamic query. `get_active_ids()` returns the exact same list that `HLTradingAgent.__init__` iterates today.

**Protocol compliance:**
```python
assert isinstance(HLMarketListSource(hl_config), MarketListSource)  # True
```

### 3. `HLTradingAgent` Modifications (Dual-Mode Support)

Minimal changes to enable Mode B (pipeline-fed):

```python
class HLTradingAgent:
    def __init__(
        self,
        config: HLConfig,
        meta: HLMeta,
        redis_ops: RedisOperations,
        risk_config: dict,
        strategy_config: dict,
        capital_usd: float = 10_000.0,
        paper_mode: bool = True,
        db: DatabaseManager | None = None,
        use_pipeline: bool = False,          # NEW — opt-in to external pipeline
    ) -> None:
        self._use_pipeline = use_pipeline

        if not use_pipeline:
            # Mode A: self-contained (unchanged from today)
            self._stream_writer = StreamWriter(redis_ops)
            self._feature_engine = OnlineFeatureEngine(redis_ops)
            self._ws = HLWebSocketClient(config, self._on_message)
            self._clock = SystemClock(redis_ops)
        else:
            # Mode B: read features from Redis; no WS, no feature engine
            self._stream_writer = None
            self._feature_engine = None
            self._ws = None
            self._clock = None
        # ... rest unchanged
```

**Mode B behavior:**
- `run()` does **not** call `self._ws.connect()` — no WS connection.
- `_on_bar_close` reads features from `hl:features:{symbol}:latest` via `redis_ops.string_get()` + `json.loads()` instead of `self._feature_engine.get_snapshot()`.
- Bar-close dispatch is triggered by a Redis pub/sub event (`hl:bar_close:{symbol}`) published by the data pipeline agent instead of by the `Candle` type check in `_on_message`.

**The `hl:bar_close:{symbol}` pub/sub event is the only new Redis key introduced.** It is a lightweight notification (no payload — the features are already in `hl:features:*`). The pipeline agent publishes it whenever the feature engine processes an M1 candle bar close.

### 4. `run_hl.py` Update

Updated to optionally start the data pipeline agent:

```python
# If use_pipeline mode, start HLDataPipelineAgent first
if use_pipeline:
    from agents.hl_data_pipeline import HLDataPipelineAgent
    pipeline_agent = HLDataPipelineAgent(global_config, hl_config, meta, redis_client)
    pipeline_thread = threading.Thread(target=pipeline_agent.start, daemon=True)
    pipeline_thread.start()
    time.sleep(2)  # Let pipeline connect and start streaming

agent = HLTradingAgent(
    config=hl_config,
    ...,
    use_pipeline=use_pipeline,
)
```

A `--use-pipeline` CLI flag controls this. Default: `False` (Mode A, current behavior).

---

## What Moves Out vs. What Stays

### Moves to `HLDataPipelineAgent` (this PR)

| Component | Current location in monolith | Target |
|-----------|------------------------------|--------|
| `HLWebSocketClient` init + connect + subscriptions | `__init__` lines 109–136, `run()` lines 131–140 | `_initialize()` |
| `StreamWriter` init + `_stream_writer.write()` | `__init__` line 95, `_on_message` line 171 | `_on_ws_event()` |
| `OnlineFeatureEngine` init + `on_event()` | `__init__` line 98, `_on_message` line 172 | `_on_ws_event()` |
| `SystemClock` init + `update_from_exchange()` + `skew_ok()` | `__init__` line 121, `_on_message` lines 175–180 | `_on_ws_event()` |
| `HealthChecker.record_event()` | `_on_message` line 169 | `_on_ws_event()` (pipeline has own health) |
| Staleness detection | Implicit (no staleness check in monolith; `MarketDataCollector` has one) | `_check_staleness()` via `run_cycle()` |
| `RawWriter` (durable JSONL.gz) | Not in monolith (in `MarketDataCollector`) | `_on_ws_event()` |

### Stays in `HLTradingAgent` (Phases 3–4)

| Component | Reason | Target Phase |
|-----------|--------|-------------|
| Strategy instances (`_strategies` dict) | Stateful per-symbol strategies → HL TA Agent | Phase 3 |
| `_on_bar_close()` strategy evaluation loop | TA logic | Phase 3 |
| `compute_size()` call | Risk sizing → HL Risk Agent | Phase 4 |
| `publish_signal()` | Signal publishing → HL TA Agent output | Phase 3 |
| `PreTradeContextValidator` + `build_context_from_signal` | Risk gate → HL Risk Agent | Phase 4 |
| `HLRiskLimits` + `HLCircuitBreaker` + `HLKillSwitch` | Risk components → HL Risk Agent | Phase 4 |
| `OrderManagementSystem` + `PaperSim` | Execution → HL Executor Agent | Phase 4 |
| `MetricsEmitter` | Trading metrics (signals/fills/rejects) stay with TA/Executor | Phase 3–4 |
| `LatencyTracker` for e2e | Tracks bar-close → fill latency; stays with execution | Phase 4 |

### Stays in `HLTradingAgent` (permanent — not extracted)

| Component | Reason |
|-----------|--------|
| `_health_loop()` | Monolith's own health reporting; each agent has its own |

---

## Redis Interface Between Pipeline and Monolith

### Written by `HLDataPipelineAgent`

| Key | Type | Content | Already exists? |
|-----|------|---------|-----------------|
| `hl:stream:{symbol}:{type}` | Stream | Raw domain events (Trade, L2Book, Candle, OI) | Yes — same as `StreamWriter` today |
| `hl:features:{symbol}:latest` | String (JSON) | Full feature snapshot (~25 keys: TA, microstructure, macro, metadata) | Yes — same as `OnlineFeatureEngine._write_snapshot()` today |
| `system:health:hl_data_pipeline` | String (JSON) | Heartbeat with status, timestamp, agent name | New key (standard BaseAgent heartbeat) |
| `system:data_stale` | String | `"0"` or `"1"` — data freshness flag | Yes — shared safety key |
| `hl:bar_close:{symbol}` | Pub/Sub channel | Notification when M1 bar closes (no payload) | **New** — only new Redis interface |

### Read by `HLTradingAgent` (Mode B)

| Key | Purpose |
|-----|---------|
| `hl:features:{symbol}:latest` | Get current feature snapshot for strategy evaluation |
| `hl:bar_close:{symbol}` | Trigger `_on_bar_close()` instead of the Candle type check in `_on_message` |

### Not changed

All other HL Redis keys (`hl:signals:*`, `hl:trade_log:*`, `hl:kill_switch`, `hl:circuit_breaker_state`, `hl:monitoring:metrics`) are written by TA/risk/execution components that remain in the monolith. They are untouched.

---

## `MarketListSource` for HL — Design Detail

### What `get_active_ids()` returns

```python
>>> source = HLMarketListSource(hl_config)
>>> source.get_active_ids()
["BTC", "ETH"]  # from config/hyperliquid.yaml symbols list
```

These are Hyperliquid coin symbols (e.g. `"BTC"`, `"ETH"`, `"SOL"`), not contract addresses or market IDs. They match:
- `HLConfig.symbols` — the constructor iteration in `HLTradingAgent`
- `hl:stream:{symbol}:*` — the Redis key namespace
- `hl:features:{symbol}:latest` — the feature snapshot keys
- `HLMeta.by_name[symbol]` — the asset metadata lookup

### Why not dynamic discovery?

Polymarket has market lifecycle (markets are created, traded, resolved). HL perpetuals are continuous — the set of tradeable assets changes only when the exchange lists/delists a coin, which is rare and always requires config review. Dynamic discovery via `HLInfoClient.get_meta()` is possible but unnecessary and adds a failure mode (REST timeout at startup blocks all trading). The configured symbol list is the source of truth.

A future enhancement could validate `HLConfig.symbols` against `HLMeta` at startup and warn on mismatches, but that's not Phase 2 scope.

---

## Transition Safety: Can the Monolith Still Function?

**Yes.** The dual-mode design is the key safety mechanism:

| Scenario | Mode | Behavior |
|----------|------|----------|
| No changes to run script | Mode A (`use_pipeline=False`) | Monolith runs exactly as today. Data pipeline agent not started. |
| `--use-pipeline` flag added | Mode A + Pipeline running | Both the monolith (Mode A) and the pipeline agent run their own WS + features. Redundant but safe — validates that both produce identical feature snapshots. |
| `--use-pipeline` flag + monolith switched to Mode B | Mode B | Monolith reads features from Redis. Pipeline agent is the single data source. This is the target state for Phase 2 completion. |

**Cutover sequence:**
1. Deploy with `--use-pipeline` but keep monolith in Mode A. Compare feature snapshots from both sources. Verify they match.
2. Switch monolith to Mode B. Verify strategies produce identical signals from Redis-read features.
3. Phase 3 extracts TA — at that point the monolith no longer needs Mode A at all.

---

## Scope of This PR

| In scope | Out of scope |
|----------|--------------|
| `HLDataPipelineAgent` extending `BaseAgent` | Extracting TA strategies (Phase 3) |
| `HLMarketListSource` implementing `MarketListSource` Protocol | `SignalSource`, `RiskSource`, or `ExecutionAdapter` implementations |
| Async-to-sync bridge for WS in BaseAgent lifecycle | Changing BaseAgent to support async natively |
| `use_pipeline` dual-mode flag on `HLTradingAgent` | Removing Mode A or deprecating the monolith |
| `hl:bar_close:{symbol}` pub/sub notification | Changing existing Redis key schema |
| `--use-pipeline` CLI flag in `run_hl.py` | Changing `run_agent.py` or Polymarket pipeline |
| RawWriter integration in the pipeline agent | Changing RawWriter behavior or format |
| Unit tests for pipeline agent, adapter, and dual-mode | Integration tests with live WS (Phase 5) |
| MarketDataCollector deprecation note in code | Deleting MarketDataCollector |

**Explicitly out of scope — not Phase 2:**
- **TA extraction (Phase 3):** Strategies, `_on_bar_close`, `compute_size`, `publish_signal` stay in the monolith.
- **Risk/Execution extraction (Phase 4):** Risk limits, circuit breaker, kill switch, OMS, paper sim stay in the monolith.
- **Polymarket adapters:** No Poly `MarketListSource` in this PR. Poly adapter is future work.
- **Config merge:** `HLConfig` and `GlobalConfig` remain separate config stacks.

---

## Implementation Checklist

### New Agent: `HLDataPipelineAgent`
- [ ] Create `src/agents/hl_data_pipeline.py`
- [ ] Extend `BaseAgent` with `name="hl_data_pipeline"`
- [ ] `_initialize()`: subscribe WS feeds for all configured symbols; start WS in background thread
- [ ] `_on_ws_event()`: stream write + feature engine + clock + raw write (moved from `HLTradingAgent._on_message`)
- [ ] `run_cycle()`: check staleness, rotate raw writer files
- [ ] `_cleanup()`: disconnect WS, flush raw writer manifests
- [ ] Staleness monitor: set `system:data_stale` = `"1"` if no events for 30s
- [ ] Publish `hl:bar_close:{symbol}` on M1 candle close (for Mode B consumers)
- [ ] Verify heartbeat writes to `system:health:hl_data_pipeline`

### New Adapter: `HLMarketListSource`
- [ ] Create `src/venues/hyperliquid/adapters.py`
- [ ] Implement `get_active_ids()` → `list(self._config.symbols)`
- [ ] Verify `isinstance(source, MarketListSource)` is `True`
- [ ] No imports from `src/contracts/`

### Monolith Dual-Mode
- [ ] Add `use_pipeline: bool = False` parameter to `HLTradingAgent.__init__`
- [ ] Mode A (`use_pipeline=False`): behavior unchanged — all data components initialized as today
- [ ] Mode B (`use_pipeline=True`): skip WS/StreamWriter/FeatureEngine/Clock init; read features from Redis
- [ ] Mode B `_on_bar_close`: read `hl:features:{symbol}:latest` from Redis + `json.loads`
- [ ] Mode B run loop: subscribe to `hl:bar_close:{symbol}` pub/sub instead of checking Candle types

### Script Update
- [ ] Add `--use-pipeline` flag to `scripts/run_hl.py`
- [ ] When `--use-pipeline`: start `HLDataPipelineAgent` in a daemon thread before `HLTradingAgent`
- [ ] Default: `--no-use-pipeline` (Mode A, current behavior)

### Documentation
- [ ] Update CLAUDE.md: add `src/agents/hl_data_pipeline.py` and `src/venues/hyperliquid/adapters.py` to Source Paths
- [ ] Update DOC-004: note Phase 2 extraction and `use_pipeline` flag
- [ ] Add deprecation note to `src/market_data/collector.py` docstring
- [ ] This PR doc linked from `Unified-Agents-Roadmap.md`

### Tests
- [ ] **Pipeline agent lifecycle:** construct with mock WS + fakeredis → start → verify heartbeat writes to `system:health:hl_data_pipeline` → stop
- [ ] **WS event processing:** inject Trade/L2Book/Candle/OI events via `_on_ws_event` → verify `hl:stream:*` keys written, `hl:features:*:latest` updated
- [ ] **Staleness detection:** no events for >30s → `system:data_stale` = `"1"`; event arrives → `system:data_stale` = `"0"`
- [ ] **Bar close notification:** inject M1 Candle → verify `hl:bar_close:{symbol}` pub/sub published
- [ ] **Feature snapshot equivalence:** run `OnlineFeatureEngine` directly with a sequence of events → compare output to what `hl:features:{symbol}:latest` contains after the same events through the pipeline agent
- [ ] **HLMarketListSource:** construct with `HLConfig(symbols=["BTC", "ETH"])` → `get_active_ids()` returns `["BTC", "ETH"]`
- [ ] **Protocol compliance:** `isinstance(HLMarketListSource(config), MarketListSource)` is `True`
- [ ] **Monolith Mode A unchanged:** construct `HLTradingAgent(use_pipeline=False)` → verify all components initialized (WS, feature engine, stream writer, clock)
- [ ] **Monolith Mode B reads from Redis:** write a feature snapshot to `hl:features:BTC:latest` → construct `HLTradingAgent(use_pipeline=True)` → trigger bar close → verify strategies receive the Redis-read features
- [ ] **Track boundary:** `src/agents/hl_data_pipeline.py` does not import from `src/contracts/`; `src/venues/hyperliquid/adapters.py` does not import from `src/contracts/`
- [ ] **Existing tests:** `make test` passes; no behavior change for Mode A (default)

---

## Later Phases (Not This PR)

| Phase | Work | Depends On |
|-------|------|------------|
| **Phase 3** | Extract HL TA Agent (strategies + signal publishing). Implement HL `SignalSource` adapter. Wire to read from `hl:features:*` and write to `hl:signals:*` via standard agent cycle. Remove `_on_bar_close` from monolith. | Phase 2 |
| **Phase 4** | Extract HL Risk Agent + HL Executor Agent. Implement HL `RiskSource` and `ExecutionAdapter`. Wire OMS behind the adapter. Remove risk/execution from monolith. Monolith is fully decomposed. | Phase 3 |
| **Phase 5** | End-to-end validation: HL paper trades flowing through multi-agent pipeline. Integration tests. `MarketDataCollector` deleted. | Phase 4 |
| **Phase 6** | Simultaneous Poly + HL. `run_hl.py` deprecated when `run_agent.py --venues hyperliquid` produces equivalent behavior. | Phase 5 |

---

## Risks and Mitigations

| Risk | Mitigation |
|------|------------|
| Async-sync bridge adds complexity | The bridge is a well-understood pattern (asyncio loop in a daemon thread). The WS callback (`_on_ws_event`) is sync — identical to today's `_on_message`. Only the loop runner is new. |
| Feature snapshot race condition (pipeline writes, monolith reads) | Feature snapshots are atomic JSON `SET` operations. Redis `GET` always returns a complete snapshot. No partial reads are possible. |
| Bar-close pub/sub notification lost | Pub/sub is fire-and-forget by design. If the monolith misses a notification, it catches up on the next M1 bar (60s later). Acceptable for paper mode. Phase 3's TA agent will use Redis Streams (reliable delivery) instead. |
| Two WS connections to Hyperliquid (Mode A + pipeline both running during validation) | Hyperliquid does not rate-limit WS connections for read-only subscriptions. This is temporary (validation only). One connection is removed when Mode B is confirmed working. |
| `MarketDataCollector` now redundant but not deleted | Deprecation note added to docstring. Deletion deferred to Phase 5 when integration tests confirm the pipeline agent. No code paths reference it in the standard startup. |
| BaseAgent imports `contracts.enums.AgentStatus` — does this break track boundaries? | `BaseAgent` is shared infrastructure. HL agents already use `contracts.enums` indirectly via BaseAgent. This is an existing track boundary exception (BaseAgent predates the HL track). Not in scope to fix here — a future cleanup PR could move `AgentStatus` to `src/domain/`. |
| `_on_ws_event` is called from the WS thread, but `run_cycle` runs on the main thread | No shared mutable state between them except `_last_event_ts` (a float, atomically written on CPython). StreamWriter, OnlineFeatureEngine, and RawWriter are called exclusively from `_on_ws_event` — no thread contention. |
| Pipeline agent failure leaves `system:data_stale` stuck at `"1"` | This is the correct behavior — stale data should halt trading. BaseAgent's safe state entry also stops the heartbeat, making the dashboard show the agent as down. |

---

## Definition of Done

- [ ] `HLDataPipelineAgent` exists, extends `BaseAgent`, writes heartbeat to `system:health:hl_data_pipeline`
- [ ] Pipeline agent writes `hl:stream:*` and `hl:features:*:latest` from WS events
- [ ] Pipeline agent sets `system:data_stale` on staleness; clears it on fresh events
- [ ] Pipeline agent publishes `hl:bar_close:{symbol}` on M1 candle close
- [ ] `HLMarketListSource` satisfies `MarketListSource` Protocol; returns `HLConfig.symbols`
- [ ] `HLTradingAgent` gains `use_pipeline` flag; Mode A (default) is byte-for-byte identical to pre-PR behavior
- [ ] `HLTradingAgent` Mode B reads features from Redis and is triggered by `hl:bar_close:*` pub/sub
- [ ] `scripts/run_hl.py` supports `--use-pipeline` flag
- [ ] All new code respects track boundaries (no `contracts` imports in HL data pipeline or adapters)
- [ ] Unit tests for pipeline agent lifecycle, WS event processing, staleness, bar-close notification, feature equivalence, adapter Protocol compliance, monolith dual-mode
- [ ] All existing tests pass (`make test`); no behavior change for default (Mode A) deployment
- [ ] CLAUDE.md, DOC-004 updated; `MarketDataCollector` has deprecation note
- [ ] This PR doc linked from `Unified-Agents-Roadmap.md`
- [ ] DOC-010 #39 annotated: "Phase 2 complete — data pipeline extracted; remains open until Phase 5"

---

## References

- `Docs/Unified-Agents-Roadmap.md` — target state, phased roadmap
- `Docs/PR-Unified-Agents-01-Config-and-Abstractions.md` — Phase 1 PR (config + interfaces)
- `Docs/HL-Architecture.md` — HL component pipeline and Redis key schema
- `Docs/Trading-Tracks-Reality-Check.md` — current Poly vs HL split
- `src/agents/hl_agent.py` — the monolith being decomposed
- `src/agents/base.py` — BaseAgent lifecycle (heartbeat, health, latency, safe state)
- `src/adapters/interfaces.py` — `MarketListSource` Protocol
- `src/venues/hyperliquid/ws_client.py` — WS client moving to pipeline agent
- `src/venues/hyperliquid/stream_writer.py` — stream writer moving to pipeline agent
- `src/features/online.py` — feature engine moving to pipeline agent
- `src/market_data/collector.py` — partial extraction being superseded
- DOC-010 #39 — architectural gap (unified agents) — remains open through Phase 5
