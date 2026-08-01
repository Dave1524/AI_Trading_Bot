# Diagnosis: Hyperliquid dashboard fields empty — feature snapshot never written to Redis
**Track:** Hyperliquid  **Date:** 2026-03-15
**Reported symptom:** Oracle, Open Interest, Funding Rate, Spread, VWAP, EMA 20, Imbalance, Setup, Confidence, Signal Age, Feed Latency, Risk Utilization all show `—` in the Hyperliquid terminal dashboard.

## Reproduction
```
curl -sf 'http://localhost:8000/api/hl/bootstrap?symbol=BTC' | python3 -m json.tool
```
Output confirms `oraclePrice: null`, `openInterest: null`, `fundingRate: null`, `spreadBps: null`, `l2Imbalance: null`, `vwap1m: null`, `ema20: null`, `updatedTs: null`.

## Root cause

### Root Cause 1 (Critical) — Missing `activeAssetCtx` WS subscription
`src/agents/hl_agent.py:121-123` only subscribes to three channels:
```python
self._ws.subscribe("l2Book", symbol)
self._ws.subscribe("trades", symbol)
self._ws.subscribe("candle", symbol, interval="1m")
```
There is **no `activeAssetCtx` subscription**. This is the channel that delivers oracle price, mark price, open interest, and funding rate. Without it:
- `OnlineFeatureEngine._on_oi()` is never called
- `self._macro[symbol]` dict is never populated
- `oracle_px`, `open_interest`, `funding_rate`, and `mark_px` (from OI) are always `null` in the snapshot

The normalizer at `src/venues/hyperliquid/normalize.py:49-50` already handles `activeAssetCtx` → `OI` conversion correctly — the subscription is simply missing.

### Root Cause 2 (Critical) — Candle events not arriving → `hl:features:BTC:latest` never written
Redis inspection confirms `hl:stream:BTC:candle` has **0 entries** despite the agent having been running since 08:12 today (PID 5098) with a candle subscription active. As a result:
- `OnlineFeatureEngine._on_candle()` / `_on_bar_close()` are never called
- `_write_snapshot()` is never triggered
- The Redis key `hl:features:BTC:latest` **does not exist**
- The dashboard API's `_latest_feature_snapshot()` (`src/dashboard_api/routes/hyperliquid.py:121-127`) reads that key → gets an empty dict → every `feature_snapshot.get(...)` returns `None`

The candle subscription format sent is `{"type": "candle", "coin": "BTC", "interval": "1m"}` which matches the HL WS API. The WS client connects to testnet (`wss://api.hyperliquid-testnet.xyz/ws`) because `run_hl.py` defaults `--testnet=True`. **Testnet may have limited or no candle stream data**, or the subscription may fail silently (normalizer swallows exceptions at `normalize.py:53`).

Meanwhile L2Book and Trade events ARE arriving live (confirmed: l2book stream has 5703 entries, newest at exchange_ts ~08:35 today; trade stream has 124 entries).

### Root Cause 3 (Contributing) — Microstructure not written on L2Book updates
`OnlineFeatureEngine._on_l2book()` (line 158) computes spread_bps, l2_imbalance, ofi, and depth metrics and stores them in `self._micro[symbol]`, but does **not** call `_write_snapshot()`. The comment says "no Redis write". These values are only included in the Redis snapshot when a candle bar closes or an OI event arrives. So even if Root Cause 2 were fixed, microstructure fields could be up to 1 minute stale in the dashboard.

## Data flow trace
```
Hyperliquid WS
  │
  ├─ l2Book → HLWebSocketClient → normalize → L2Book event → StreamWriter → hl:stream:BTC:l2book ✓ (5703 entries, live)
  ├─ trades → HLWebSocketClient → normalize → Trade events  → StreamWriter → hl:stream:BTC:trade ✓ (124 entries)
  ├─ candle → HLWebSocketClient → normalize → Candle event  → StreamWriter → hl:stream:BTC:candle ✗ (0 entries — never arrives)
  └─ activeAssetCtx → (NOT SUBSCRIBED) ✗

OnlineFeatureEngine
  ├─ on_event(L2Book) → _on_l2book → self._micro[BTC] updated (in-memory only, no Redis write) ← RC3
  ├─ on_event(Candle) → _on_candle → CandleAggregator → _on_bar_close → _write_snapshot() ← NEVER FIRES (RC2)
  └─ on_event(OI)    → _on_oi → self._macro[BTC] updated → _write_snapshot() ← NEVER FIRES (RC1)

Redis key hl:features:BTC:latest → DOES NOT EXIST ✗

Dashboard API:
  _latest_feature_snapshot() → reads hl:features:BTC:latest → empty dict {} ← ALL FIELDS NULL
  _top_bar() → price: fallback to candles_1m[-1]["close"] ✓ (remote fetch works)
              oracle_px: None (no fallback) → "—"
              openInterest: None → "—"
              fundingRate: None → "—"
  market dict → spreadBps/l2Imbalance/vwap1m/ema20: all None → "—"
  _latest_signal() → reads hl:signals:BTC stream (empty, no signals) → all None → "—"
```

## Affected files
- `src/agents/hl_agent.py:121-123` — missing `activeAssetCtx` subscription (RC1)
- `src/agents/hl_agent.py:119-126` — candle subscription may not work on testnet (RC2)
- `src/features/online.py:158-179` — `_on_l2book` doesn't call `_write_snapshot()` (RC3)
- `src/dashboard_api/routes/hyperliquid.py:121-127` — `_latest_feature_snapshot()` has no fallback when key is missing (RC4, secondary)

## Suggested fix

### Fix 1 — Add `activeAssetCtx` subscription in `hl_agent.py` (high priority, easy)
In `hl_agent.py` `run()`, after the existing subscriptions:
```python
self._ws.subscribe("activeAssetCtx", symbol)
```
This immediately enables oracle_px, mark_px, open_interest, and funding_rate — the normalizer already handles the `activeAssetCtx` channel. This will also cause `_write_snapshot()` to fire for the first time, unblocking the feature key creation.

### Fix 2 — Debug candle subscription (high priority)
Two options:
  a. **Check if testnet sends candle data**: Subscribe and log raw WS messages for the `candle` channel; if the testnet doesn't send data, switch to mainnet (`config/hyperliquid.yaml` already has `testnet: false`; remove the `--testnet` override in `run_hl.py` line 58 or change `default=True` to `default=False`).
  b. **Write microstructure snapshot on L2Book events too**: Change `_on_l2book()` at `features/online.py:158` to call `self._write_snapshot(symbol)` after updating `self._micro[symbol]`. This is the more robust fix — the snapshot will be written on every L2Book update (~1Hz), keeping values fresh without needing candle events.

### Fix 3 — Write feature snapshot on L2Book events (medium priority, good for microstructure freshness)
In `OnlineFeatureEngine._on_l2book()` at `features/online.py:179`, after updating `self._micro[symbol]`, add:
```python
self._write_snapshot(symbol)
```
This ensures spread_bps, l2_imbalance, and mark_px (once OI arrives) are always fresh in the dashboard, regardless of candle bar timing.

### Fix 4 — Dashboard API fallback for oracle/OI/funding (medium priority)
In `_top_bar()` at `dashboard_api/routes/hyperliquid.py:429`, add a REST fallback when oracle/OI/funding are null:
The `HLInfoClient` already supports these queries. Call `_fetch_remote_meta(symbol)` when the feature snapshot is empty. However, this adds latency to every bootstrap call — Fixes 1 and 3 above are preferable since they fix the pipeline rather than patch the symptom.

## Regression test
- `tests/unit/test_hl_agent.py::test_agent_subscribes_to_active_asset_ctx` — assert `activeAssetCtx` appears in subscriptions list after `run()` is called
- `tests/unit/test_hl_normalize.py::test_normalize_active_asset_ctx_roundtrip` — ensure normalizer produces valid OI event (may already exist)
- `tests/unit/test_hl_stream_writer.py::test_feature_snapshot_written_after_oi_event` — after injecting OI event through `OnlineFeatureEngine`, verify `hl:features:BTC:latest` key exists in fakeredis with non-null oracle_px

## Related concerns
1. **`run_hl.py` defaults `--testnet=True`** but `config/hyperliquid.yaml` has `testnet: false` — there's a config mismatch. If candle and activeAssetCtx data are absent on testnet but present on mainnet, the solution may be as simple as removing the testnet default. (Add to DOC-010)
2. **candle subscription silent failure** — normalizer at `normalize.py:53` catches `KeyError, ValueError, TypeError, IndexError` and returns `None`. If the Hyperliquid testnet sends candle data with an unexpected structure, it fails silently with no log. Consider adding a warning log in the except clause. (Add to DOC-010)
3. **Signals depend on candle bar close** (`hl_agent.py:168`) — if Fix 2 uses the L2Book-trigger approach, signals still won't fire until candle events arrive or the strategy is refactored to also run on L2Book updates.
