# Brief: HL-PR-11 Timestamps + Clock Module (Exchange Time Alignment)
**Spec:** N/A (Hyperliquid sprint)  **Date:** 2026-03-04

## Acceptance criteria
1. `SystemClock.now_ms() → int` returns current wall-clock time in milliseconds (not monotonic offset; monotonic_ns is used internally for precision but calibrated to wall-clock).
2. `SystemClock.update_from_exchange(exchange_ts_ms: int)` updates the rolling EMA offset: `offset = α * (local_ms - exchange_ts_ms) + (1 - α) * offset`.
3. `SystemClock.exchange_offset_ms() → int` returns the current EMA offset.
4. `SystemClock.align(exchange_ts_ms: int) → int` returns `exchange_ts_ms + offset`.
5. `SystemClock.skew_ok(threshold_ms: int = 500) → bool` returns `False` if `|offset| > threshold_ms`; when `False`, logs `WARNING` and calls `redis_ops.string_set("system:data_stale", "1")` if `redis_ops` provided.
6. `tests/unit/test_hl_clock.py` covers all five behaviours above.

## Files to modify
_(none — all new files)_

## Files to create
- `src/domain/clock.py` — `SystemClock(redis_ops: RedisOperations | None = None)` with all methods above; `α = 0.1` class constant; thread-safe via `threading.Lock`
- `tests/unit/test_hl_clock.py` — assert offset computation, skew detection, staleness flag

## New interfaces
```python
# src/domain/clock.py
class SystemClock:
    ALPHA: float = 0.1          # EMA smoothing factor

    def __init__(self, redis_ops: RedisOperations | None = None) -> None: ...

    def now_ms(self) -> int:
        """Wall-clock time in milliseconds. Read-only — no lock needed."""

    def update_from_exchange(self, exchange_ts_ms: int) -> None:
        """Update EMA offset. Thread-safe (acquires lock)."""
        # offset = α * (local_ms - exchange_ts_ms) + (1 - α) * offset

    def exchange_offset_ms(self) -> int:
        """Current EMA offset as int ms."""

    def align(self, exchange_ts_ms: int) -> int:
        """Normalise incoming exchange timestamp: exchange_ts_ms + offset."""

    def skew_ok(self, threshold_ms: int = 500) -> bool:
        """False if |offset| > threshold_ms. Logs WARNING + sets data_stale if redis_ops set."""
```

## Test plan
- **unit:** `tests/unit/test_hl_clock.py`
  - `now_ms()` returns an int in a plausible range (> 1_700_000_000_000, < now + 1000)
  - Feed `update_from_exchange(now_ms - 200)` 20 times; assert `exchange_offset_ms()` converges toward +200 (within ±50ms)
  - Set offset to +600 via repeated `update_from_exchange(now_ms - 600)`; assert `skew_ok(500) == False`
  - Same setup with offset 400ms; assert `skew_ok(500) == True`
  - With fakeredis: when `skew_ok()` returns False, assert `redis_ops.string_get("system:data_stale") == "1"`
  - With fakeredis: when `skew_ok()` returns True, assert staleness key is NOT set to "1"
  - `align(ts)` returns `ts + exchange_offset_ms()`
  - Thread safety: 10 threads each calling `update_from_exchange()` 100 times concurrently; assert no exceptions (race-free)

## Do not touch
- `src/contracts/` — Polymarket contracts
- `src/agents/`, `src/executor/`, `src/risk/` — Polymarket agents/executor/risk
- `src/config/schema.py`, `src/config/loader.py` — Polymarket GlobalConfig (no new fields)
- `src/domain/events.py`, `src/domain/types.py`, `src/domain/__init__.py` — written by HL-PR-01
- Any existing Redis key schema or Polymarket test files

## Pre-conditions / notes
- **Depends on HL-PR-01**: `src/domain/` package must exist before adding `clock.py` to it. If HL-PR-01 is not yet merged, create `src/domain/__init__.py` as a stub (or import clock standalone; do NOT re-implement events/types).
- `system:data_stale` key is shared with the Polymarket risk system — writing `"1"` halts all trading. Only write it when skew is genuinely detected; never write it at startup as a default.
- `now_ms()` must be lock-free: it is on the hot event path. The lock in `update_from_exchange()` covers only the offset mutation.
- Use `time.time_ns() // 1_000_000` (or `int(time.time() * 1000)`) for `now_ms()` — monotonic clock is used internally for precision but must be calibrated to wall-clock ms.
- `RedisOperations` import: `from redis_layer.operations import RedisOperations` (PYTHONPATH=src)
- `string_set("system:data_stale", "1")` does NOT need a TTL — the Polymarket staleness guard clears it when fresh data arrives.
- No external dependencies — stdlib only (`threading`, `time`, `logging`)
- Run tests with `make test-unit`
