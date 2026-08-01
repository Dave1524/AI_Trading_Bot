# Brief: HL-PR-03 WS Multiplexer (Subscriptions + Ping + Reconnect + Snapshot Handling)
**Spec:** N/A (Hyperliquid sprint)  **Date:** 2026-03-04

## Acceptance criteria
1. Client sends `{"method": "ping"}` every 15s; connection considered stale if no `pong` within 5s.
2. Reconnect uses exponential backoff: delays are 1s, 2s, 4s, …, capped at 30s.
3. On reconnect, events with `isSnapshot=True` are forwarded to callback with `snapshot=True` flag set.
4. Supports up to 10 concurrent subscriptions (5 topics × 2 symbols) without dropping messages.
5. WS disconnection increments an internal `disconnect_count` counter; emitted via `get_stats() → dict`.
6. `normalize_message(raw: dict) → domain event | None` converts venue-specific dicts to canonical `domain.events.*` types; returns `None` for unrecognised message types.
7. `tests/unit/test_hl_ws_client.py` passes with a mock WS server.

## Files to modify
_(none)_

## Files to create
- `src/venues/hyperliquid/ws_client.py` — `HLWebSocketClient` class (see interface below)
- `src/venues/hyperliquid/normalize.py` — `normalize_message(raw: dict) → domain event | None`
- `tests/unit/test_hl_ws_client.py` — all unit tests (no live WS; mocked with `unittest.mock`)

## New interfaces

```python
# src/venues/hyperliquid/ws_client.py

MAX_SUBSCRIPTIONS = 10
PING_INTERVAL_SEC = 15.0
PONG_TIMEOUT_SEC = 5.0
RECONNECT_DELAY_MIN = 1.0
RECONNECT_DELAY_MAX = 30.0

class HLWebSocketClient:
    def __init__(self, config: HLConfig, on_message_cb: Callable) -> None:
        """
        config        — HLConfig; ws_url used for connection
        on_message_cb — called as on_message_cb(event, snapshot: bool)
                        where event is a domain event, snapshot=True on isSnapshot messages
        """
        self._config: HLConfig
        self._on_message_cb: Callable
        self._subscriptions: list[dict]   # [{"type": topic, "coin": coin}, ...]
        self._disconnect_count: int = 0
        self._ws: Any = None              # active websockets connection or None
        self._running: bool = False
        self._loop_task: asyncio.Task | None = None

    async def connect(self) -> None:
        """Start the reconnect loop as a background asyncio task."""

    async def disconnect(self) -> None:
        """Stop the loop, close WS, cancel task."""

    def subscribe(self, topic: str, coin: str) -> None:
        """
        Register a subscription. Appends {"type": topic, "coin": coin} to
        self._subscriptions. Subscriptions are re-sent to WS on each (re)connect.
        Raises RuntimeError("Subscription cap (10) exceeded") if len >= 10.
        """

    async def send_ping(self) -> None:
        """Send {"method": "ping"} on the active WS. No-op if not connected."""

    async def _reconnect_loop(self) -> None:
        """
        Main loop: connect → message_loop → on failure increment disconnect_count,
        sleep(delay), double delay (capped at RECONNECT_DELAY_MAX), retry.
        Resets delay to RECONNECT_DELAY_MIN on successful connect.
        Re-sends all subscriptions via websockets.connect context manager after each connect.
        """

    async def _message_loop(self, ws) -> None:
        """
        Read messages with asyncio.wait_for(ws.recv(), timeout=1.0).
        On each receive:
          - If channel == "pong": record last_pong_ts, continue
          - If time since last ping >= PING_INTERVAL_SEC: call send_ping()
          - If time since last pong > PING_INTERVAL_SEC + PONG_TIMEOUT_SEC: raise ConnectionError
          - Otherwise: call _dispatch_message(raw)
        On asyncio.TimeoutError: check ping interval + pong timeout, continue.
        """

    def _dispatch_message(self, raw: dict) -> None:
        """
        Extract isSnapshot flag, normalize raw to domain event,
        call on_message_cb(event, snapshot=is_snapshot) if event is not None.
        """

    def get_stats(self) -> dict:
        """Returns {"disconnect_count": int, "subscription_count": int}"""


# Module-level helper (also used by _dispatch_message):
def _extract_snapshot_flag(raw: dict) -> bool:
    """Returns raw["data"]["isSnapshot"] if data is dict, else False."""


# src/venues/hyperliquid/normalize.py

# Channel-to-handler mapping
_INTERVAL_TO_TIMEFRAME: dict[str, Timeframe] = {
    "1m": Timeframe.M1,
    "5m": Timeframe.M5,
    "15m": Timeframe.M15,
}
_HL_SIDE_MAP: dict[str, Side] = {
    "B": Side.LONG,   # Buy  = LONG
    "A": Side.SHORT,  # Ask/Sell = SHORT
}

def normalize_message(raw: dict) -> Trade | L2Book | Candle | OI | None:
    """
    Convert raw Hyperliquid WS message to canonical domain event.

    Channel routing:
      "trades"         → Trade (first item in data list; None if empty)
      "l2Book"         → L2Book
      "candle"         → Candle (timeframe from data["i"] via _INTERVAL_TO_TIMEFRAME)
      "activeAssetCtx" → OI (open_interest from data["ctx"]["openInterest"])
      "bbo"            → None  (no domain type; consumer uses l2Book instead)
      "pong"           → None  (heartbeat)
      anything else    → None

    All field parsing wrapped in try/except (KeyError, ValueError, TypeError) → None.
    exchange_ts for OI: int(time.time() * 1000)  — not present in activeAssetCtx message.
    """
```

### Hyperliquid WS message formats (reference for normalize.py)

**trades:**
```json
{"channel": "trades", "data": [{"coin": "BTC", "side": "B", "px": "50000.0", "sz": "0.01", "time": 1700000000000, "tid": 12345}]}
```

**l2Book:**
```json
{"channel": "l2Book", "data": {"coin": "BTC", "time": 1700000000000, "levels": [[{"px": "50000", "sz": "1.5", "n": 2}], [{"px": "50001", "sz": "1.2", "n": 1}]], "isSnapshot": true}}
```
- `levels[0]` = bids list, `levels[1]` = asks list
- Each level entry: `{"px": str, "sz": str, "n": int}` — convert px/sz to float

**candle:**
```json
{"channel": "candle", "data": {"t": 1700000000000, "T": 1700000060000, "s": "BTC", "i": "1m", "o": "50000", "h": "50100", "l": "49900", "c": "50050", "v": "100.5", "n": 500}}
```
- `s` = symbol, `i` = interval string, `t` = open time ms

**activeAssetCtx:**
```json
{"channel": "activeAssetCtx", "data": {"coin": "BTC", "ctx": {"funding": "0.0001", "openInterest": "12345.67", "markPx": "50000.0"}}}
```

**pong:**
```json
{"channel": "pong"}
```

**Subscribe message to send:**
```json
{"method": "subscribe", "subscription": {"type": "trades", "coin": "BTC"}}
```

## Test plan

### `tests/unit/test_hl_ws_client.py`

**Fixtures:**
```python
@pytest.fixture
def config() -> HLConfig:
    return HLConfig(
        mainnet_api="https://api.hyperliquid.xyz/info",
        testnet_api="https://api.hyperliquid-testnet.xyz/info",
        mainnet_ws="wss://api.hyperliquid.xyz/ws",
        testnet_ws="wss://api.hyperliquid-testnet.xyz/ws",
        testnet=True,
        symbols=["BTC", "ETH"],
    )
```

**Test: ping sends correct message**
```python
@pytest.mark.asyncio
async def test_send_ping_sends_correct_json(config):
    client = HLWebSocketClient(config, lambda e, snapshot=False: None)
    mock_ws = AsyncMock()
    client._ws = mock_ws
    await client.send_ping()
    mock_ws.send.assert_called_once_with(json.dumps({"method": "ping"}))
```

**Test: send_ping no-ops when not connected**
```python
@pytest.mark.asyncio
async def test_send_ping_noop_when_not_connected(config):
    client = HLWebSocketClient(config, lambda e, snapshot=False: None)
    # _ws is None by default; should not raise
    await client.send_ping()
```

**Test: subscribe up to 10 no error**
```python
def test_subscribe_10_no_error(config):
    client = HLWebSocketClient(config, lambda e, snapshot=False: None)
    topics = ["trades", "l2Book", "bbo", "candle", "activeAssetCtx"]
    for topic in topics:
        for coin in ["BTC", "ETH"]:
            client.subscribe(topic, coin)
    assert client.get_stats()["subscription_count"] == 10
```

**Test: subscribe 11th raises RuntimeError**
```python
def test_subscribe_11th_raises(config):
    client = HLWebSocketClient(config, lambda e, snapshot=False: None)
    for i in range(10):
        client.subscribe("trades", f"COIN{i}")
    with pytest.raises(RuntimeError, match="cap"):
        client.subscribe("trades", "COIN10")
```

**Test: reconnect uses exponential backoff**
```python
@pytest.mark.asyncio
async def test_reconnect_exponential_backoff(config):
    """Delays follow 1.0, 2.0, 4.0, 8.0 sequence."""
    sleep_calls = []

    async def counting_sleep(delay):
        sleep_calls.append(delay)
        if len(sleep_calls) >= 4:
            raise asyncio.CancelledError()

    client = HLWebSocketClient(config, lambda e, snapshot=False: None)
    client._running = True

    with patch("venues.hyperliquid.ws_client.websockets.connect", side_effect=ConnectionError("down")), \
         patch("venues.hyperliquid.ws_client.asyncio.sleep", counting_sleep):
        try:
            await client._reconnect_loop()
        except asyncio.CancelledError:
            pass

    assert sleep_calls[:4] == [1.0, 2.0, 4.0, 8.0]
```

**Test: disconnect_count increments on failure**
```python
@pytest.mark.asyncio
async def test_disconnect_count_increments(config):
    sleep_calls = []

    async def limited_sleep(delay):
        sleep_calls.append(delay)
        if len(sleep_calls) >= 2:
            raise asyncio.CancelledError()

    client = HLWebSocketClient(config, lambda e, snapshot=False: None)
    client._running = True

    with patch("venues.hyperliquid.ws_client.websockets.connect", side_effect=ConnectionError("down")), \
         patch("venues.hyperliquid.ws_client.asyncio.sleep", limited_sleep):
        try:
            await client._reconnect_loop()
        except asyncio.CancelledError:
            pass

    assert client.get_stats()["disconnect_count"] >= 2
```

**Test: snapshot flag passed to callback**
```python
def test_snapshot_flag_forwarded_to_callback(config):
    received = []
    def on_msg(event, snapshot=False):
        received.append((event, snapshot))

    client = HLWebSocketClient(config, on_msg)
    raw = {
        "channel": "l2Book",
        "data": {
            "coin": "BTC",
            "time": 1700000000000,
            "levels": [
                [{"px": "50000", "sz": "1.5", "n": 1}],
                [{"px": "50001", "sz": "1.2", "n": 1}],
            ],
            "isSnapshot": True,
        },
    }
    client._dispatch_message(raw)

    assert len(received) == 1
    event, snapshot = received[0]
    assert snapshot is True
    assert isinstance(event, L2Book)
```

**Test: non-snapshot message passes snapshot=False**
```python
def test_non_snapshot_flag_is_false(config):
    received = []
    client = HLWebSocketClient(config, lambda e, snapshot=False: received.append(snapshot))
    raw = {
        "channel": "l2Book",
        "data": {"coin": "BTC", "time": 1700000000000, "levels": [[], []]},
    }
    client._dispatch_message(raw)
    assert received == [False]
```

**Test: unknown channel not forwarded to callback**
```python
def test_unknown_channel_not_dispatched(config):
    received = []
    client = HLWebSocketClient(config, lambda e, snapshot=False: received.append(e))
    client._dispatch_message({"channel": "unknown_xyz", "data": {}})
    assert received == []
```

### `normalize_message` unit tests (same file)

```python
def test_normalize_unknown_returns_none():
    assert normalize_message({"channel": "unknown_xyz", "data": {}}) is None

def test_normalize_pong_returns_none():
    assert normalize_message({"channel": "pong"}) is None

def test_normalize_bbo_returns_none():
    assert normalize_message({"channel": "bbo", "data": {"coin": "BTC", "time": 1, "bbo": []}}) is None

def test_normalize_trade_returns_trade():
    raw = {"channel": "trades", "data": [{"coin": "BTC", "side": "B", "px": "50000.0", "sz": "0.01", "time": 1700000000000, "tid": 12345}]}
    event = normalize_message(raw)
    assert isinstance(event, Trade)
    assert event.market == "BTC"
    assert event.price == 50000.0
    assert event.qty == 0.01
    assert event.side == Side.LONG
    assert event.trade_id == "12345"
    assert event.exchange_ts == 1700000000000

def test_normalize_trade_sell_side():
    raw = {"channel": "trades", "data": [{"coin": "ETH", "side": "A", "px": "2500.0", "sz": "0.1", "time": 1700000001000, "tid": 99}]}
    event = normalize_message(raw)
    assert isinstance(event, Trade)
    assert event.side == Side.SHORT

def test_normalize_trade_empty_list_returns_none():
    assert normalize_message({"channel": "trades", "data": []}) is None

def test_normalize_l2book_returns_l2book():
    raw = {
        "channel": "l2Book",
        "data": {"coin": "BTC", "time": 1700000000000, "levels": [
            [{"px": "50000", "sz": "1.5", "n": 2}],
            [{"px": "50001", "sz": "1.2", "n": 1}],
        ]},
    }
    event = normalize_message(raw)
    assert isinstance(event, L2Book)
    assert event.market == "BTC"
    assert event.bids == [[50000.0, 1.5]]
    assert event.asks == [[50001.0, 1.2]]

def test_normalize_candle_returns_candle():
    raw = {
        "channel": "candle",
        "data": {"t": 1700000000000, "s": "BTC", "i": "1m", "o": "50000", "h": "50100", "l": "49900", "c": "50050", "v": "100.5", "n": 500},
    }
    event = normalize_message(raw)
    assert isinstance(event, Candle)
    assert event.market == "BTC"
    assert event.timeframe == Timeframe.M1
    assert event.open == 50000.0
    assert event.trades == 500

def test_normalize_active_asset_ctx_returns_oi():
    raw = {
        "channel": "activeAssetCtx",
        "data": {"coin": "BTC", "ctx": {"openInterest": "12345.67", "funding": "0.0001"}},
    }
    event = normalize_message(raw)
    assert isinstance(event, OI)
    assert event.market == "BTC"
    assert event.open_interest == pytest.approx(12345.67)
```

## Do not touch
- `src/contracts/` — Polymarket contracts
- `src/agents/`, `src/executor/`, `src/risk/` — Polymarket agents
- `src/config/schema.py`, `src/config/loader.py` — Polymarket GlobalConfig
- `src/domain/` — read-only; import types, do not modify
- `src/redis_layer/` — no new Redis keys for this PR
- `src/venues/hyperliquid/config.py`, `meta.py`, `info_client.py` — HL-PR-02 output; do not modify
- Any existing Polymarket test files
- `tests/unit/test_hl_meta.py`, `test_hl_domain_events.py`, `test_hl_clock.py` — existing HL tests

## Pre-conditions / notes
- **HL-PR-02 already merged**: `src/venues/hyperliquid/config.py`, `meta.py`, `info_client.py`, `__init__.py` all exist.
- **HL-PR-01 already merged**: `src/domain/` exists with `events.py` (Trade, L2Book, Candle, OI, etc.), `types.py` (Side, Timeframe), `__init__.py`.
- WS library: use `websockets` (async). Import as `import websockets` (already in project requirements per CLAUDE.md).
- `websockets.connect(url)` is an async context manager — wrap in `async with websockets.connect(url) as ws:`.
- Reconnect loop patches: tests patch `venues.hyperliquid.ws_client.websockets.connect` and `venues.hyperliquid.ws_client.asyncio.sleep`.
- `asyncio.wait_for(ws.recv(), timeout=1.0)` — 1s polling timeout so ping/pong checks run frequently.
- Pong timeout logic: pong is stale when `time.monotonic() - last_pong_ts > PING_INTERVAL_SEC + PONG_TIMEOUT_SEC` (20s total). This gives one full ping cycle plus 5s grace.
- The `_message_loop` initialises `last_pong_ts = time.monotonic()` at entry (so fresh connect is not immediately stale).
- `_dispatch_message` is intentionally a sync method (no `async`) — normalization is pure; only the WS recv is async.
- WS circuit breaker (HL-PR-09): this PR tracks `disconnect_count` + timestamp in `get_stats()`. HL-PR-09 reads it.
- Never reconnect faster than `RECONNECT_DELAY_MIN` (1s) — no spin-loop.
- Run tests: `make test-hl` (runs `tests/unit/test_hl_*.py` only).
- `pytest-asyncio` is required for `@pytest.mark.asyncio`. Confirm it is in requirements; if absent, add `pytest-asyncio` to `requirements-dev.txt`.
