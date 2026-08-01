# Brief: HL-PR-01 Canonical Event Schemas + Time Semantics + Config
**Spec:** N/A (Hyperliquid sprint)  **Date:** 2026-03-04

## Acceptance criteria
1. `Trade`, `L2Book`, `Candle`, `Funding`, `OI`, `Fill`, `OrderAck` dataclasses each have `to_dict()` / `from_dict(cls, d)` and an `exchange_ts: int` field (ms epoch from exchange).
2. `Side` enum has `LONG` / `SHORT`; `Timeframe` enum has `M1`, `M5`, `M15`.
3. `Symbol` is a typed `str` alias; `Money`, `Bps` are `float` aliases for documentation clarity.
4. `config/hyperliquid.yaml` contains `mainnet_ws`, `testnet_ws`, `mainnet_api`, `testnet_api`, and `symbols: [BTC, ETH]`.
5. All `from_dict` / `to_dict` round-trips produce identical output (no data loss).
6. `tests/unit/test_hl_domain_events.py` covers all 7 event types and passes.

## Files to modify
- `config/defaults.yaml` — append `hyperliquid:` section at end with mode and symbols defaults

## Files to create
- `src/domain/__init__.py` — re-export all public names from events.py and types.py
- `src/domain/events.py` — 7 dataclasses: Trade, L2Book, Candle, Funding, OI, Fill, OrderAck
- `src/domain/types.py` — Symbol, Side, Timeframe, Money, Bps type definitions
- `src/venues/__init__.py` — empty package stub
- `src/venues/hyperliquid/__init__.py` — empty package stub
- `config/hyperliquid.yaml` — Hyperliquid endpoint config
- `tests/unit/test_hl_domain_events.py` — serialization round-trip tests for all 7 types

## New interfaces

### src/domain/types.py
```python
Symbol = str          # typed alias; e.g. "BTC", "ETH"
Money = float         # USD price / amount
Bps = float           # basis points

class Side(str, Enum):
    LONG = "LONG"
    SHORT = "SHORT"

class Timeframe(str, Enum):
    M1 = "M1"
    M5 = "M5"
    M15 = "M15"
```

### src/domain/events.py — all 7 dataclasses
Each dataclass uses `@dataclass` from stdlib. All have:
- `exchange_ts: int` — ms epoch from exchange
- `to_dict(self) -> dict` — produces a JSON-serializable dict (no Enum objects, no tuples)
- `@classmethod from_dict(cls, d: dict) -> Self` — reconstructs from the dict produced by to_dict

**Trade:**
```python
@dataclass
class Trade:
    exchange_ts: int          # ms epoch
    market: Symbol            # e.g. "BTC"
    side: Side                # Side.LONG or Side.SHORT
    price: Money              # fill price
    qty: float                # fill size
    trade_id: str             # exchange trade id
```

**L2Book:**
```python
@dataclass
class L2Book:
    exchange_ts: int
    market: Symbol
    bids: list[list[float]]   # [[price, size], ...] sorted best-first
    asks: list[list[float]]   # [[price, size], ...] sorted best-first
```
Note: bids/asks stored as `list[list[float]]` (not tuples) so they're directly JSON-serializable.
`to_dict()` returns `{"exchange_ts": ..., "market": ..., "bids": [...], "asks": [...]}`.
`from_dict()` reconstructs bids/asks as `list[list[float]]` (not tuples — keep as lists for round-trip equality).

**Candle:**
```python
@dataclass
class Candle:
    exchange_ts: int          # open time ms epoch
    market: Symbol
    timeframe: Timeframe      # M1, M5, M15
    open: Money
    high: Money
    low: Money
    close: Money
    volume: float
    trades: int               # number of trades in candle
```
`to_dict()` serializes `timeframe` as `timeframe.value` (string "M1"/"M5"/"M15").
`from_dict()` reconstructs `timeframe` as `Timeframe(d["timeframe"])`.

**Funding:**
```python
@dataclass
class Funding:
    exchange_ts: int
    market: Symbol
    funding_rate: float       # e.g. 0.0001 = 0.01% per 8h
    premium: float            # mark - index spread
```

**OI (Open Interest):**
```python
@dataclass
class OI:
    exchange_ts: int
    market: Symbol
    open_interest: float      # in base asset units
```

**Fill:**
```python
@dataclass
class Fill:
    exchange_ts: int
    market: Symbol
    side: Side
    price: Money
    qty: float
    fee: Money                # fee paid in USD
    order_id: str
    trade_id: str
```
`to_dict()` serializes `side` as `side.value`.

**OrderAck:**
```python
@dataclass
class OrderAck:
    exchange_ts: int
    market: Symbol
    order_id: str
    side: Side
    price: Money
    qty: float
    status: str               # e.g. "open", "filled", "cancelled", "rejected"
    error: str | None         # None if no error
```
`to_dict()` serializes `side` as `side.value`, `error` as `None` or string.

### src/domain/__init__.py exports
```python
from domain.types import Symbol, Money, Bps, Side, Timeframe
from domain.events import Trade, L2Book, Candle, Funding, OI, Fill, OrderAck

__all__ = [
    "Symbol", "Money", "Bps", "Side", "Timeframe",
    "Trade", "L2Book", "Candle", "Funding", "OI", "Fill", "OrderAck",
]
```

### config/hyperliquid.yaml
```yaml
mainnet_ws: "wss://api.hyperliquid.xyz/ws"
testnet_ws: "wss://api.hyperliquid-testnet.xyz/ws"
mainnet_api: "https://api.hyperliquid.xyz/info"
testnet_api: "https://api.hyperliquid-testnet.xyz/info"
symbols:
  - BTC
  - ETH
```

### config/defaults.yaml addition (append at end)
```yaml
hyperliquid:
  mode: testnet                 # testnet | mainnet
  symbols:
    - BTC
    - ETH
```

## Test plan
- **unit:** `tests/unit/test_hl_domain_events.py`
  - For each of the 7 event types: construct with all fields → `to_dict()` → `from_dict()` → assert equality
  - Assert `exchange_ts` is `int` on reconstructed object
  - Assert `Side.LONG` and `Side.SHORT` exist and their `.value` is a string
  - Assert `Timeframe.M1`, `Timeframe.M5`, `Timeframe.M15` exist
  - Assert `to_dict()` on each type produces only JSON-serializable values (call `json.dumps()` without error)
  - Assert `from_dict(to_dict(obj)) == obj` for all 7 types
  - L2Book: assert bids/asks round-trip as `list[list[float]]` (not tuples)
  - Candle: assert timeframe field round-trips as `Timeframe` enum (not raw string)
  - Trade/Fill/OrderAck/Candle: assert Side/Timeframe fields round-trip as correct enum type

## Do not touch
- `src/contracts/` — Polymarket contracts (TradeLog, StrategySignal, etc.)
- `src/risk/` — Polymarket risk modules
- `src/agents/` — Polymarket agents
- `src/executor/` — Polymarket executor
- `src/config/schema.py` and `src/config/loader.py` — Polymarket config (no new fields in GlobalConfig)
- Any existing Redis key schema
- Any existing test files

## Pre-conditions / notes
- `src/domain/` and `src/venues/` do NOT exist yet — create them fresh
- This PR is schema-only; no business logic, no Redis reads/writes, no async code
- `Symbol = str` (type alias, not NewType) to keep `from_dict` trivial — no casting required
- `Money = float` and `Bps = float` are plain aliases for documentation only
- `Side` and `Timeframe` inherit from `str, Enum` so they serialize cleanly in JSON contexts
- The `PYTHONPATH=src` convention means imports are `from domain.events import Trade` (not `from src.domain...`)
- Run tests with `make test-unit` to verify (sets correct PYTHONPATH)
- No external dependencies needed — stdlib only (`dataclasses`, `enum`, `typing`)
