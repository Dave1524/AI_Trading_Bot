# Brief: HL-PR-02 Hyperliquid Meta Bootstrap (Asset IDs, Decimals, Constraints)
**Spec:** N/A (Hyperliquid sprint)  **Date:** 2026-03-04

## Acceptance criteria
1. `load_meta(api_base: str) → HLMeta` parses `meta.universe[].name`, `szDecimals`, `maxLeverage` and wraps each asset in `AssetConfig(symbol, asset_id, tick_size, lot_size, decimals, min_notional)`.
2. `HLMeta.get(symbol: str) → AssetConfig` returns correct config for `"BTC"` and `"ETH"`; raises `KeyError` for unknown symbol.
3. `min_notional` defaults to `10.0` USD if not provided by API.
4. `HLInfoClient(config: HLConfig).get_meta()` calls `/info` with `{"type": "meta"}` payload; returns raw parsed dict.
5. `HLInfoClient.get_mid_prices()` calls `/info` with `{"type": "allMids"}`.
6. `HLConfig` dataclass has fields: `mainnet_api`, `testnet_api`, `mainnet_ws`, `testnet_ws`, `testnet: bool`, `symbols: list[str]`.
7. `tests/unit/test_hl_meta.py` uses mock HTTP and passes.

## Files to modify
_(none)_

## Files to create
- `src/venues/hyperliquid/config.py` — `HLConfig` dataclass + `load_hl_config(path: str) → HLConfig`
- `src/venues/hyperliquid/meta.py` — `AssetConfig`, `HLMeta`, `load_meta(api_base: str) → HLMeta`
- `src/venues/hyperliquid/info_client.py` — `HLInfoClient(config: HLConfig)` with `get_meta()`, `get_mid_prices()`, `get_l2_book(symbol)`
- `tests/unit/test_hl_meta.py` — mock HTTP; assert BTC/ETH configs

## New interfaces

```python
# src/venues/hyperliquid/config.py
@dataclass
class HLConfig:
    mainnet_api: str          # e.g. "https://api.hyperliquid.xyz/info"
    testnet_api: str          # e.g. "https://api.hyperliquid-testnet.xyz/info"
    mainnet_ws: str           # e.g. "wss://api.hyperliquid.xyz/ws"
    testnet_ws: str           # e.g. "wss://api.hyperliquid-testnet.xyz/ws"
    testnet: bool             # True = use testnet endpoints (default False)
    symbols: list[str]        # e.g. ["BTC", "ETH"]

    @property
    def api_url(self) -> str:
        return self.testnet_api if self.testnet else self.mainnet_api

    @property
    def ws_url(self) -> str:
        return self.testnet_ws if self.testnet else self.mainnet_ws

def load_hl_config(path: str) -> HLConfig:
    """Load HLConfig from a YAML file; testnet defaults to False if absent."""

# src/venues/hyperliquid/meta.py
@dataclass
class AssetConfig:
    symbol: str           # e.g. "BTC"
    asset_id: int         # index in universe array (0 = BTC, 1 = ETH, ...)
    tick_size: float      # price step — defaults to 0.01 (not in API response)
    lot_size: float       # min size step = 10 ** -szDecimals
    decimals: int         # szDecimals from API
    min_notional: float   # USD minimum order value — defaults to 10.0

@dataclass
class HLMeta:
    _registry: dict[str, AssetConfig]   # symbol -> AssetConfig (private)

    def get(self, symbol: str) -> AssetConfig:
        """Raises KeyError for unknown symbol."""

    def all_symbols(self) -> list[str]:
        """Returns sorted list of known symbols."""

def load_meta(api_base: str) -> HLMeta:
    """
    POST {api_base} with {"type": "meta"}.
    Parses universe[], builds HLMeta.
    Raises RuntimeError if HTTP fails or response is malformed.
    Must be called only at startup / reconnect — NOT in hot loop.
    """

# src/venues/hyperliquid/info_client.py
class HLInfoClient:
    def __init__(self, config: HLConfig) -> None: ...

    def get_meta(self) -> dict:
        """POST config.api_url with {"type": "meta"}; returns raw parsed dict."""

    def get_mid_prices(self) -> dict:
        """POST config.api_url with {"type": "allMids"}; returns raw parsed dict."""

    def get_l2_book(self, symbol: str) -> dict:
        """POST config.api_url with {"type": "l2Book", "coin": symbol}; returns raw parsed dict."""
```

## Test plan
- **unit:** `tests/unit/test_hl_meta.py`

  Fixture — mock `requests.post` to return:
  ```python
  {
    "universe": [
      {"name": "BTC", "szDecimals": 5, "maxLeverage": 50},
      {"name": "ETH", "szDecimals": 4, "maxLeverage": 50},
    ]
  }
  ```

  Assertions:
  - `HLMeta.get("BTC").asset_id == 0`
  - `HLMeta.get("BTC").lot_size == pytest.approx(10 ** -5)`
  - `HLMeta.get("BTC").decimals == 5`
  - `HLMeta.get("ETH").asset_id == 1`
  - `HLMeta.get("ETH").decimals == 4`
  - `HLMeta.get("BTC").min_notional == 10.0`  (default — not in fixture)
  - `HLMeta.get("UNKNOWN")` raises `KeyError`
  - `load_meta()` calls `requests.post` exactly once (assert `mock.call_count == 1`)
  - `load_meta()` raises `RuntimeError` when `requests.post` raises `requests.RequestException`
  - `load_meta()` raises `RuntimeError` when response JSON missing `"universe"` key
  - `load_hl_config("config/hyperliquid.yaml")` returns `HLConfig` with `testnet=False` (not in YAML)
  - `HLConfig.api_url` returns `mainnet_api` when `testnet=False`
  - `HLConfig.api_url` returns `testnet_api` when `testnet=True`

## Do not touch
- `src/contracts/` — Polymarket contracts
- `src/agents/`, `src/executor/`, `src/risk/` — Polymarket agents/executor/risk
- `src/config/schema.py`, `src/config/loader.py` — Polymarket GlobalConfig (do NOT add HLConfig here)
- `src/domain/` — written by HL-PR-01
- `src/redis_layer/` — no new Redis keys for this PR
- Any existing Polymarket test files

## Pre-conditions / notes
- **HL-PR-01 already merged**: `src/domain/` exists with `events.py`, `types.py`, `__init__.py`. `src/venues/hyperliquid/__init__.py` is a stub.
- **`config/hyperliquid.yaml` already exists** with fields: `mainnet_api`, `testnet_api`, `mainnet_ws`, `testnet_ws`, `symbols`. The `testnet` field is absent — `load_hl_config` must default it to `False`.
- `load_meta(api_base)` uses `requests.post` directly (not `HLInfoClient`) to keep it standalone and easy to mock in tests.
- `tick_size = 0.01` is a hardcoded default — Hyperliquid's `/info meta` response does not include price tick size. Future PRs may update this.
- `min_notional = 10.0` USD is a hardcoded default per §3 of acceptance criteria.
- `asset_id` is the 0-based index of the asset in the `universe` array — BTC is always index 0 on Hyperliquid mainnet.
- `HLInfoClient` uses `requests` (not `aiohttp`) — sync HTTP for metadata; WS client for streaming comes in a later PR.
- If `/info` returns HTTP error or raises `requests.RequestException`, `load_meta` must raise `RuntimeError` — never return stale data.
- No retry logic in this PR — retries belong to the WS reconnect handler that calls `load_meta`.
- Dependencies: `requests`, `pyyaml` (both already in project requirements).
- Run tests with `make test-unit`.
