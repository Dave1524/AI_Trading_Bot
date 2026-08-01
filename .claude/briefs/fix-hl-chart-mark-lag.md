# Diagnosis: TradingView chart lags the live MARK price on 5m/15m/1h timeframes
**Track:** Hyperliquid  **Date:** 2026-06-15
**Reported symptom:** A delay/difference between the header MARK price (fed live from the HL websocket) and the price shown on the TradingView candle chart. The chart appears to be "behind" the mark.

## Reproduction
1. Open the HL terminal (`/hyperliquid`), select the **5m** timeframe (as in the report screenshot).
2. Compare the header `MARK` value with the chart's last-candle price label on a moving market.
   - Observed: chart last-bar label ≈ **65,548**, header MARK ≈ **65,503.50** (~44.5 pts / ~6.8 bps apart) while `SPREAD` reads only 0.15 bps — so the gap is **lag, not bid/ask spread or price-type mismatch**.
3. Switch to **1m**: the gap nearly disappears (chart tracks mark within a few seconds).
4. Switch to **1h**: the gap is the largest / most persistent.

The timeframe-dependence (1m fresh, 5m/15m stale, 1h worst) is the tell — and it falls straight out of the aggregator code below, so no live stack was needed to confirm. (Local stack was down during diagnosis: no Redis/:8000; only the Vite frontend on :5173. The screenshot is from the live VPS backend.)

## Root cause

### Primary — higher-timeframe in-progress bar is never persisted until it closes
`CandleAggregator.on_1m_close` (`src/market_data/candles.py:80`) **always** emits a fresh `1m` `ClosedBar` on every (in-progress) 1m WS update, but only emits a `5m`/`15m` `ClosedBar` **when the wall-clock bucket boundary is crossed**:

```python
# src/market_data/candles.py:108-119  (5m; 15m is identical at 121-130)
if self._5m_bucket is None:
    self._5m_bucket = bucket_5m
elif bucket_5m > self._5m_bucket:                 # boundary crossed → emit the OLD bucket
    if self._5m_bars:
        result.append(_aggregate_bars(self._5m_bars, "5m"))
    self._5m_bars = []
    self._5m_bucket = bucket_5m
_append_or_replace(self._5m_bars, bar)            # in-progress bar just accumulates — never emitted
```

The forming 5m/15m bar accumulates in `_5m_bars` / `_15m_bars` but is **never written to `hl:closed_candles:{symbol}:{tf}`** until the bucket closes. So the chart's most-recent 5m bar is the *last fully-closed* 5m bar — its `close` is the price as of the last 5m boundary, up to **5 minutes stale** (15m → up to 15 min). The live in-progress bar that would show the move to the current mark is invisible.

By contrast the **1m** path emits a `ClosedBar` on every WS tick (`candles.py:88-102`), and `_write_closed_candle` (`src/features/online.py:233`) is idempotent per timestamp (remove-at-score + re-add, last-write-wins), so the 1m sorted set's last member tracks the live forming bar. That is why **only the 1m chart looks live**.

The header MARK, meanwhile, is the **live REST order-book mid** refreshed every **1.5s** over SSE (`src/dashboard_api/services/hl/terminal.py:176-183`, `routes/hyperliquid.py` stream loop `asyncio.sleep(1.5)`). Live mark vs. a closed-bar candle = the visible lag.

### Secondary — 1h is never aggregated at all
`CandleAggregator` only holds 5m and 15m state (`candles.py:72-78`); `domain.types.Timeframe` only defines `M1/M5/M15` (`src/domain/types.py:23-25`) — there is **no 1h**. So `hl:closed_candles:{symbol}:1h` is never written, and `load_candles` serves the 1h chart entirely from the REST cache whose TTL is **3600s** (`src/dashboard_api/services/hl/order_book.py:27` `_CACHE_TTL["1h"]=3600`). The 1h chart can be up to **one hour** stale.

### Contributing factors (not the root cause, but they widen the visible gap)
- **No live mark line on the chart.** `TradingViewTerminalChart.tsx` only calls `setData()` (lines 201-202); there is no `createPriceLine`/`addPriceLine`/`.update()` and it never consumes `topBar.price`/`markPrice`. The visible "last price" tag is lightweight-charts' default last-*candle-close* label, not the live mark — so even when candles are fresh, nothing on the chart marks where the mark actually is.
- **5s candle poll.** `useHLCandles` polls every 5000ms (`frontend/hooks/useHLCandles.ts`), adding ≤5s on top of the staleness above.
- **Price-type difference is negligible here.** Candle `close` = last trade; MARK = order-book mid. With `SPREAD` at 0.15 bps this explains <1 pt of the 44.5-pt gap. Lag dominates.

## Data flow trace
```
HL WS candle(1m) ─► HLDataPipelineAgent ─► OnlineFeatureEngine._on_candle (online.py:135)
   └─► CandleAggregator.on_1m_close (candles.py:80)
         ├─ 1m  ClosedBar emitted EVERY in-progress tick ─► _write_closed_candle ─► hl:closed_candles:{sym}:1m   (LIVE ✓)
         ├─ 5m  ClosedBar emitted ONLY at boundary       ─► hl:closed_candles:{sym}:5m   (BROKEN: in-progress bar never written → ≤5min stale)
         ├─ 15m ClosedBar emitted ONLY at boundary       ─► hl:closed_candles:{sym}:15m  (BROKEN: ≤15min stale)
         └─ 1h  NOT AGGREGATED                            ─► hl:closed_candles:{sym}:1h   (NEVER WRITTEN → REST cache, ≤1h stale)

GET /hl/market/{sym}/candles?timeframe=5m ─► order_book.load_candles (order_book.py:101)
   ├─ _load_closed_candles  (reads the sorted set above; last bar = last CLOSED 5m bar)
   └─ if <limit: merge REST cache (TTL 300s for 5m) under local bars (local wins)
   ─► useHLCandles poll(5s) ─► setData() full replace ─► last-candle-close label shown        (LAGS)

GET /hl/stream (SSE, 1.5s) ─► terminal.build_snapshot ─► display_price = REST L2 mid (live)
   ─► topBar.price ─► TerminalHeader "MARK"                                                    (LIVE)
```
Break is at the aggregator emit gate (`candles.py:112`/`124`) — the in-progress higher-TF bar never reaches Redis.

## Affected files
- `src/market_data/candles.py:80-132` — `on_1m_close` emits higher-TF bars only at the boundary; no in-progress emit; no 1h support (`candles.py:72-78`).
- `src/features/online.py:135-146` — `_on_candle` writes only the bars the aggregator emits.
- `src/features/online.py:148-175` — `_on_bar_close` **couples TA-indicator updates with `_write_closed_candle`**; the fix must not route in-progress higher-TF bars through here or it corrupts 5m/15m EMA/ATR.
- `src/features/online.py:233-253` — `_write_closed_candle` is idempotent per timestamp; safe to call repeatedly for a forming bar.
- `src/dashboard_api/services/hl/order_book.py:101-130, 27` — `load_candles` merge + REST cache TTLs (1h = 3600s); the consumer that surfaces the stale last bar.
- `frontend/components/hyperliquid/TradingViewTerminalChart.tsx:197-203` — `setData()` only; no live mark price line.
- `src/domain/types.py:23-25` — `Timeframe` has no `H1`.

## Suggested fix
**Core (backend) — persist the in-progress higher-TF bar, without touching TA.**
1. Add a peek method to `CandleAggregator` (e.g. `current_partial_bars(symbol) -> list[ClosedBar]`) that returns the forming 5m/15m (and 1h, see #3) bar built from `_5m_bars`/`_15m_bars` via the existing `_aggregate_bars`, *without* mutating bucket state.
2. In `OnlineFeatureEngine._on_candle`, after the existing `_on_bar_close` loop over truly-closed bars, write each in-progress higher-TF bar straight to the chart sorted set with `self._write_closed_candle(symbol, partial_bar)` — **do not** call `_on_bar_close` for them (TA indicators must only advance on true closes). Because `_write_closed_candle` is idempotent per timestamp, the forming bar is overwritten as it grows and finalized cleanly when the real close arrives.
   - Result: the 5m/15m chart's last bar tracks live within the 5s poll, matching the 1m chart.
3. Add **1h** aggregation to `CandleAggregator` (`_1H_MS = 3_600_000`, same pattern as 5m/15m) so the 1h chart stops depending on the 3600s REST cache. (No domain `Timeframe.H1` is required — aggregator works on ms buckets and emits the `"1h"` string key the API already reads.)

**Complementary (frontend, optional but directly answers the symptom) — draw a live mark line.**
4. In `TradingViewTerminalChart.tsx`, add a `createPriceLine` on the candle series driven by the SSE `topBar.price` (mark), updated on each snapshot, so the live mark is always a visible horizontal reference regardless of bar state. This is standard terminal UX (HL's own app, Binance, etc.) and makes "candle vs mark" unambiguous even between candle updates.

Recommended order: #1 (root-cause fix) → #3 (closes the 1h gap) → #4 (UX clarity). #1 alone resolves the reported 5m symptom.

## Regression test
- `tests/unit/test_hl_features.py` — feed several in-progress 1m updates within one 5m bucket (no boundary crossing) and assert `hl:closed_candles:{sym}:5m` now contains a member at the **current** 5m bucket ts whose `close` == the latest 1m close (in-progress 5m bar is persisted and tracks live).
- Same file — assert in-progress 5m writes do **not** advance 5m TA (`ema*_5m`/`atr_5m` unchanged until a true boundary close) — guards against re-introducing the TA-corruption bug below.
- Same file — assert a 1h boundary crossing emits a `1h` `ClosedBar` and writes `hl:closed_candles:{sym}:1h`.
- `tests/unit/test_hl_dashboard_api.py` — `load_candles("5m")` returns a last bar at the current (open) 5m bucket once the engine has written an in-progress bar.

## Related concerns (→ DOC-010)
- **In-progress 1m bars already corrupt 1m TA.** `_on_candle` → `_on_bar_close` runs `ema/atr/adx/bb.update(...)` on every in-progress 1m tick (`online.py:160-166`), advancing indicators with non-final closes. Already tracked as chip `task_389775d8`. The fix above must avoid extending this to 5m/15m/1h (hence the explicit "write to chart, not through `_on_bar_close`" constraint).
- **1h served from a 3600s REST cache** is the secondary root cause here and would also surface stale 1h data to any future 1h indicator consumer.
