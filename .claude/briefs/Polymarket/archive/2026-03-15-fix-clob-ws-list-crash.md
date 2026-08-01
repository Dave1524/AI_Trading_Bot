# Diagnosis: CLOB WebSocket crashes on list-format server message
**Track:** Polymarket  **Date:** 2026-03-15
**Reported symptom:** BTC price feed score 127s+ old; data pipeline logs show tight connect/disconnect loop every ~1s

## Reproduction

```bash
docker compose logs data_pipeline --tail=20
# Shows infinite:
# [CLOB-WS] Connected
# [CLOB-WS] Disconnect: 'list' object has no attribute 'get'. Reconnecting in 1.0s
```

Also observable via Redis:
```bash
redis-cli ZRANGE "price:btc:1m" -1 -1 WITHSCORES  # score timestamp is stale (120s+)
redis-cli GET "system:data_stale"                  # returns "0" — staleness guard never fires
```

## Root cause

`src/data_pipeline/clob_ws_client.py:205` — `_handle_message` calls `data.get("event_type")` after `json.loads(raw)`, but the Polymarket CLOB WS server sends some messages (likely the first message on connect, e.g., an initial snapshot) as a **JSON array** instead of a dict:

```python
# Line 204-205 in _handle_message:
data = json.loads(raw)
event_type = data.get("event_type")   # AttributeError when data is a list
```

`AttributeError` is **not** in the `except` tuple on line 212:
```python
except (json.JSONDecodeError, KeyError, TypeError, ValueError) as e:
```

So the `AttributeError` propagates up through `_reader` → `asyncio.gather` → `_async_loop`, which logs it as a "Disconnect" and reconnects. The reconnect delay **never grows** because `delay` is reset to `reconnect_base_delay` every time a connection is established (line 117), and the crash happens on the first message — so the client spins at 1-second intervals forever.

## Data flow trace

```
Polymarket CLOB WS server
  │  sends first message as JSON array: [{"event_type": "best_bid_ask", ...}]
  ▼
ClobWsClient._reader (line 144-148)  — receives raw message, calls _handle_message
  ▼
ClobWsClient._handle_message (line 198)
  │  json.loads(raw) → list  ← OK
  │  data.get("event_type")  ← AttributeError raised here (line 205)
  │  except clause does NOT catch AttributeError  ← BROKEN
  ▼
AttributeError bubbles to _async_loop (line 127-130)
  │  logs as "Disconnect: 'list' object has no attribute 'get'"
  │  resets delay to reconnect_base_delay (line 117 next iter)
  ▼
Reconnects immediately, crashes again — tight loop every ~1s
  │
  ▼
price:btc:1m sorted set  — last written score stays stale (no new writes)
system:data_stale         — remains "0" (staleness guard checks wall clock differently;
                            the 30s gate did not trigger during this session)
```

## Affected files

- `src/data_pipeline/clob_ws_client.py:205` — `data.get()` called without checking `isinstance(data, dict)`
- `src/data_pipeline/clob_ws_client.py:212` — `except` clause missing `AttributeError`
- `tests/unit/test_clob_ws_client.py` — no test covering list-format messages

## Suggested fix

In `_handle_message`, handle the list case before calling `.get()`:

```python
def _handle_message(self, raw: str | bytes) -> None:
    try:
        if isinstance(raw, bytes):
            raw = raw.decode("utf-8")
        if raw.strip() == "PONG":
            return
        data = json.loads(raw)
        # Polymarket WS sometimes sends a list of events in a single frame
        if isinstance(data, list):
            for item in data:
                if isinstance(item, dict):
                    self._dispatch(item)
            return
        if isinstance(data, dict):
            self._dispatch(data)
    except (json.JSONDecodeError, KeyError, TypeError, ValueError, AttributeError) as e:
        logger.debug("[CLOB-WS] Parse error: %s", e)

def _dispatch(self, data: dict) -> None:
    event_type = data.get("event_type")
    if event_type == "best_bid_ask":
        self._handle_best_bid_ask(data)
    elif event_type == "book":
        self._handle_book(data)
    elif event_type == "price_change":
        self._handle_price_change(data)
```

Alternatively (minimal change): add the `isinstance` guard inline and add `AttributeError` to the `except`.

## Regression test

Add to `tests/unit/test_clob_ws_client.py`:

```python
def test_handle_message_array_of_events_updates_odds():
    """Server may send a list of events in a single WS frame."""
    client = ClobWsClient()
    msg = [
        {
            "event_type": "best_bid_ask",
            "asset_id": "token_list_test",
            "best_bid": "0.40",
            "best_ask": "0.44",
            "timestamp": str(int(time.time() * 1000)),
        }
    ]
    client._handle_message(json.dumps(msg))
    odds = client.get_odds("token_list_test")
    assert odds is not None
    assert odds.best_bid == 0.40
    assert odds.best_ask == 0.44

def test_handle_message_array_does_not_crash():
    """List-format message must not crash and must not disconnect the WS."""
    client = ClobWsClient()
    client._handle_message("[]")          # empty list — no crash
    client._handle_message('[{"x": 1}]')  # list of unknown event — no crash
    assert client.get_odds("any") is None
```

## Related concerns

- `system:data_stale` did not flip to "1" despite ~2 minutes of stale price data. The staleness guard logic in `src/domain/clock.py` should be checked — it may only activate for HL clock skew, not for Polymarket data pipeline failures. Worth adding a separate Polymarket data freshness watchdog that sets `system:data_stale="1"` if `price:btc:1m` has not been updated in >30s. Add to DOC-010.
- Reconnect delay is reset on every successful connection (line 117). Since the crash happens on the first message (not during the connection handshake), the backoff never engages. The delay reset should happen only after the first *successful message* is processed, not on connection open. Add to DOC-010.
