# Brief: Unified Agents Phase 2 — HL Data Pipeline Extraction
**Spec:** PR-Unified-Agents-02-HL-Data-Pipeline.md  **Date:** 2026-03-20

## Acceptance criteria
(Verbatim from Definition of Done in PR doc)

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
- [ ] DOC-010 #39 annotated: "Phase 2 complete — data pipeline extracted; remains open until Phase 5"

## Files to modify

- `src/agents/hl_agent.py` — Add `use_pipeline: bool = False` param. Mode A unchanged. Mode B: skip WS/StreamWriter/FeatureEngine/Clock init; subscribe to `hl:bar_close:{symbol}` pub/sub; read features from `hl:features:{symbol}:latest` via `redis_ops.string_get()` + `json.loads()` in `_on_bar_close`.
- `src/redis_layer/keys.py` — Add `hl_bar_close(symbol: str) -> str` returning `f"hl:bar_close:{symbol}"`. This is the only new Redis key.
- `scripts/run_hl.py` — Add `--use-pipeline` CLI flag. When set: import and start `HLDataPipelineAgent` in a daemon thread before `HLTradingAgent`; pass `use_pipeline=True` to `HLTradingAgent`. Also need to load `GlobalConfig` (for `BaseAgent`).
- `src/market_data/collector.py` — Add deprecation note to module docstring ("Deprecated: superseded by HLDataPipelineAgent. Will be removed in Phase 5.")
- `CLAUDE.md` — Add `src/agents/hl_data_pipeline.py` and `src/venues/hyperliquid/adapters.py` to Source Paths > Hyperliquid Sprint section.

## Files to create

- `src/agents/hl_data_pipeline.py` — New `HLDataPipelineAgent(BaseAgent)`. Full data ingestion agent.
- `src/venues/hyperliquid/adapters.py` — `HLMarketListSource` implementing `MarketListSource` Protocol.
- `tests/unit/test_hl_data_pipeline.py` — Tests for pipeline agent + adapter + dual-mode.

## Implementation details

### 1. `HLDataPipelineAgent` (`src/agents/hl_data_pipeline.py`)

```python
class HLDataPipelineAgent(BaseAgent):
    def __init__(
        self,
        config: GlobalConfig,        # BaseAgent requires GlobalConfig
        hl_config: HLConfig,
        meta: HLMeta,
        redis_client: RedisClient,
        raw_data_dir: str = "data/raw",
    ) -> None:
        super().__init__("hl_data_pipeline", config, redis_client)
        # Owns: StreamWriter, OnlineFeatureEngine, RawWriter, SystemClock, HLWebSocketClient
```

**Key components (moved from HLTradingAgent._on_message):**
- `StreamWriter(self.redis_ops)` — writes domain events to `hl:stream:{symbol}:{type}`
- `OnlineFeatureEngine(self.redis_ops)` — computes features, writes to `hl:features:{symbol}:latest`
- `RawWriter(raw_data_dir, self.redis_ops)` — durable JSONL.gz persistence (currently in MarketDataCollector)
- `SystemClock(self.redis_ops)` — EMA offset tracking, `system:data_stale` on skew
- `HLWebSocketClient(hl_config, self._on_ws_event)` — WS feed

**Async-sync bridge pattern:**
- `_initialize()`: subscribe WS feeds for all symbols, start async WS in daemon thread
- `_on_ws_event(event, snapshot)`: sync callback from WS thread — stream write + feature engine + clock + raw write + publish `hl:bar_close:{symbol}` on M1 candle close
- `run_cycle()`: check staleness (`_check_staleness`), rotate raw writer
- `_cleanup()`: disconnect WS, flush raw writer manifests
- Background thread runs `asyncio.new_event_loop()` + `run_until_complete(ws.connect())` + `run_forever()`

**Bar close notification (new):**
In `_on_ws_event`, after `self._feature_engine.on_event(event)`, if event is `Candle` with `timeframe == Timeframe.M1`:
```python
self.redis_ops.publish(hl_bar_close(event.market), "")
```
This requires `RedisOperations` to have a `publish` method. Check if it exists; if not, use `self.redis_client.client.publish(channel, message)` directly.

**Staleness check:**
- `_last_event_ts: float = 0.0` — updated on every WS event
- `_check_staleness()`: if `time.time() - _last_event_ts > 30.0` → `string_set(system_data_stale(), "1")`, else `"0"`. Skip if `_last_event_ts == 0.0` (startup).

**Thread safety:**
- `_last_event_ts` is a float, atomically written on CPython
- StreamWriter, OnlineFeatureEngine, RawWriter called exclusively from `_on_ws_event` (WS thread) — no contention with `run_cycle` (main thread)

### 2. `HLMarketListSource` (`src/venues/hyperliquid/adapters.py`)

```python
from adapters.interfaces import MarketListSource
from venues.hyperliquid.config import HLConfig

class HLMarketListSource:
    def __init__(self, hl_config: HLConfig) -> None:
        self._config = hl_config

    def get_active_ids(self) -> list[str]:
        return list(self._config.symbols)
```

No `contracts` imports. Protocol compliance verifiable with `isinstance(source, MarketListSource)`.

### 3. `HLTradingAgent` Dual-Mode (`src/agents/hl_agent.py`)

Add `use_pipeline: bool = False` to `__init__`:

**Mode A (`use_pipeline=False`, default):** No changes — identical to current behavior. All data components initialized as today.

**Mode B (`use_pipeline=True`):**
- Skip init of: `self._stream_writer`, `self._feature_engine`, `self._ws`, `self._clock`
- Set them to `None`
- `run()` method: instead of calling `self._ws.connect()` and running the WS message loop, subscribe to `hl:bar_close:{symbol}` pub/sub channels and call `_on_bar_close(symbol)` on each message
- `_on_bar_close()` in Mode B: read features from `hl:features:{symbol}:latest` via `self._redis_ops.string_get()` + `json.loads()` instead of `self._feature_engine.get_snapshot(symbol)`
- `_on_bar_close()` for L2 snapshot in Mode B: features JSON already contains microstructure data; for paper sim L2, read from a fallback or skip (the OMS can handle `l2_snapshot=None` since paper sim fills at oracle price)

**Mode B run loop approach:**
HLTradingAgent.run() is async. In Mode B, instead of `await self._ws.connect()`, use Redis pub/sub in an async loop:
```python
pubsub = self._redis_ops._client.client.pubsub()
for symbol in self._config.symbols:
    pubsub.subscribe(hl_bar_close(symbol))
# async poll loop
while not self._kill_switch.is_active():
    msg = pubsub.get_message(timeout=1.0)
    if msg and msg["type"] == "message":
        # extract symbol from channel name
        symbol = msg["channel"].decode().split(":")[-1]
        self._on_bar_close(symbol)
```

### 4. `redis_layer/keys.py` — New key function

```python
def hl_bar_close(symbol: str) -> str:
    """Pub/sub channel for M1 bar close notifications."""
    return f"hl:bar_close:{symbol}"
```

### 5. `scripts/run_hl.py` — `--use-pipeline` flag

- Add `--use-pipeline` argument (default False)
- When set: load `GlobalConfig` via `load_config()`, create `HLDataPipelineAgent`, start in daemon thread, sleep 2s, then create `HLTradingAgent` with `use_pipeline=True`
- Default (no flag): unchanged current behavior

### 6. Redis pub/sub

`RedisOperations` may not have a `publish` method. Check. If missing, add:
```python
def publish(self, channel: str, message: str) -> int:
    return self._client.client.publish(channel, message)
```
Or use `self.redis_client.client.publish()` directly in the agent.

## New interfaces

```
HLDataPipelineAgent(config: GlobalConfig, hl_config: HLConfig, meta: HLMeta, redis_client: RedisClient, raw_data_dir: str = "data/raw")
  .start() → None  (inherited from BaseAgent)
  ._on_ws_event(event: object, snapshot: bool = False) → None

HLMarketListSource(hl_config: HLConfig)
  .get_active_ids() → list[str]

hl_bar_close(symbol: str) → str  # redis_layer/keys.py

HLTradingAgent.__init__ gains: use_pipeline: bool = False
```

## Test plan

All in `tests/unit/test_hl_data_pipeline.py`:

- **Pipeline agent lifecycle:** construct with mock WS + fakeredis → call `_on_ws_event` with Trade/L2Book/Candle events → verify `hl:stream:*` keys written + `hl:features:*:latest` updated + heartbeat to `system:health:hl_data_pipeline`
- **Staleness detection:** set `_last_event_ts` to 31s ago → call `_check_staleness()` → assert `system:data_stale == "1"`; set to 1s ago → assert `"0"`
- **Bar close notification:** inject M1 Candle → verify `hl:bar_close:{symbol}` pub/sub published
- **Feature snapshot equivalence:** run `OnlineFeatureEngine` directly with events → compare to what pipeline's `_on_ws_event` produces via the same engine
- **HLMarketListSource:** `HLConfig(symbols=["BTC","ETH"])` → `get_active_ids()` returns `["BTC","ETH"]`
- **Protocol compliance:** `isinstance(HLMarketListSource(config), MarketListSource)` is `True`
- **Monolith Mode A unchanged:** `HLTradingAgent(use_pipeline=False)` → assert ws/feature_engine/stream_writer/clock are NOT None
- **Monolith Mode B skips data components:** `HLTradingAgent(use_pipeline=True)` → assert ws/feature_engine/stream_writer/clock are None; write feature snapshot to Redis → call `_on_bar_close(symbol)` → verify strategies run
- **Track boundary:** assert `hl_data_pipeline.py` and `adapters.py` have no `from contracts` imports (use `ast.parse` + import checker)
- **Existing tests:** `make test` passes (Mode A default, no behavior change)

## Do not touch

- `src/contracts/` — Polymarket-only contracts; HL code must not import from here
- `src/agents/ta_agent.py`, `risk_agent.py`, `executor_agent.py` — Polymarket agents
- `src/features/ta.py`, `src/features/microstructure.py` — internal feature modules (no API change)
- `src/market_data/candles.py`, `src/market_data/orderbook.py` — internal data modules
- `src/risk/hl_limits.py`, `src/risk/hl_sizing.py` — risk modules stay in monolith (Phase 4)
- `src/execution/oms.py`, `src/execution/paper_sim.py` — execution stays in monolith (Phase 4)
- `src/strategy/` — strategies stay in monolith (Phase 3)
- `src/monitoring/` — monitoring stays in monolith; pipeline uses BaseAgent's heartbeat
- `src/venues/hyperliquid/ws_client.py` — WS client is used as-is, not modified
- `src/venues/hyperliquid/stream_writer.py` — StreamWriter is used as-is
- `src/venues/hyperliquid/normalize.py` — normalizer untouched

## Pre-conditions / notes

- **BaseAgent imports `contracts.enums.AgentStatus`** — existing track boundary exception (BaseAgent is shared infrastructure). Not fixing here.
- **`hl:features:{symbol}:latest`** already written by `OnlineFeatureEngine._write_snapshot()` — no new Redis schema needed for feature sharing.
- **`hl:stream:{symbol}:{type}`** already written by `StreamWriter.write()` — same keys, just owned by a different agent.
- **Only new Redis key:** `hl:bar_close:{symbol}` (pub/sub channel). Added via `redis_layer/keys.py`.
- **`RedisOperations.publish()`** may not exist — check and add if needed (single method, wraps `redis.Redis.publish`).
- **`RawWriter`** currently lives in `src/storage/raw_writer.py` and is used by `MarketDataCollector`. Same class instance will now be owned by `HLDataPipelineAgent`.
- **`OnlineFeatureEngine.on_event()`** is the dispatch entry point — handles `Candle`, `L2Book`, `OI`. `Trade` events are ignored (reserved for future tick features).
- **`HLTradingAgent.run()`** is `async` — Mode B's pub/sub polling loop must be async-compatible.
- **Phase 1 complete:** `adapters/interfaces.py` and `adapters/types.py` exist with `MarketListSource` Protocol.
- **`HLMeta` parameter** in `HLDataPipelineAgent.__init__` — not currently used by data pipeline components, but passed for future use (e.g., validating symbols against exchange metadata at init).
