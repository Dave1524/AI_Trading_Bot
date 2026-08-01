# PR Title
HL-PR-11: Timestamps + Clock Module (Exchange Time Alignment)

## Description
Implement `src/domain/clock.py` — a monotonic clock with exchange time alignment. The module tracks the local-to-exchange time offset by comparing local `time.time()` against `exchange_ts` values from `activeAssetCtx` events using a rolling EMA (α=0.1). Detects clock skew > 500ms and sets `system:data_stale = "1"`. All pipeline components that stamp events use `SystemClock.now_ms()` for local timestamps and `SystemClock.align(exchange_ts)` to normalise incoming exchange timestamps. This is a standalone PR with no dependencies on other Hyperliquid PRs.

## Acceptance Criteria
1. `SystemClock.now_ms() → int` returns current wall-clock time in milliseconds (not monotonic offset; monotonic_ns is used internally for precision but calibrated to wall-clock).
2. `SystemClock.update_from_exchange(exchange_ts_ms: int)` updates the rolling EMA offset: `offset = α * (local_ms - exchange_ts_ms) + (1 - α) * offset`.
3. `SystemClock.exchange_offset_ms() → int` returns the current EMA offset.
4. `SystemClock.align(exchange_ts_ms: int) → int` returns `exchange_ts_ms + offset`.
5. `SystemClock.skew_ok(threshold_ms: int = 500) → bool` returns `False` if `|offset| > threshold_ms`; when `False`, logs `WARNING` and calls `redis_ops.string_set("system:data_stale", "1")` if `redis_ops` provided.
6. `tests/unit/test_hl_clock.py` covers all five behaviours above.

## Files to Change / Create
**Create:**
- `src/domain/clock.py` — `SystemClock(redis_ops: RedisOperations | None = None)`: all methods above; `α = 0.1` class constant; thread-safe (uses `threading.Lock`)
- `tests/unit/test_hl_clock.py` — assert offset computation, skew detection, staleness flag set

## Test Plan
- **Unit:** `tests/unit/test_hl_clock.py`
  - Feed `update_from_exchange()` with `exchange_ts = now_ms - 200`; assert `offset` converges toward +200 over 20 updates
  - Set offset to 600ms; assert `skew_ok(500) == False`
  - With fakeredis: assert `"system:data_stale"` key set to `"1"` when skew detected
  - Assert `skew_ok(500) == True` when offset = 400ms
  - Assert `align(ts)` returns `ts + offset`
  - Assert thread safety: 10 threads calling `update_from_exchange()` concurrently; no race condition

## Risk Notes (§6)
- `system:data_stale` is a shared safety key used by the existing Polymarket risk system. Writing `"1"` halts all trading. Only set it if skew is genuinely detected; do not set it as a no-op default on startup.
- Must not add measurable overhead to the hot event path; use `threading.Lock` only in `update_from_exchange()`, not in `now_ms()` (read-only, atomic).

## Links to Relevant PLAN Sections
- §2 Repo structure: `src/domain/clock.py` — "monotonic + exchange time alignment"
- §4 Week 1 Day 1: "time semantics" (immediate next step: timestamps)
- §1.2 "time alignment" implicit in all WS event processing
