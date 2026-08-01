# Brief: HL-PR-06 Online Feature Engine
**Spec:** N/A (HL Sprint PR-06)  **Date:** 2026-03-09

## Acceptance Criteria
1. A closed 1m bar triggers 5m and 15m aggregation deterministically by wall-clock boundary (not bar count).
2. `ATR(14,1m)` returns `None` until 14 complete 1m bars have closed; `EMA(9/20/21)` similarly requires warmup.
3. `funding_rate`, `open_interest_usd`, `mark_px`, `oracle_px` are populated in the feature snapshot on each `activeAssetCtx` event.
4. Features written to Redis hash `hl:features:{symbol}:latest` as JSON-encoded string after each bar close.
5. Feature engine processes each event in <5ms on synthetic benchmark (measured in test).
6. `tests/unit/test_hl_features.py` passes, covering ATR warmup, EMA values, imbalance, and activeAssetCtx fields.

## Problem Context

`activeAssetCtx` events from Hyperliquid carry `ctx.funding`, `ctx.markPx`, `ctx.oraclePx`, and `ctx.openInterest`.
Currently `normalize.py → _normalize_oi()` only extracts `openInterest` into the `OI` domain event.
The feature engine needs all four fields → extend `OI` with optional fields + update normalizer.

`CandleAggregator` uses timestamp-floor logic for wall-clock boundaries:
- 5m bucket = `exchange_ts_ms // 300_000 * 300_000`
- 15m bucket = `exchange_ts_ms // 900_000 * 900_000`
- On each 1m bar: if bucket > current bucket → emit closed aggregated bar, start new

Redis key `hl:features:{symbol}:latest` = Redis string (JSON payload) — not a hash — written after each bar close or activeAssetCtx event. Use `string_set(key, json.dumps(snapshot))` with no TTL.

## Files to Modify

- `src/domain/events.py` — Add 3 optional fields to `OI`: `funding_rate: float | None = None`, `mark_px: float | None = None`, `oracle_px: float | None = None`. Update `to_dict()` to include them. Update `from_dict()` to read them via `.get()`.
- `src/venues/hyperliquid/normalize.py` — Update `_normalize_oi()` to extract `ctx["funding"]`, `ctx["markPx"]`, `ctx["oraclePx"]` into OI's new optional fields (all wrapped in try/except → None on missing).
- `src/redis_layer/keys.py` — Add `hl_features(symbol: str) → str` returning `f"hl:features:{symbol}:latest"`. Add entry to KEY_REGISTRY: `"hl:features:{symbol}:latest": "string"`.

## Files to Create

- `src/features/__init__.py` — Empty package stub (just a comment).
- `src/features/online.py` — `OnlineFeatureEngine` (see interface below).
- `src/features/microstructure.py` — Pure functions: `spread_bps`, `l2_imbalance`, `ofi`, `depth_at_bps`.
- `src/features/ta.py` — Streaming TA classes: `StreamingATR`, `StreamingEMA`, `StreamingVWAP`, `StreamingADX`, `StreamingBBands`.
- `src/features/registry.py` — `FEATURE_NAMES: list[str]` (all keys that appear in the snapshot dict).
- `src/market_data/candles.py` — `CandleAggregator` per symbol.
- `src/market_data/orderbook.py` — `OrderBook` stateful tracker (named `OrderBook` not `L2Book` to avoid collision with `domain.events.L2Book`).
- `tests/unit/test_hl_features.py` — Unit tests per test plan below.

## New Interfaces

### `src/features/online.py`
```python
class OnlineFeatureEngine:
    def __init__(self, redis_ops: RedisOperations) -> None: ...
    def on_event(self, event: object) -> None:
        # Dispatch: Candle→_on_candle, L2Book→_on_l2book, Trade→_on_trade, OI→_on_oi
        # OI events: update macro fields in _macro_state[symbol]; write snapshot to Redis

    def get_snapshot(self, symbol: str) -> dict:
        # Return merged dict: TA indicators + microstructure + macro fields
        # ATR/EMA: None if not warmed up; all other missing → None

    def _on_bar_close(self, symbol: str, tf: str, bar: dict) -> None:
        # "1m"|"5m"|"15m"; update StreamingATR/EMA/VWAP for that tf; write snapshot to Redis

    # Internal state per symbol:
    #   _agg[symbol]: CandleAggregator
    #   _book[symbol]: OrderBook
    #   _ta_1m[symbol]: dict of {atr: StreamingATR(14), ema9: StreamingEMA(9), ...}
    #   _macro[symbol]: dict {funding_rate, open_interest, mark_px, oracle_px}  (all float|None)
    #   _micro[symbol]: dict {spread_bps, l2_imbalance, ofi, depth_bid_50bps, depth_ask_50bps}
```

### `src/features/microstructure.py`
```python
def spread_bps(bid: float, ask: float) -> float:
    # (ask - bid) / mid * 10_000; mid = (bid+ask)/2; returns 0.0 if bid<=0 or ask<=0

def l2_imbalance(bids: list[list[float]], asks: list[list[float]], depth_levels: int = 5) -> float:
    # (bid_vol - ask_vol) / (bid_vol + ask_vol); 0.0 if both zero
    # Positive = more bid volume = bullish pressure

def ofi(prev_bids: list[list[float]], prev_asks: list[list[float]],
        curr_bids: list[list[float]], curr_asks: list[list[float]]) -> float:
    # Order Flow Imbalance: delta_bid_vol - delta_ask_vol at best level
    # delta_bid = curr_bids[0][1] - prev_bids[0][1] if curr_bids[0][0] >= prev_bids[0][0] else -prev_bids[0][1]
    # delta_ask = curr_asks[0][1] - prev_asks[0][1] if curr_asks[0][0] <= prev_asks[0][0] else -prev_asks[0][1]
    # Returns 0.0 if either snapshot is empty

def depth_at_bps(side_levels: list[list[float]], mid: float, bps: float) -> float:
    # Sum qty for levels within bps of mid; e.g. bps=50 → within 0.5% of mid
    # threshold_pct = bps / 10_000
```

### `src/features/ta.py`
```python
class StreamingATR:
    def __init__(self, period: int = 14) -> None: ...
    def update(self, high: float, low: float, prev_close: float) -> float | None:
        # None until `period` complete bars; uses Wilder's smoothing (EMA with alpha=1/period)
        # First ATR = simple mean of first `period` true ranges

class StreamingEMA:
    def __init__(self, period: int) -> None: ...
    def update(self, value: float) -> float | None:
        # None until `period` values seen; standard EMA with alpha=2/(period+1)

class StreamingVWAP:
    def __init__(self) -> None: ...
    def update(self, price: float, volume: float) -> float | None:
        # Cumulative VWAP: sum(price*volume) / sum(volume); None if volume=0
    def reset(self) -> None:
        # Reset accumulators (call at start of new session/day)

class StreamingADX:
    def __init__(self, period: int = 14) -> None: ...
    def update(self, high: float, low: float, prev_close: float) -> float | None:
        # None until 2*period bars; Wilder's ADX

class StreamingBBands:
    def __init__(self, period: int = 20, num_std: float = 2.0) -> None: ...
    def update(self, value: float) -> tuple[float, float, float] | None:
        # Returns (upper, middle, lower) or None until `period` values
```

### `src/market_data/candles.py`
```python
@dataclass
class ClosedBar:
    symbol: str
    timeframe: str            # "1m", "5m", "15m"
    open_ts_ms: int           # bucket start timestamp ms
    open: float
    high: float
    low: float
    close: float
    volume: float
    trades: int
    bar_count: int            # number of 1m bars aggregated (for 5m/15m)

class CandleAggregator:
    def on_1m_close(self, bar: Candle) -> list[ClosedBar]:
        # Always emits the 1m ClosedBar; may also emit 5m and/or 15m ClosedBar
        # 5m fires when bar's exchange_ts_ms bucket (floor to 5m) > last_5m_bucket
        # 15m fires when bar's exchange_ts_ms bucket (floor to 15m) > last_15m_bucket
        # Buckets: 5m = exchange_ts // 300_000 * 300_000; 15m = exchange_ts // 900_000 * 900_000
        # On 5m close: aggregate the accumulated 1m bars into a single 5m ClosedBar
        # NOTE: Candle.exchange_ts is OPEN time. A candle is "closed" when the NEXT candle arrives.
        # The incoming bar triggered by the NEXT candle means the PREVIOUS bucket is now closed.
        # Implementation: accumulate bars per 5m bucket; on bucket change, emit previous bucket.
```

### `src/market_data/orderbook.py`
```python
class OrderBook:
    def __init__(self) -> None: ...
    def update(self, l2_event: L2Book) -> None:
        # Store bids/asks; keep prev_bids, prev_asks for OFI calculation
    def best_bid(self) -> float | None:
        # bids[0][0] if bids else None
    def best_ask(self) -> float | None:
        # asks[0][0] if asks else None
    def depth_at_pct(self, pct: float, side: str) -> float:
        # Sum qty within pct% of mid; side="bid"|"ask"
    @property
    def bids(self) -> list[list[float]]: ...
    @property
    def asks(self) -> list[list[float]]: ...
    @property
    def prev_bids(self) -> list[list[float]]: ...
    @property
    def prev_asks(self) -> list[list[float]]: ...
```

### Redis key
`hl_features(symbol: str) → str`  →  `f"hl:features:{symbol}:latest"`

### Snapshot dict schema (what `get_snapshot()` returns and what's written to Redis)
```python
{
    # 1m TA (None until warm)
    "atr_1m": float | None,
    "ema9_1m": float | None,
    "ema20_1m": float | None,
    "ema21_1m": float | None,
    "vwap_1m": float | None,
    "adx_1m": float | None,
    "bb_upper_1m": float | None,
    "bb_mid_1m": float | None,
    "bb_lower_1m": float | None,
    # 5m TA (None until warm)
    "atr_5m": float | None,
    "ema9_5m": float | None,
    "ema20_5m": float | None,
    "ema21_5m": float | None,
    # 15m TA (None until warm)
    "atr_15m": float | None,
    "ema9_15m": float | None,
    "ema20_15m": float | None,
    "ema21_15m": float | None,
    # Microstructure
    "spread_bps": float | None,
    "l2_imbalance": float | None,
    "ofi": float | None,
    "depth_bid_50bps": float | None,
    "depth_ask_50bps": float | None,
    # Macro (from OI/activeAssetCtx)
    "funding_rate": float | None,
    "open_interest": float | None,   # in base asset units
    "mark_px": float | None,
    "oracle_px": float | None,
    # Metadata
    "symbol": str,
    "updated_ts_ms": int,
}
```

## Test Plan

**`tests/unit/test_hl_features.py`**

- `test_atr_warmup`: Feed 13 synthetic 1m Candle events → `engine.get_snapshot(symbol)["atr_1m"]` is `None`; feed 14th → `atr_1m` is `float > 0`.
- `test_ema_values`: Feed known price sequence [100, 102, 101, 103, ...] (15+ bars); assert EMA(9) matches `pd.Series(...).ewm(span=9, adjust=False).mean().iloc[-1]` within 1e-4. (Use pure calculation, no pandas import needed — pre-compute expected value.)
- `test_l2_imbalance_sign`: Build L2Book with large bids, small asks → assert `l2_imbalance(bids, asks) > 0`.
- `test_activeAssetCtx_fields`: Create OI event with `funding_rate=0.0001, mark_px=50000.0, oracle_px=49900.0, open_interest=1234.5`; call `engine.on_event(oi_event)`; assert `engine.get_snapshot(symbol)["funding_rate"] == 0.0001` and `mark_px == 50000.0` and `oracle_px == 49900.0`.
- `test_bar_close_triggers_5m`: Feed 5 consecutive 1m Candle events with timestamps straddling a 5m boundary; assert `CandleAggregator.on_1m_close()` returns a 5m `ClosedBar` on the 5th call.
- `test_15m_boundary`: Feed 15 1m bars across a 15m boundary; assert 15m ClosedBar emitted exactly once.
- `test_performance`: Use `time.perf_counter()` around 1000 Candle.on_event calls; assert average < 5ms (5000ms total / 1000).
- `test_redis_write`: Use fakeredis; after 14 1m bars, assert `redis_ops.string_get(hl_features("BTC"))` is non-None and `json.loads(...)["atr_1m"]` is not None.
- `test_spread_bps`: `spread_bps(100.0, 100.1)` ≈ 10.0 bps (0.1/100.05 * 10_000).
- `test_ofi_bullish`: Prev bids = [[100, 5]]; curr bids = [[100, 8]]; → ofi > 0.

**integration:** None required for this PR — pure unit tests with fakeredis are sufficient.

## Do Not Touch

- `src/contracts/` — Polymarket contracts; no HL dependency
- `src/agents/` — No agent changes in this PR
- `src/executor/`, `src/risk/`, `src/playbook/`, `src/learner/` — Polymarket pipeline; untouched
- `src/market_data/collector.py` — MarketDataCollector unchanged (feature engine is separate consumer)
- `src/venues/hyperliquid/ws_client.py` — WS client unchanged
- `src/backtest/replay.py` — Replay runner unchanged
- `src/monitoring/latency.py` — LatencyTracker unchanged
- `config/hyperliquid.yaml` — no config changes

## Pre-conditions / Notes

- `OI` domain event is currently: `exchange_ts, market, open_interest` only. New fields are optional with default `None` — fully backwards-compatible.
- `normalize.py._normalize_oi()` wraps all field extraction in try/except already — safe to add new `.get()` calls.
- `Candle.exchange_ts` = open time (milliseconds). A candle "closes" when the NEXT candle arrives. `CandleAggregator` uses the INCOMING candle's timestamp to determine if the PREVIOUS bucket is now complete and should be flushed.
- Wall-clock boundary formula: bucket = `ts_ms // interval_ms * interval_ms`. A new bucket means the old one is closed.
- `OnlineFeatureEngine` is synchronous (no asyncio). Called from within `_on_message` callbacks or batch replay — must be fast.
- The `FEATURE_NAMES` list in `registry.py` must exactly match all keys in the snapshot dict (used by downstream consumers to validate snapshot completeness).
- `StreamingVWAP.reset()` should be called at the start of each trading day (caller's responsibility); no auto-reset in this PR.
- All TA classes must return `None` (not `0.0`) during warmup — risk gate (HL-PR-09) uses `None` check to detect pre-warmup state.
- No Redis TTL on `hl:features:{symbol}:latest` — features persist until overwritten.
- Import: `from domain import Trade, L2Book as L2BookEvent, Candle, OI` inside `online.py` to disambiguate from `market_data.orderbook.OrderBook`.
