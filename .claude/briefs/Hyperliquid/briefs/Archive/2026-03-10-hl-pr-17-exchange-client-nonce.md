# Brief: HL-PR-17 Exchange Client + Nonce Allocator + Retry (Phase 4 Foundation)
**Spec:** N/A  **Date:** 2026-03-10

## Acceptance Criteria

1. `HLExchangeClient` can place, cancel, and modify orders on Hyperliquid testnet (never mainnet in tests). Uses L1 action signing per HL docs (EIP-712-like with nonce + vaultAddress).
2. `NonceAllocator` issues monotonically increasing nonces backed by a Redis counter (`INCR`). Concurrent callers in the same process get unique nonces. Nonces start from `max(redis_counter, time_ms)` on startup to survive restarts without replay.
3. `RetryOrchestrator` classifies `HLError` subclasses and applies policy: `RetryableError` → up to `max_retries` with exponential backoff; `RejectError` → no retry, returns error immediately; `RiskStopError` → activate kill switch + no retry.
4. Pre-trade validation (`PreTradeValidator.check_tick_lot`) uses `tick_size` fetched from the exchange at meta bootstrap time (not hardcoded `0.01`). `AssetConfig.tick_size` is populated from the exchange's `szDecimals` or a separate price-tick lookup.
5. All exchange calls use testnet endpoints only. `HLConfig.testnet=True` is validated at startup; a runtime check raises `ValueError` if someone attempts to instantiate `HLExchangeClient` with `testnet=False` outside of an explicit production flag.
6. Unit tests use mocked `requests.post` — no real HTTP calls. One integration test hits testnet `/info` only (read-only, safe) to verify meta bootstrap returns valid asset data.
7. `exchange_client.py` is **not wired into the live trading path** in this PR — it only exists as a library. `ExecutionRouter.get_adapter()` still raises `NotImplementedError` for live mode. Wire-up is a separate PR after testnet validation.

## Files to Create

- `src/venues/hyperliquid/exchange_client.py` — `HLExchangeClient` (see structure)
- `src/execution/nonce.py` — `NonceAllocator`
- `src/execution/retry.py` — `RetryOrchestrator`
- `tests/unit/test_hl_exchange_client.py` — mocked unit tests
- `tests/unit/test_hl_nonce.py` — unit tests for nonce allocation
- `tests/unit/test_hl_retry.py` — unit tests for retry classification

## Files to Modify

- `src/venues/hyperliquid/meta.py` — `load_meta` + `AssetConfig`: populate `tick_size` from exchange response (see tick_size note below)
- `src/execution/__init__.py` — re-export `NonceAllocator`, `RetryOrchestrator`
- `/Users/davehamelink/.claude/projects/-Users-davehamelink-dev-AI-Trading-Bot/memory/interfaces.md` — append new interface sections
- `Docs/DOC-004-Development_Plan.md` — append HL-PR-17 log row
- `Docs/DOC-009-Lessons_Learned.md` — add HL-PR-17 lessons

## HLExchangeClient Structure

```python
# src/venues/hyperliquid/exchange_client.py
import requests, time, json, hashlib
from eth_account import Account  # pip install eth-account
from eth_account.messages import encode_defunct

class HLExchangeClient:
    """Signs and submits orders to Hyperliquid exchange API.

    Testnet-only unless HYPERLIQUID_ALLOW_MAINNET=1 env var is set.
    All HTTP calls use 10s timeout. Uses nonce_allocator for replay protection.
    """

    def __init__(
        self,
        config: HLConfig,
        private_key: str,          # hex string; loaded from env HYPERLIQUID_PRIVATE_KEY
        nonce_allocator: "NonceAllocator",
        meta: HLMeta,
    ) -> None:
        if not config.testnet and not os.getenv("HYPERLIQUID_ALLOW_MAINNET"):
            raise ValueError("Mainnet requires HYPERLIQUID_ALLOW_MAINNET=1")
        ...

    def place_order(
        self,
        symbol: str,
        side: Side,
        size: float,
        price: float,
        order_type: str = "Limit",   # "Limit" | "Market" (IOC)
        reduce_only: bool = False,
        cloid: str | None = None,     # idempotency key; auto-generated if None
    ) -> OrderAck:
        """Place an order. Returns OrderAck with status 'filled'/'open'/'rejected'."""
        ...

    def cancel_order(self, symbol: str, order_id: str) -> bool:
        """Cancel by order_id. Returns True on success."""
        ...

    def cancel_all(self, symbol: str | None = None) -> int:
        """Cancel all open orders. Returns count cancelled."""
        ...

    def _sign_action(self, action: dict, nonce: int) -> str:
        """EIP-712 signing per Hyperliquid docs."""
        ...

    def _post(self, endpoint: str, payload: dict) -> dict:
        """HTTP POST with 10s timeout; raises RetryableError on 5xx, RejectError on 4xx."""
        ...
```

## NonceAllocator Structure

```python
# src/execution/nonce.py
class NonceAllocator:
    """Redis-backed atomic nonce allocator for Hyperliquid orders.

    On startup: initialises Redis counter to max(current_counter, now_ms).
    Each call to next() returns a unique monotonically increasing int.
    Thread-safe: uses Redis INCR (atomic).
    """
    REDIS_KEY = "hl:nonce:counter"

    def __init__(self, redis_ops: RedisOperations) -> None: ...

    def next(self) -> int:
        """Return next unique nonce. Never re-uses."""
        ...

    def _bootstrap(self) -> None:
        """Set counter to max(current, now_ms) if current < now_ms."""
        ...
```

## RetryOrchestrator Structure

```python
# src/execution/retry.py
class RetryOrchestrator:
    """Classifies HLError subclasses and applies retry policy.

    RetryableError  → retry up to max_retries with exponential backoff (base_delay * 2^attempt)
    RejectError     → no retry; return error immediately
    RiskStopError   → activate kill switch + return error; no retry
    """

    def __init__(
        self,
        max_retries: int = 3,
        base_delay_sec: float = 0.5,
        kill_switch: "HLKillSwitch | None" = None,
    ) -> None: ...

    def run(self, fn: Callable, *args, **kwargs) -> Any:
        """Execute fn with retry policy. Returns result or re-raises on exhaustion."""
        ...
```

## tick_size Fix (meta.py)

The Hyperliquid `/info` meta response includes `universe[i].szDecimals` for lot size precision but not price tick size. However, `universe[i]` also has `marginTableIdx` and optionally `onlyIsolated`. The actual price precision is implied by the asset's traded price magnitude.

**MVP approach**: fetch `allMids` prices at bootstrap and infer tick_size from the price magnitude:
```python
def _infer_tick_size(mid_price: float) -> float:
    """Infer minimum price tick from mid price magnitude.
    BTC ~$50k → tick 0.1; ETH ~$3k → tick 0.01; small → 0.001.
    """
    if mid_price >= 10_000:
        return 0.1
    elif mid_price >= 100:
        return 0.01
    else:
        return 0.001
```
`load_meta` should call `allMids` after fetching universe, then call `_infer_tick_size(mid_prices[symbol])` to populate `AssetConfig.tick_size` instead of hardcoding `0.01`.

## New Interfaces (for memory/interfaces.md)

```
## venues/hyperliquid/exchange_client.py  [HL-PR-17/2026-03-10]
HLExchangeClient(config: HLConfig, private_key: str, nonce_allocator: NonceAllocator, meta: HLMeta)
  # Raises ValueError if config.testnet=False and HYPERLIQUID_ALLOW_MAINNET not set
  .place_order(symbol, side, size, price, order_type="Limit", reduce_only=False, cloid=None) → OrderAck
  .cancel_order(symbol, order_id) → bool
  .cancel_all(symbol=None) → int
  NOTE: testnet-only; private_key from env HYPERLIQUID_PRIVATE_KEY

## execution/nonce.py  [HL-PR-17/2026-03-10]
NonceAllocator(redis_ops: RedisOperations)
  REDIS_KEY = "hl:nonce:counter"
  .next() → int   # atomic INCR; monotonically increasing; bootstrapped to max(counter, now_ms)

## execution/retry.py  [HL-PR-17/2026-03-10]
RetryOrchestrator(max_retries=3, base_delay_sec=0.5, kill_switch=None)
  .run(fn: Callable, *args, **kwargs) → Any
    # RetryableError → retry up to max_retries with base*2^attempt backoff
    # RejectError → return error immediately
    # RiskStopError → kill_switch.activate() + return error
```

## Test Plan

- `tests/unit/test_hl_exchange_client.py`:
  - Mock `requests.post` to return `{"status":"ok","response":{"type":"order","data":{}}}}`
  - Assert `place_order` calls POST with correct action structure
  - Assert testnet guard raises ValueError for mainnet without env var
  - Assert 5xx response raises `RetryableError`; 4xx raises `RejectError`

- `tests/unit/test_hl_nonce.py`:
  - Fakeredis: 10 sequential `next()` calls return 10 unique increasing ints
  - Bootstrap: if Redis counter < now_ms, it is bumped to now_ms

- `tests/unit/test_hl_retry.py`:
  - `RetryableError` retried 3 times then re-raised
  - `RejectError` returned immediately (0 retries)
  - `RiskStopError` calls `kill_switch.activate()` and returns

## Dependencies

- `eth-account` — add to `requirements.txt` (needed for EIP-712 signing)
- All other deps already present

## Do Not Touch

- `src/execution/oms.py` — not wiring exchange client yet (Phase 4 wire-up is separate)
- `src/executor/` — Polymarket executor; do not touch
- Mainnet endpoints — testnet only

## Pre-conditions / Notes

- `HLError`, `RetryableError`, `RejectError`, `RiskStopError` already defined in `src/execution/errors.py` (HL-PR-13)
- `OrderAck` domain event already defined in `src/domain/events.py`
- `HLConfig.api_url` returns testnet URL when `HLConfig.testnet=True`
- Private key must come from environment variable only; never from config YAML
- `cloid` (client order ID) is a UUID4 string generated on each call if not provided — ensures idempotency on retry
