# PR Title
HL-PR-06: Online Feature Engine (Bar + Microstructure + ActiveAssetCtx)

## Description
Implement streaming feature computation covering bar aggregation (1m candles aggregated to 5m/15m), microstructure metrics (bid-ask spread, L2 order-flow imbalance, OFI, depth-at-bps), and macro context (funding rate, open interest, mark price, oracle price) sourced from `activeAssetCtx` events. Features are published to a Redis hash `hl:features:{symbol}:latest` after each closed bar, making them available to strategy and risk components. TA indicators (ATR, EMA, VWAP, ADX, BBands) are computed in streaming fashion with correct warm-up handling.

## Acceptance Criteria
1. A closed 1m bar triggers 5m and 15m aggregation deterministically by wall-clock boundary (not bar count).
2. `ATR(14,1m)` returns `None` until 14 complete 1m bars have closed; `EMA(9/20/21)` similarly requires warmup.
3. `funding_rate`, `open_interest_usd`, `mark_px`, `oracle_px` are populated in the feature snapshot on each `activeAssetCtx` event.
4. Features written to Redis hash `hl:features:{symbol}:latest` as JSON-encoded string after each bar close.
5. Feature engine processes each event in <5ms on synthetic benchmark (measured in test).
6. `tests/unit/test_hl_features.py` passes, covering ATR warmup, EMA values, imbalance, and activeAssetCtx fields.

## Files to Change / Create
**Create:**
- `src/features/__init__.py` — package stub
- `src/features/online.py` — `OnlineFeatureEngine(redis_ops: RedisOperations)`: `on_event(event)`, `get_snapshot(symbol) → dict`, `_on_bar_close(symbol, tf, bar)`
- `src/features/microstructure.py` — `spread_bps(bid, ask) → float`, `l2_imbalance(bids, asks, depth_levels=5) → float`, `ofi(prev_bids, prev_asks, curr_bids, curr_asks) → float`, `depth_at_bps(side_levels, mid, bps) → float`
- `src/features/ta.py` — `StreamingATR(period=14)`, `StreamingEMA(period)`, `StreamingVWAP()`, `StreamingADX(period=14)`, `StreamingBBands(period=20)`; all have `.update(value) → float | None`
- `src/features/registry.py` — `FEATURE_NAMES: list[str]`; feature dependency declarations
- `src/market_data/candles.py` — `CandleAggregator`: `on_1m_close(bar) → list[ClosedBar]`; returns 5m bar if 5 1m bars accumulated; 15m bar if 15 accumulated
- `src/market_data/orderbook.py` — `L2Book`: `update(l2_event)`, `best_bid() → float | None`, `best_ask() → float | None`, `depth_at_pct(pct: float, side: str) → float`
- `tests/unit/test_hl_features.py` — synthetic event sequence; assert warmup, correct EMA, imbalance sign, activeAssetCtx fields

## Test Plan
- **Unit:** `tests/unit/test_hl_features.py`
  - Feed 13 1m bars: assert `ATR` is `None`; feed 14th: assert `ATR` is float > 0
  - Feed known price sequence; assert `EMA(9)` matches pandas ewm calculation
  - Feed L2 with heavy bid side; assert `l2_imbalance > 0`
  - Feed `activeAssetCtx` event; assert feature snapshot contains `funding_rate`, `mark_px`, `oracle_px`
  - Time 1000 events through engine; assert avg <5ms each

## Risk Notes (§6)
- Volatility lockout (HL-PR-09 risk gate) reads ATR from this engine. Incorrect ATR during warmup → false lockout or missed lockout. Must return `None` (not 0.0) until warm.
- `l2_imbalance` is an entry condition for Trend strategy (HL-PR-08). Sign error = wrong-direction entries.

## Links to Relevant PLAN Sections
- §4 Week 2 Day 6: "Online features (bar + microstructure) + funding/OI/oracle/mark from activeAssetCtx"
- §5 Common primitives (Timeframes, feature inputs for strategies)
- §5.1 Trend entry: "Microstructure confirmation: L2 imbalance > threshold"
- §11 First Implementation Tasks item 6
