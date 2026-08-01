# Brief: HL-PR-13 Paper Sim (Enhanced Paper Execution Simulator)
**Spec:** N/A  **Date:** 2026-03-05

## Acceptance criteria
1. IOC fill sweeps L2 asks (longs) / bids (shorts) in price-priority order up to `order.size`; any remaining quantity is returned as unfilled (no retry).
2. Reject with `reason="min_notional"` if `order.size * mid_px < min_notional_usd` (default `10.0`).
3. Reject with `reason="oracle_distance"` if `|entry_px - oracle_px| / oracle_px * 10000 > oracle_distance_bps` (default `200`). `entry_px` = best ask for LONG, best bid for SHORT from L2 snapshot.
4. `slippage_bps = (avg_fill_px - mid_px) / mid_px * 10000 * side_sign` (positive = adverse slippage for both longs and shorts). LONG: `side_sign=1`. SHORT: `side_sign=-1`.
5. `latency_ms: float` config parameter injects `time.sleep(latency_ms / 1000)` before returning fill result.
6. `PaperFillResult(filled: bool, filled_size: float, avg_px: float | None, slippage_bps: float | None, reject_reason: str | None)`.
7. `tests/unit/test_hl_paper_sim.py` covers all rejection and fill scenarios.

## Files to modify
_(none — all files are new)_

## Files to create
- `src/execution/__init__.py` — empty package stub
- `src/execution/errors.py` — `HLError(Exception)`, `RetryableError(HLError)`, `RejectError(HLError)` with `reason: str`, `RiskStopError(HLError)`
- `src/execution/validate.py` — `PreTradeValidator(meta: AssetConfig)`: `check_min_notional(size, price) → bool`, `check_oracle_distance(entry_px, oracle_px) → bool`, `check_tick_lot(size, price) → bool`
- `src/execution/paper_sim.py` — `Order`, `PaperSimConfig`, `PaperFillResult`, `PaperSim`
- `tests/unit/test_hl_paper_sim.py` — full unit tests for all AC

## New interfaces

```python
# src/execution/errors.py
class HLError(Exception): ...
class RetryableError(HLError): ...
class RejectError(HLError):
    def __init__(self, reason: str) -> None: ...
    reason: str
class RiskStopError(HLError): ...
```

```python
# src/execution/validate.py
from venues.hyperliquid.meta import AssetConfig

class PreTradeValidator:
    def __init__(self, meta: AssetConfig) -> None: ...
    def check_min_notional(self, size: float, price: float) -> bool:
        # True if size * price >= meta.min_notional; False otherwise
    def check_oracle_distance(self, entry_px: float, oracle_px: float) -> bool:
        # True if |entry_px - oracle_px| / oracle_px * 10000 <= oracle_distance_bps
        # oracle_distance_bps taken from PaperSimConfig (or hardcoded 200 here)
        # Actually: validator just checks the math; threshold passed in or part of config
        # Simplest: check_oracle_distance(entry_px, oracle_px, max_bps=200) → bool
    def check_tick_lot(self, size: float, price: float) -> bool:
        # True if size is a multiple of meta.lot_size AND price is a multiple of meta.tick_size
        # Use math.isclose with relative tolerance = 1e-9
```

```python
# src/execution/paper_sim.py
from __future__ import annotations
from dataclasses import dataclass, field
from domain import Side

@dataclass
class Order:
    market: str              # Symbol
    side: Side               # Side.LONG or Side.SHORT
    size: float              # base currency quantity (e.g. BTC)

@dataclass
class PaperSimConfig:
    min_notional_usd: float = 10.0
    oracle_distance_bps: float = 200.0
    latency_ms: float = 0.0

@dataclass
class PaperFillResult:
    filled: bool
    filled_size: float
    avg_px: float | None
    slippage_bps: float | None
    reject_reason: str | None  # "min_notional" | "oracle_distance" | None

class PaperSim:
    def __init__(self, config: PaperSimConfig = PaperSimConfig()) -> None: ...
    def fill(
        self,
        order: Order,
        l2_snapshot: dict,       # keys: "bids": [[px, sz], ...], "asks": [[px, sz], ...]
        oracle_px: float,
        mid_px: float,
    ) -> PaperFillResult: ...
```

**`fill()` logic (step by step):**
1. Check min_notional: `if order.size * mid_px < config.min_notional_usd → return PaperFillResult(filled=False, filled_size=0.0, avg_px=None, slippage_bps=None, reject_reason="min_notional")`
2. Determine `entry_px`: for LONG → `l2_snapshot["asks"][0][0]` if asks not empty, else `mid_px`; for SHORT → `l2_snapshot["bids"][0][0]` if bids not empty, else `mid_px`
3. Check oracle_distance: `if abs(entry_px - oracle_px) / oracle_px * 10_000 > config.oracle_distance_bps → return PaperFillResult(filled=False, filled_size=0.0, avg_px=None, slippage_bps=None, reject_reason="oracle_distance")`
4. Sleep: `if config.latency_ms > 0: time.sleep(config.latency_ms / 1000)`
5. Sweep L2: for LONG sweep asks ascending; for SHORT sweep bids descending. Accumulate `(qty_taken, px_sum_weighted)` until `remaining == 0` or book exhausted.
6. Compute `avg_fill_px = px_sum_weighted / filled_size` if `filled_size > 0`
7. `side_sign = 1 if order.side == Side.LONG else -1`; `slippage_bps = (avg_fill_px - mid_px) / mid_px * 10_000 * side_sign`
8. `filled = (filled_size == order.size)`
9. Return `PaperFillResult(filled=filled, filled_size=filled_size, avg_px=avg_fill_px, slippage_bps=slippage_bps, reject_reason=None)`
10. If book is empty on target side: `filled_size=0.0`, `avg_px=None`, `slippage_bps=None`, `reject_reason=None`, `filled=False`

**L2 snapshot dict format** (matches `L2Book.to_dict()` output):
```python
{
    "exchange_ts": int,
    "market": "BTC",
    "bids": [[94999.0, 1.5], [94998.0, 2.0]],   # sorted desc by price
    "asks": [[95001.0, 1.0], [95002.0, 3.0]],   # sorted asc by price
}
```

## Test plan
- unit: `tests/unit/test_hl_paper_sim.py` — no Redis, no network, no fixtures

**Test cases (map to AC):**

1. **full_fill_long** — asks with 5 levels totalling 2.0 BTC; order for 1.0 BTC LONG. Assert `filled=True`, `filled_size=1.0`, `avg_px >= asks[0][0]`, `slippage_bps > 0`.

2. **partial_fill_long** — asks total 0.5 BTC; order for 1.0 BTC. Assert `filled=False`, `filled_size=0.5`, `avg_px is not None`, `slippage_bps is not None`, `reject_reason is None`.

3. **empty_book_long** — `asks=[]`. Assert `filled=False`, `filled_size=0.0`, `avg_px is None`, `slippage_bps is None`, `reject_reason is None`.

4. **reject_min_notional** — order size 0.0000999 BTC, mid_px=100_000.0 → notional = $9.99 < $10. Assert `reject_reason == "min_notional"`, `filled=False`.

5. **reject_oracle_distance** — entry_px (best ask) = 102_001.0, oracle_px=100_000.0. Distance = (2001/100000)*10000 = 200.1 bps > 200. Assert `reject_reason == "oracle_distance"`.

6. **slippage_long_positive** — 3-level book, order fills across all 3 levels. `avg_fill_px > mid_px`. Assert `slippage_bps > 0`.

7. **slippage_short_positive** — sweep bids. `avg_fill_px < mid_px`. `side_sign=-1`. Assert `slippage_bps > 0`.

8. **latency_sleep** — `PaperSimConfig(latency_ms=50.0)`; `time.perf_counter()` before/after fill; assert elapsed >= 0.04s (50ms with tolerance for timing jitter).

9. **validator_check_min_notional** — `PreTradeValidator`: size=0.0001, price=100_000 → `check_min_notional` returns False; size=0.001, price=100_000 returns True.

10. **validator_check_oracle_distance** — entry_px=102_001, oracle_px=100_000, max_bps=200 → False; entry_px=101_999 → True.

11. **validator_check_tick_lot** — lot_size=0.001; size=0.003 → True; size=0.0035 → False.

12. **errors_hierarchy** — `assert issubclass(RetryableError, HLError)`, `assert issubclass(RejectError, HLError)`, `assert issubclass(RiskStopError, HLError)`. `RejectError("min_notional").reason == "min_notional"`.

## Do not touch
- `src/executor/` — Polymarket executor; completely separate from HL execution
- `src/domain/` — no changes to event types
- `src/venues/hyperliquid/` — meta.py is imported but not modified
- `src/redis_layer/` — paper_sim has no Redis dependency
- `src/contracts/` — Polymarket contracts; no HL code imports these
- `tests/conftest.py` — no shared fixtures needed

## Pre-conditions / notes
- `src/execution/` does not exist yet — create as a new package (not `src/executor/` which is Polymarket).
- `AssetConfig` is imported from `venues.hyperliquid.meta` — `PreTradeValidator.__init__` takes an `AssetConfig`.
- `Side` is imported from `domain` as `from domain import Side` — `Side.LONG` and `Side.SHORT`.
- The `l2_snapshot` dict is the raw dict (matching `L2Book.to_dict()` output format): bids/asks are `list[list[float]]` with `[price, size]` pairs. Asks are expected ascending by price, bids descending.
- `check_oracle_distance` in `PreTradeValidator` takes `max_bps` as a parameter (not stored on the class) so the threshold can be overridden by `PaperSim` from its config.
- `PaperSim` uses `PreTradeValidator` internally: it should construct one from `AssetConfig` if needed, OR keep validation inline. The spec shows `PaperSim.fill()` as the main entry point — the `PreTradeValidator` is a separate class for external use by an OMS/order manager. `PaperSim` may call the validator internally or replicate the checks.
- Oracle distance `entry_px` derivation: for LONG use `l2_snapshot["asks"][0][0]` (best ask); for SHORT use `l2_snapshot["bids"][0][0]` (best bid). If the relevant side of the book is empty, skip oracle check (no entry_px available) and proceed to sweep — which will return unfilled.
- `make test-hl` runs `tests/unit/test_hl_*.py` — the new test file matches this pattern and will be included.
- PYTHONPATH=src required; all imports are absolute.
