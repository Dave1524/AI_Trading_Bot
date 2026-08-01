# Brief: Unified Agents Phase 3 — HL TA Agent Extraction
**Spec:** PR-Unified-Agents-03-HL-TA-Extraction  **Date:** 2026-03-22  **Track:** HL

## Acceptance criteria

- [ ] `HLTAAgent` exists in `src/agents/hl_ta_agent.py`, extends `BaseAgent`, writes heartbeat to `system:health:hl_ta`
- [ ] TA agent reads features from `hl:features:{symbol}:latest`, evaluates strategies, publishes signals to `hl:signals:{symbol}` stream
- [ ] TA agent uses 1-second cycle cadence with timestamp-based change detection (only evaluates when `updated_ts_ms` advances)
- [ ] Strategies are stateful and persist across cycles (BreakoutStrategy `_atr_history`, RegimeFilter `_prev_ema20_15m`)
- [ ] TA agent does NOT call `compute_size()` — publishes signals with placeholder size and reference price
- [ ] `publish_signal()` extended with `price` field (backward-compatible)
- [ ] `HLSignalSource` in `src/venues/hyperliquid/adapters.py` satisfies `SignalSource` Protocol; reads new signals from `hl:signals:{symbol}` stream incrementally
- [ ] `HLTradingAgent` gains `use_ta_agent: bool = False` param (requires `use_pipeline=True`)
- [ ] Mode C: monolith polls `hl:signals:{symbol}` stream on 1s cadence, computes size, does pre-trade + OMS
- [ ] Mode A and Mode B behavior unchanged (backward-compatible)
- [ ] `scripts/run_hl.py` supports `--use-ta-agent` flag (implies `--use-pipeline`)
- [ ] All new code respects track boundaries (no `contracts` imports in HL TA agent or adapters)
- [ ] Unit tests for TA agent lifecycle, strategy evaluation, signal publishing, adapter Protocol compliance, monolith Mode C
- [ ] All HL tests pass (`make test-hl`); no behavior change for default deployment
- [ ] CLAUDE.md updated with `src/agents/hl_ta_agent.py` in Source Paths
- [ ] `Docs/PR-Unified-Agents-03-HL-TA-Extraction.md` written (full PR doc)

## Files to modify

- `src/strategy/base.py` — Extend `publish_signal()` to include `price` field in stream entry. Currently writes 5 fields (`exchange_ts`, `setup_id`, `side`, `confidence`, `symbol`). Add `price` field: `"price": str(getattr(signal, "price", 0.0))`. Do NOT add `size` (stays placeholder). Backward-compatible — existing consumers ignore unknown fields.

- `src/venues/hyperliquid/adapters.py` — Add `HLSignalSource` class alongside existing `HLMarketListSource`. Implements `SignalSource` Protocol from `adapters.interfaces`.

- `src/agents/hl_agent.py` — Add `use_ta_agent: bool = False` parameter to `__init__`. Add Mode C dispatch logic. Add `_consume_signals_and_execute()` method. When `use_ta_agent=True`: skip strategy instantiation, poll signals stream instead of running strategies.

- `scripts/run_hl.py` — Add `--use-ta-agent` CLI flag. When set, implies `--use-pipeline`. Launch `HLTAAgent` in daemon thread between pipeline agent and trading agent.

- `CLAUDE.md` — Add `src/agents/hl_ta_agent.py` to Source Paths > Hyperliquid Sprint section.

## Files to create

- `src/agents/hl_ta_agent.py` — New `HLTAAgent(BaseAgent)`. HL Technical Analysis agent.
- `tests/unit/test_hl_ta_agent.py` — Tests for TA agent + HLSignalSource + monolith Mode C.
- `Docs/PR-Unified-Agents-03-HL-TA-Extraction.md` — Full PR doc (content provided below in §PR Doc).

## Implementation details

### 1. Extended `publish_signal()` (`src/strategy/base.py`)

Current implementation (line 67-80):
```python
def publish_signal(redis_ops: RedisOperations, signal: Signal) -> None:
    fields = {
        "exchange_ts": str(signal.exchange_ts),
        "setup_id": signal.setup_id,
        "side": signal.side.value,
        "confidence": str(signal.confidence),
        "symbol": signal.symbol,
    }
    redis_ops.stream_add(hl_signals(signal.symbol), fields, maxlen=1000)
```

Change: add `price` field to the `fields` dict:
```python
def publish_signal(redis_ops: RedisOperations, signal: Signal) -> None:
    fields = {
        "exchange_ts": str(signal.exchange_ts),
        "setup_id": signal.setup_id,
        "side": signal.side.value,
        "confidence": str(signal.confidence),
        "symbol": signal.symbol,
        "price": str(getattr(signal, "price", 0.0)),
    }
    redis_ops.stream_add(hl_signals(signal.symbol), fields, maxlen=1000)
```

`signal.price` is set via `setattr` by the TA agent (same pattern as monolith line 287). Use `getattr` with default `0.0` for safety.

### 2. `HLTAAgent` (`src/agents/hl_ta_agent.py`)

```python
"""HLTAAgent — reads features from Redis, evaluates strategies, publishes signals."""

from __future__ import annotations

import json
import logging
import time

from agents.base import BaseAgent
from config.schema import GlobalConfig
from monitoring.metrics import MetricsEmitter
from redis_layer.client import RedisClient
from redis_layer.keys import hl_features
from strategy import (
    BreakoutStrategy,
    MeanReversionStrategy,
    Signal,
    TrendContinuationStrategy,
    publish_signal,
)
from venues.hyperliquid.config import HLConfig

logger = logging.getLogger("polyscalper.agents.hl_ta")


class HLTAAgent(BaseAgent):
    """HL Technical Analysis agent — strategies + signal publishing.

    Reads feature snapshots from hl:features:{symbol}:latest (written by HLDataPipelineAgent).
    Evaluates strategies on each new bar (detected by updated_ts_ms change).
    Publishes signals to hl:signals:{symbol} stream.

    Position sizing is NOT done here — placeholder size from strategy.
    Sizing is done by the consumer (monolith Mode C, or Risk agent in Phase 4).
    """

    def __init__(
        self,
        config: GlobalConfig,
        hl_config: HLConfig,
        redis_client: RedisClient,
        strategy_config: dict,
    ) -> None:
        super().__init__("hl_ta", config, redis_client)
        self._hl_config = hl_config
        self._strategy_config = strategy_config

        # Per-symbol strategy instances (stateful — persist across cycles)
        self._strategies: dict[str, list] = {}

        # Change detection: last-processed updated_ts_ms per symbol
        self._last_processed_ts: dict[str, int] = {}

        # Metrics
        self._metrics: MetricsEmitter | None = None

    def _get_cycle_interval_sec(self) -> float:
        """1-second cadence for responsive bar-close detection."""
        return 1.0

    def _initialize(self) -> None:
        """Create per-symbol strategy instances and init metrics."""
        for symbol in self._hl_config.symbols:
            self._strategies[symbol] = [
                TrendContinuationStrategy(self._strategy_config),
                MeanReversionStrategy(self._strategy_config),
                BreakoutStrategy(self._strategy_config),
            ]
            self._last_processed_ts[symbol] = 0
        self._metrics = MetricsEmitter(self.redis_ops)
        logger.info(
            "[hl_ta] Initialized with symbols=%s, strategies=%d per symbol",
            self._hl_config.symbols,
            3,
        )

    def run_cycle(self) -> None:
        """Read feature snapshots; evaluate strategies on new data."""
        for symbol in self._hl_config.symbols:
            raw = self.redis_ops.string_get(hl_features(symbol))
            if not raw:
                continue

            features = json.loads(raw)
            updated_ts = features.get("updated_ts_ms", 0) or 0

            # Change detection: skip if already processed this snapshot
            if updated_ts <= self._last_processed_ts.get(symbol, 0):
                continue

            self._last_processed_ts[symbol] = updated_ts
            self._evaluate_strategies(symbol, features)

    def _evaluate_strategies(self, symbol: str, features: dict) -> None:
        """Run all strategies for a symbol; publish signals for those that fire."""
        strategies = self._strategies.get(symbol, [])
        if not strategies:
            return

        ref_px: float = features.get("mark_px") or features.get("oracle_px") or 1.0

        for strategy in strategies:
            try:
                signal: Signal | None = strategy.on_bar(features)
                if signal is None:
                    continue

                assert self._metrics is not None
                self._metrics.increment("signals_total")

                # Enrich signal with reference price (no sizing — that's Phase 4 Risk agent)
                signal.price = ref_px  # type: ignore[attr-defined]

                # Publish to Redis stream
                publish_signal(self.redis_ops, signal)

                logger.debug(
                    "Signal: symbol=%s setup=%s side=%s confidence=%.2f price=%.2f",
                    signal.symbol,
                    signal.setup_id,
                    signal.side.value,
                    signal.confidence,
                    ref_px,
                )

            except Exception:
                logger.error(
                    "_evaluate_strategies: error in %s for %s",
                    type(strategy).__name__,
                    symbol,
                    exc_info=True,
                )

    def _cleanup(self) -> None:
        """No-op — no threads, WS, or connections to close."""
        pass
```

**Key design points:**
- `_get_cycle_interval_sec() → 1.0` overrides default 300s. Every 1s, checks for new feature snapshots.
- Change detection via `updated_ts_ms`: OnlineFeatureEngine writes this timestamp in every snapshot. If it hasn't changed, the cycle is a no-op.
- Strategies created once in `_initialize()` and reused across cycles. BreakoutStrategy accumulates `_atr_history`, RegimeFilter tracks `_prev_ema20_15m`.
- No `compute_size()` call — signal published with strategy's `default_size` placeholder. Monolith Mode C handles sizing.
- `signal.price = ref_px` injected via setattr (same pattern as monolith line 287).

### 3. `HLSignalSource` (`src/venues/hyperliquid/adapters.py`)

Add to existing file, after `HLMarketListSource`:

```python
from adapters.interfaces import MarketListSource, SignalSource
from adapters.types import UnifiedSignal
from redis_layer.keys import hl_signals
from redis_layer.operations import RedisOperations
from venues.hyperliquid.config import HLConfig


class HLSignalSource:
    """SignalSource for Hyperliquid — reads new signals from hl:signals:{symbol} streams.

    Tracks last-read stream ID per symbol for incremental consumption.
    Each call to get_signals() returns only signals not yet consumed.
    """

    def __init__(self, redis_ops: RedisOperations, symbols: list[str]) -> None:
        self._ops = redis_ops
        self._symbols = symbols
        # Track last consumed stream ID per symbol ("0-0" = start from beginning)
        self._last_ids: dict[str, str] = {s: "0-0" for s in symbols}

    def get_signals(self) -> list[UnifiedSignal]:
        """Read new signal entries from all symbol streams since last call."""
        signals: list[UnifiedSignal] = []
        for symbol in self._symbols:
            last_id = self._last_ids[symbol]
            # XRANGE is inclusive on both ends; we need entries AFTER last_id.
            # Compute exclusive start by incrementing the sequence number.
            start = _exclusive_start(last_id)
            entries = self._ops.stream_range(hl_signals(symbol), start=start, end="+")
            for entry_id, fields in entries:
                # Decode bytes to str if needed (fakeredis vs real redis)
                entry_id_str = entry_id.decode() if isinstance(entry_id, bytes) else entry_id
                f = {
                    (k.decode() if isinstance(k, bytes) else k): (
                        v.decode() if isinstance(v, bytes) else v
                    )
                    for k, v in fields.items()
                }
                signals.append(
                    UnifiedSignal(
                        venue="hyperliquid",
                        symbol=f.get("symbol", symbol),
                        direction=f.get("side", "LONG"),
                        confidence=float(f.get("confidence", 0)),
                        price=float(f.get("price", 0)),
                        size=float(f.get("size", 0)),
                        setup_id=f.get("setup_id", ""),
                        timestamp_ms=int(f.get("exchange_ts", 0)),
                    )
                )
                self._last_ids[symbol] = entry_id_str
        return signals


def _exclusive_start(stream_id: str) -> str:
    """Compute a stream ID that is strictly after the given one.

    Redis XRANGE is inclusive. To skip the last-read entry:
    - "0-0" → "0-1" (start reading from first real entry)
    - "1700000000000-0" → "1700000000000-1"
    - "1700000000000-3" → "1700000000000-4"

    Special case: "0-0" means read from the very beginning, so return "0-0" unchanged
    (the initial state where nothing has been read yet — we want to read everything).
    """
    if stream_id == "0-0":
        return "0-0"
    parts = stream_id.split("-")
    if len(parts) == 2:
        return f"{parts[0]}-{int(parts[1]) + 1}"
    return stream_id
```

**Note on imports:** The file already imports `MarketListSource` and `HLConfig`. Add `SignalSource`, `UnifiedSignal`, `hl_signals`, `RedisOperations` to the imports.

### 4. `HLTradingAgent` Mode C (`src/agents/hl_agent.py`)

**Constructor changes:**
Add `use_ta_agent: bool = False` parameter after `use_pipeline`:

```python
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
    use_pipeline: bool = False,
    use_ta_agent: bool = False,   # NEW
) -> None:
```

After existing param storage, add:
```python
    self._use_ta_agent = use_ta_agent
    if use_ta_agent and not use_pipeline:
        raise ValueError("use_ta_agent=True requires use_pipeline=True")
```

**Skip strategy instantiation in Mode C:**
Replace the strategy instantiation block (lines 117-124):
```python
    # Per-symbol strategy instances — Mode C does not run strategies
    self._strategies: dict[str, list] = {}
    if not use_ta_agent:
        for symbol in config.symbols:
            self._strategies[symbol] = [
                TrendContinuationStrategy(strategy_config),
                MeanReversionStrategy(strategy_config),
                BreakoutStrategy(strategy_config),
            ]
```

**Mode C signal consumption tracking:**
After the strategy block, add:
```python
    # Signal stream consumption tracking (Mode C only)
    self._signal_last_ids: dict[str, str] = {}
    if use_ta_agent:
        for symbol in config.symbols:
            self._signal_last_ids[symbol] = "0-0"
```

**Run loop — Mode C branch:**
In `run()` method, add a third branch after the existing Mode A/Mode B logic (line 160):

```python
    if self._use_ta_agent:
        # Mode C: poll hl:signals:{symbol} stream on 1s cadence
        try:
            while not self._kill_switch.is_active():
                for symbol in self._config.symbols:
                    self._consume_signals_and_execute(symbol)
                await asyncio.sleep(1.0)
            logger.warning("HLTradingAgent: kill switch activated — halting")
        except asyncio.CancelledError:
            pass
    elif self._use_pipeline:
        # Mode B: existing pub/sub logic (unchanged)
        ...
    else:
        # Mode A: existing WS logic (unchanged)
        ...
```

**New method `_consume_signals_and_execute()`:**
```python
def _consume_signals_and_execute(self, symbol: str) -> None:
    """Mode C: read new signals from stream, compute size, pre-trade + OMS."""
    from redis_layer.keys import hl_signals

    last_id = self._signal_last_ids.get(symbol, "0-0")
    # Compute exclusive start (skip already-consumed entries)
    if last_id != "0-0":
        parts = last_id.split("-")
        start = f"{parts[0]}-{int(parts[1]) + 1}" if len(parts) == 2 else last_id
    else:
        start = "0-0"

    entries = self._redis_ops.stream_range(hl_signals(symbol), start=start, end="+")
    if not entries:
        return

    # Read features once for pre-trade context and sizing
    raw_features = self._redis_ops.string_get(hl_features(symbol))
    if not raw_features:
        return
    features = json.loads(raw_features)
    atr = features.get("atr_1m")

    for entry_id, fields in entries:
        entry_id_str = entry_id.decode() if isinstance(entry_id, bytes) else entry_id
        self._signal_last_ids[symbol] = entry_id_str

        # Decode bytes fields
        f = {
            (k.decode() if isinstance(k, bytes) else k): (
                v.decode() if isinstance(v, bytes) else v
            )
            for k, v in fields.items()
        }

        try:
            # Reconstruct Signal from stream fields
            from domain.types import Side

            signal = Signal(
                symbol=f.get("symbol", symbol),
                side=Side(f.get("side", "LONG")),
                size=0.0,  # placeholder — computed below
                confidence=float(f.get("confidence", 0)),
                setup_id=f.get("setup_id", ""),
                exchange_ts=int(f.get("exchange_ts", 0)),
            )
            ref_px = float(f.get("price", 0)) or features.get("mark_px") or features.get("oracle_px") or 1.0
            signal.price = ref_px  # type: ignore[attr-defined]

            # Compute position size (interim — moves to Risk agent in Phase 4)
            signal.size = compute_size(signal, self._capital_usd, atr, self._risk_config)

            self._metrics.increment("signals_total")

            # Pre-trade framework validation (same as Mode A/B)
            pre_trade_ctx = build_context_from_signal(
                symbol=symbol,
                setup_id=signal.setup_id,
                side=signal.side.value,
                confidence=signal.confidence,
                exchange_ts=signal.exchange_ts,
                features=features,
            )
            passed, pre_trade_score, block_reason = self._pre_trade_validator.validate(
                pre_trade_ctx
            )
            if not passed:
                logger.info(
                    "Pre-trade gate blocked (symbol=%s setup=%s): %s",
                    symbol, signal.setup_id, block_reason,
                )
                self._metrics.increment("rejects_total")
                continue

            if block_reason:
                logger.debug("Pre-trade LOG-ONLY: %s (symbol=%s)", block_reason, symbol)

            # Submit to OMS (no L2 snapshot in Mode C — paper sim fills at oracle price)
            oracle_px = features.get("oracle_px")
            mid_px = features.get("mark_px") or oracle_px

            result = self._oms.submit(
                signal,
                l2_snapshot=None,
                oracle_px=oracle_px,
                mid_px=mid_px,
                pre_trade_context=pre_trade_ctx,
                pre_trade_score=pre_trade_score,
            )

            if result.filled:
                self._metrics.increment("fills_total")
            else:
                self._metrics.increment("rejects_total")
                if result.reject_reason == "circuit_breaker":
                    self._kill_switch.activate("circuit_breaker_tripped")
                    logger.warning("Kill switch activated by circuit breaker (symbol=%s)", symbol)

        except Exception:
            logger.error(
                "_consume_signals_and_execute: error for entry %s symbol %s",
                entry_id_str, symbol, exc_info=True,
            )
```

**Import `hl_signals` at the top of the file:**
Add `hl_signals` to the existing import from `redis_layer.keys` (line 25):
```python
from redis_layer.keys import hl_bar_close, hl_features, hl_signals
```

### 5. `scripts/run_hl.py` changes

Add `--use-ta-agent` argument:
```python
parser.add_argument("--use-ta-agent", action="store_true", default=False,
                    help="Use standalone TA agent (implies --use-pipeline)")
```

In the main function, after argument parsing:
```python
if args.use_ta_agent:
    args.use_pipeline = True  # Implied dependency
```

When launching, between pipeline and trading agent:
```python
if args.use_ta_agent:
    from agents.hl_ta_agent import HLTAAgent
    ta_agent = HLTAAgent(
        config=global_config,
        hl_config=hl_config,
        redis_client=redis_client,
        strategy_config=_DEFAULT_STRATEGY_CONFIG,
    )
    ta_thread = threading.Thread(target=ta_agent.start, daemon=True, name="hl-ta-agent")
    ta_thread.start()
    time.sleep(2)  # Let TA agent initialize
```

Pass `use_ta_agent` to HLTradingAgent:
```python
agent = HLTradingAgent(
    config=hl_config,
    ...,
    use_pipeline=args.use_pipeline,
    use_ta_agent=args.use_ta_agent,
)
```

### 6. `Docs/PR-Unified-Agents-03-HL-TA-Extraction.md`

Create a comprehensive PR doc following the format of PR-01 and PR-02. Include:
- Summary, Motivation, Architectural Decisions table
- Detailed component descriptions matching the implementation details above
- What Moves Out vs. What Stays tables
- Redis Interface (no new keys — `hl:signals:{symbol}` gets +1 field)
- Transition Safety (Mode A/B/C compatibility matrix)
- Scope table (in/out)
- Implementation checklist
- Test plan (matching §Test plan below)
- Later Phases (4-6)
- Risks and Mitigations table
- Definition of Done (matching acceptance criteria)
- References

## New interfaces

```
HLTAAgent(config: GlobalConfig, hl_config: HLConfig, redis_client: RedisClient, strategy_config: dict)
  .start() → None  (inherited from BaseAgent)
  .run_cycle() → None
  ._evaluate_strategies(symbol: str, features: dict) → None

HLSignalSource(redis_ops: RedisOperations, symbols: list[str])
  .get_signals() → list[UnifiedSignal]

_exclusive_start(stream_id: str) → str  # helper in adapters.py

publish_signal(redis_ops, signal)  — gains "price" field in stream entry

HLTradingAgent.__init__ gains: use_ta_agent: bool = False
HLTradingAgent._consume_signals_and_execute(symbol: str) → None  # Mode C
```

## Test plan

All in `tests/unit/test_hl_ta_agent.py`:

**TA Agent tests:**
1. `test_ta_agent_no_features_no_signal` — `hl:features:BTC:latest` empty → `run_cycle()` → no signals in `hl:signals:BTC`
2. `test_ta_agent_skips_already_processed` — write features with `updated_ts_ms=1000`, `run_cycle()` twice → strategies called only once
3. `test_ta_agent_evaluates_on_new_features` — write with ts=1000, cycle, write with ts=2000, cycle → strategies called twice
4. `test_ta_agent_publishes_signal_to_stream` — mock strategy to return a Signal → verify `hl:signals:BTC` stream has entry with correct fields including `price`
5. `test_ta_agent_enriches_price_from_features` — features with `mark_px=50000.0` → signal published with `price=50000.0`
6. `test_ta_agent_no_compute_size` — signal published with strategy's `default_size` (1.0), NOT computed via `compute_size()`
7. `test_ta_agent_multiple_symbols` — config with `["BTC", "ETH"]` → both evaluated independently
8. `test_ta_agent_strategies_are_stateful` — feed multiple cycles → verify BreakoutStrategy `_atr_history` accumulates (not reset)
9. `test_ta_agent_cycle_interval` — verify `_get_cycle_interval_sec()` returns `1.0`

**publish_signal tests:**
10. `test_publish_signal_includes_price` — create Signal, set `signal.price = 50000.0`, call `publish_signal` → stream entry has `price` field

**HLSignalSource tests:**
11. `test_signal_source_protocol_compliance` — `isinstance(HLSignalSource(ops, ["BTC"]), SignalSource)` is True
12. `test_signal_source_returns_new_signals_only` — write 2 entries → `get_signals()` returns 2 → write 1 more → `get_signals()` returns 1
13. `test_signal_source_maps_fields` — verify field mapping to UnifiedSignal (venue="hyperliquid", direction from side, etc.)
14. `test_exclusive_start_helper` — `"0-0"` → `"0-0"`, `"1700-0"` → `"1700-1"`, `"1700-3"` → `"1700-4"`

**Monolith Mode C tests:**
15. `test_mode_c_skips_strategies` — `HLTradingAgent(use_ta_agent=True, use_pipeline=True)` → `_strategies` is empty dict
16. `test_mode_c_requires_pipeline` — `HLTradingAgent(use_ta_agent=True, use_pipeline=False)` → raises `ValueError`
17. `test_mode_c_consumes_signal` — write signal to `hl:signals:BTC` + features to `hl:features:BTC:latest` → call `_consume_signals_and_execute("BTC")` → verify OMS.submit called
18. `test_mode_c_skips_consumed_signals` — write 2 signals, consume (gets both), write 1 more, consume (gets only new one)

**Track boundary:**
19. `test_track_boundary_hl_ta_agent` — assert `src/agents/hl_ta_agent.py` does not import from `contracts` (use `ast.parse` or grep)

## Do not touch

- `src/contracts/` — Polymarket-only; HL code must not import from here
- `src/agents/ta_agent.py`, `risk_agent.py`, `executor_agent.py` — Polymarket agents
- `src/agents/hl_data_pipeline.py` — Phase 2 output; no changes needed
- `src/agents/base.py` — BaseAgent unchanged
- `src/features/` — Feature engine modules unchanged
- `src/risk/hl_limits.py`, `src/risk/hl_circuit_breakers.py`, `src/risk/hl_kill_switch.py` — Risk components stay in monolith
- `src/risk/hl_sizing.py` — `compute_size()` called by monolith Mode C, not by TA agent; code unchanged
- `src/execution/oms.py`, `src/execution/paper_sim.py` — Execution stays in monolith
- `src/strategy/trend.py`, `src/strategy/mean_reversion.py`, `src/strategy/breakout.py`, `src/strategy/regimes.py` — Strategy implementations unchanged; just instantiated by a different agent
- `src/monitoring/` — Monitoring modules unchanged
- `src/redis_layer/keys.py` — No new keys needed; `hl_signals` already exists
- `src/redis_layer/operations.py` — No new methods needed; `stream_range()` and `stream_add()` sufficient
- `src/adapters/interfaces.py`, `src/adapters/types.py` — Phase 1 output; unchanged
- `src/pre_trade/` — Pre-trade framework unchanged; called by monolith Mode C same as Mode A/B
- `config/hyperliquid.yaml` — Config file unchanged

## Pre-conditions / notes

- **Phase 2 complete:** `HLDataPipelineAgent` writes features to `hl:features:{symbol}:latest` and publishes `hl:bar_close:{symbol}`. Monolith has `use_pipeline` flag.
- **Phase 1 complete:** `SignalSource` Protocol and `UnifiedSignal` type exist in `src/adapters/`.
- **`signal.price` is a dynamic attribute:** The `Signal` dataclass has no `price` field. Both the monolith (line 287) and the TA agent set it via `signal.price = ref_px  # type: ignore[attr-defined]`. This is an existing pattern, not a new code smell.
- **`compute_size()` returns 0.0 during warmup:** When ATR is None, size is 0.0. The monolith Mode C handles this (signal published with placeholder, size computed by consumer). A signal with `size=0.0` will be rejected by OMS — this is expected behavior during warmup.
- **Strategy `default_size` placeholder:** Each strategy defaults `size=1.0` in its Signal. This is a placeholder that would have been overridden by `compute_size()` in the old monolith. In Phase 3, the TA agent publishes with `size=1.0` (placeholder). The Mode C consumer overwrites it with `compute_size()`.
- **`stream_range()` returns `list[tuple[str, dict]]`** but actual types may be `bytes` depending on fakeredis vs real Redis. The implementation must handle both (decode bytes to str).
- **BaseAgent imports `contracts.enums.AgentStatus`** — existing track boundary exception (BaseAgent is shared infrastructure). Not fixing here.
- **`HLTradingAgent.run()` is `async`** — Mode C's polling loop uses `await asyncio.sleep(1.0)` for the 1s cadence, consistent with Mode B's existing async pattern.
- **No `_on_bar_close` change for Mode C** — Mode C does NOT call `_on_bar_close`. The `_consume_signals_and_execute` method is a separate code path in the `run()` loop. `_on_bar_close` still works for Mode A and Mode B.

## PR Doc content

The PR doc (`Docs/PR-Unified-Agents-03-HL-TA-Extraction.md`) should follow the exact structure of PR-01 and PR-02. Key sections:

- **Title:** "Pull Request: Unified Agents — Phase 3 — HL TA Agent Extraction"
- **Branch:** `feature/unified-agents-03-hl-ta-extraction`
- **Summary:** Extracts TA/strategy from monolith → standalone HLTAAgent + HLSignalSource adapter + Mode C consumer
- **Motivation:** TA logic trapped in monolith; cannot be independently monitored, tested, or scaled
- **Architectural Decisions:** (1) HLTAAgent extends BaseAgent, (2) 1s polling not pub/sub, (3) sizing deferred to Risk (Phase 4), (4) strategies persist across cycles, (5) Mode C polls signals stream, (6) publish_signal extended backward-compatibly
- **What This PR Introduces:** §1 HLTAAgent, §2 Extended publish_signal, §3 HLSignalSource, §4 Monolith Mode C, §5 run_hl.py
- **What Moves Out vs What Stays:** Strategies + signal publishing move out; pre-trade, sizing, OMS stay
- **Redis Interface:** No new keys; hl:signals:{symbol} gets +1 field (price)
- **Transition Safety:** Mode A/B/C compatibility matrix
- **Scope:** In/out tables
- **Implementation Checklist:** Grouped by component
- **Later Phases:** Phase 4 = Risk + Executor extraction, Phase 5 = E2E validation, Phase 6 = Multi-venue
- **Risks:** Strategy state loss on restart (mitigated: warmup expected), race conditions (mitigated: polling), signal ordering (mitigated: stream preserves order)
- **Definition of Done:** Matches acceptance criteria above
