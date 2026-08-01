# Diagnosis: HL trade stream stale due to snapshot replay on WS reconnect

**Track:** Hyperliquid  **Date:** 2026-03-15
**Reported symptom:** `hl:stream:BTC:trade` last entry ~17 min ago, `hl:stream:BTC:l2book` is live (9s). WS appears connected but trade events have stopped flowing.

---

## Reproduction

```bash
# Check last 3 trade entries — note stale exchange_ts and duplicate trade_ids:
redis-cli XREVRANGE hl:stream:BTC:trade + - COUNT 3
redis-cli XREVRANGE hl:stream:ETH:trade + - COUNT 3

# Compare against live l2book:
redis-cli XREVRANGE hl:stream:BTC:l2book + - COUNT 2
```

Observed: last two BTC trade entries have **identical** `trade_id=202302947280886` and `exchange_ts=1773559885364` (~25 min old), written at different Redis timestamps (50 s and ~8 min ago respectively). l2book entries carry fresh `exchange_ts` values. ETH trade stream carries `exchange_ts` 159 min old.

Stream sizes confirm the asymmetry:
- `hl:stream:BTC:trade` — **125** entries (mostly snapshot replays)
- `hl:stream:ETH:trade` — **126** entries (same pattern)
- `hl:stream:BTC:l2book` — **6251** entries (live, high-frequency)

---

## Root cause

`HLTradingAgent._on_message()` at **`src/agents/hl_agent.py:156`** ignores the `snapshot` parameter and unconditionally writes every received event to the Redis stream:

```python
def _on_message(self, raw_event: Any, snapshot: bool = False) -> None:
    ...
    self._health.record_event()
    self._stream_writer.write(raw_event)   # ← snapshot=True never checked
    self._feature_engine.on_event(raw_event)
```

When the WS reconnects and re-subscribes to `trades`, the Hyperliquid exchange responds with an `isSnapshot=True` message containing the last N historical trades. `WsClient._dispatch_message()` correctly extracts the flag and calls `_on_message_cb(event, snapshot=True)` for each trade in the snapshot, but the callback discards the flag.

Result: each WS reconnect cycle writes old historical trades (with stale `exchange_ts`) into the stream under fresh Redis entry IDs. Because real-time trades on testnet are infrequent, the stream appears permanently stale — the most recent entries always have old `exchange_ts` values from the last reconnect snapshot.

`hl:stream:BTC:l2book` is unaffected because book updates arrive every few seconds, so even if a snapshot entry is written it is immediately followed by live entries. Trade snapshots have no such natural refresh.

---

## Data flow trace

```
Hyperliquid WS feed
  ↓
HLWebSocketClient._message_loop()        (OK — receives messages, passes to _dispatch_message)
  ↓
HLWebSocketClient._dispatch_message()    (OK — extracts isSnapshot=True, calls callback with snapshot=True)
  ↓
HLTradingAgent._on_message(event, snapshot=True)
  ↓ BROKEN: snapshot flag ignored
StreamWriter.write(event)                (writes stale trade with old exchange_ts to stream)
  ↓
hl:stream:{symbol}:trade                 (appears stale — exchange_ts from 25–159 min ago)
```

Live trade flow path:
```
Hyperliquid WS → _dispatch_message(snapshot=False) → _on_message ignores flag → StreamWriter.write()
```
Live trades ARE written when they arrive. The problem is snapshot trades flood the stream on reconnect and dominate the visible entries, making staleness detection fire incorrectly.

---

## Affected files

- **`src/agents/hl_agent.py:156`** — `self._stream_writer.write(raw_event)` called unconditionally; must be guarded with `if not snapshot`
- **`src/venues/hyperliquid/ws_client.py:166-168`** — passes `snapshot=True` correctly; no change needed
- **`src/venues/hyperliquid/stream_writer.py`** — writes unconditionally; design intent is correct (caller decides what to write); no change needed

---

## Suggested fix

In `src/agents/hl_agent.py`, guard the stream write in `_on_message`:

```python
def _on_message(self, raw_event: Any, snapshot: bool = False) -> None:
    start_ms = time.monotonic() * 1000
    try:
        self._health.record_event()
        if not snapshot:                          # ← ADD THIS GUARD
            self._stream_writer.write(raw_event)
        self._feature_engine.on_event(raw_event)  # keep: seeds initial state from snapshot

        if isinstance(raw_event, Candle) and raw_event.timeframe == Timeframe.M1:
            self._on_bar_close(raw_event.market)
    except Exception:
        logger.error("_on_message: unexpected error", exc_info=True)
    finally:
        elapsed_ms = time.monotonic() * 1000 - start_ms
        self._latency.record("e2e", elapsed_ms)
```

The feature engine SHOULD still receive snapshot events — it needs them to seed initial state (VWAP, ATR warmup, etc.) before live data arrives. Only the Redis stream write needs to be skipped.

---

## Regression test

Add to `tests/unit/test_hl_agent.py`:

```python
class TestSnapshotFiltering:
    def test_snapshot_trade_not_written_to_stream(self):
        """Snapshot trades (isSnapshot=True) must not be written to hl:stream:{symbol}:trade."""
        redis_ops = _make_redis_ops()
        agent = _make_agent(redis_ops)

        from domain import Trade, Side
        trade = Trade(
            exchange_ts=1_000_000,  # intentionally old
            market="BTC",
            side=Side.LONG,
            price=50_000.0,
            qty=0.01,
            trade_id="snap_trade_001",
        )

        agent._on_message(trade, snapshot=True)

        from redis_layer.keys import hl_stream
        entries = agent._redis_ops._client._client.xrange(hl_stream("BTC", "trade"))
        assert len(entries) == 0, "Snapshot trade must not be written to the stream"

    def test_live_trade_written_to_stream(self):
        """Live trades (snapshot=False) must be written to hl:stream:{symbol}:trade."""
        redis_ops = _make_redis_ops()
        agent = _make_agent(redis_ops)

        from domain import Trade, Side
        trade = Trade(
            exchange_ts=1_700_000_000_000,  # fresh ts
            market="BTC",
            side=Side.LONG,
            price=50_000.0,
            qty=0.01,
            trade_id="live_trade_001",
        )

        agent._on_message(trade, snapshot=False)

        from redis_layer.keys import hl_stream
        entries = agent._redis_ops._client._client.xrange(hl_stream("BTC", "trade"))
        assert len(entries) == 1, "Live trade must be written to the stream"
```

---

## Related concerns

1. **Staleness monitoring false-positive** — `HealthChecker` may be reading `exchange_ts` from the trade stream to determine data freshness. If so, snapshot-replayed stale trades will trigger false staleness alarms even when the WS is healthy. The health check should use Redis write-time (entry ID) not `exchange_ts` for freshness. → Add to DOC-010.

2. **Deduplication absent** — No deduplication in `StreamWriter`. If a live trade arrives twice (e.g., duplicate WS message), it is written twice. Consider tracking `trade_id` set to deduplicate, but this is a separate low-priority issue. → Add to DOC-010.

3. **L2Book snapshot written** — L2Book snapshots (initial full book on subscribe) ARE currently written to the stream. This is correct behavior (seeds the book state), but should be confirmed as intended vs. incidental.
