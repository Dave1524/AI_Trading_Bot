# Brief: HL-PR-09 Risk Engine Hard Gates + Kill Switch + Circuit Breakers
**Spec:** N/A (HL Sprint PR-09)  **Date:** 2026-03-09

## Acceptance Criteria
1. Daily loss limit: if `realized_pnl_usd <= -(daily_loss_cap_pct * capital_usd)`, `RiskDecision(approved=False, reason="daily_loss_cap")`.
2. Kill switch persists to Redis key `hl:kill_switch` (value `"1"` = active, `"0"` = inactive); returns `approved=False` until explicitly deactivated.
3. Circuit breaker trips on any of: ≥5 consecutive order rejects, OR ≥3 slippage breaches in last 10 trades, OR ≥3 WS disconnects in last 60s; auto-resets after `cooldown_sec` (default 300s).
4. All gates return `RiskDecision` — no exceptions permitted in gate logic.
5. `compute_size(signal, capital, atr, config) → float` uses stop-distance sizing: `size = (risk_pct * capital) / (k_atr * atr * price)`.
6. 100% test coverage on each trigger condition in `tests/unit/test_hl_risk.py`.

## Files to modify
- `src/redis_layer/keys.py` — add `hl_kill_switch() → str` (`"hl:kill_switch"`), `hl_kill_switch_reason() → str` (`"hl:kill_switch:reason"`), `hl_circuit_breaker_state() → str` (`"hl:circuit_breaker:state"`)

## Files to create
- `src/risk/hl_limits.py` — `RiskDecision` dataclass + `HLRiskLimits(config: dict)` class
- `src/risk/hl_circuit_breakers.py` — `HLCircuitBreaker(redis_ops, config: dict)` class
- `src/risk/hl_kill_switch.py` — `HLKillSwitch(redis_ops)` class
- `src/risk/hl_sizing.py` — `Signal` protocol + `compute_size(signal, capital_usd, atr, config) → float`
- `tests/unit/test_hl_risk.py` — full gate coverage with fakeredis

## New interfaces

```python
# src/risk/hl_limits.py
@dataclass
RiskDecision(approved: bool, reason: str)

class HLRiskLimits(config: dict):
    # config keys: daily_loss_cap_pct (default 0.03), max_position_pct (default 0.05),
    #              max_total_exposure_pct (default 0.20)
    .check_daily_loss(realized_pnl_usd: float, capital_usd: float) → RiskDecision
    .check_position_size(size_usd: float, capital_usd: float) → RiskDecision
    .check_exposure(open_positions: list[float], new_size_usd: float, capital_usd: float) → RiskDecision
    # open_positions is list of open position sizes in USD

# src/risk/hl_kill_switch.py
class HLKillSwitch(redis_ops: RedisOperations):
    .activate(reason: str) → None
        # sets hl:kill_switch="1", hl:kill_switch:reason=reason
    .is_active() → bool
        # reads hl:kill_switch; if key absent, returns False
    .deactivate() → None
        # sets hl:kill_switch="0", deletes hl:kill_switch:reason
    .get_reason() → str | None
        # reads hl:kill_switch:reason; None if absent or not active

# src/risk/hl_circuit_breakers.py
class HLCircuitBreaker(redis_ops: RedisOperations, config: dict):
    # config keys: cooldown_sec (default 300), max_consecutive_rejects (default 5),
    #              max_slippage_breaches_in_window (default 3), slippage_window (default 10),
    #              max_ws_disconnects_in_window (default 3), ws_disconnect_window_sec (default 60)
    # State stored in Redis hash hl:circuit_breaker:state fields:
    #   consecutive_rejects (int), slippage_history (JSON list[int] of 0/1 per trade),
    #   ws_disconnect_times (JSON list[float] of epoch_sec), tripped_at (float|""), reason (str|"")
    .record_reject() → None
        # increment consecutive_rejects; check trip conditions → if tripped, set tripped_at=now, reason="consecutive_rejects"
    .record_successful_order() → None
        # reset consecutive_rejects=0 in Redis
    .record_slippage_breach(breached: bool) → None
        # append breached(0/1) to slippage_history list; keep last slippage_window entries
        # if sum(last N) >= max_slippage_breaches → trip
    .record_ws_disconnect() → None
        # append now() to ws_disconnect_times; filter >60s old; if len >= max_ws_disconnects → trip
    .is_tripped() → bool
        # if tripped_at set AND now - tripped_at < cooldown_sec → True
        # if tripped_at set AND cooldown passed → auto-reset (clear state) → False
        # always False if tripped_at absent
    .reset() → None
        # clear all state in hl:circuit_breaker:state; force-reset regardless of cooldown

# src/risk/hl_sizing.py
@runtime_checkable
class Signal(Protocol):
    price: float   # current market price for the asset

compute_size(signal: Signal, capital_usd: float, atr: float | None, config: dict) → float
    # config keys: risk_pct (default 0.01), k_atr (default 2.0), max_position_pct (default 0.05)
    # Returns 0.0 if atr is None or atr <= 0 or signal.price <= 0
    # Formula: raw_size = (risk_pct * capital_usd) / (k_atr * atr * signal.price)
    # Returns min(raw_size, capital_usd * max_position_pct)
```

## Redis keys added
```python
# redis_layer/keys.py additions
hl_kill_switch() → "hl:kill_switch"              # string: "1"=active, "0"=inactive
hl_kill_switch_reason() → "hl:kill_switch:reason" # string: human-readable reason
hl_circuit_breaker_state() → "hl:circuit_breaker:state"  # hash: see HLCircuitBreaker
```

## Implementation notes

### `src/risk/hl_limits.py`
- `RiskDecision` is a simple frozen dataclass with two fields: `approved: bool`, `reason: str`
- `HLRiskLimits.__init__` stores config dict; use `.get(key, default)` for all params
- `check_daily_loss`: guard `capital_usd <= 0 → RiskDecision(True, "no_capital")` to avoid div/zero; `if realized_pnl_usd <= -(daily_loss_cap_pct * capital_usd): return RiskDecision(False, "daily_loss_cap")`
- `check_position_size`: `if size_usd > max_position_pct * capital_usd: return RiskDecision(False, "position_too_large")`
- `check_exposure`: `total = sum(open_positions) + new_size_usd; if total > max_total_exposure_pct * capital_usd: return RiskDecision(False, "exposure_exceeded")`
- All methods wrap logic in try/except Exception → return `RiskDecision(True, "gate_error")` to never raise

### `src/risk/hl_kill_switch.py`
- Imports: `from redis_layer.keys import hl_kill_switch, hl_kill_switch_reason`
- `activate`: `redis_ops.string_set(hl_kill_switch(), "1"); redis_ops.string_set(hl_kill_switch_reason(), reason)`
- `is_active`: `val = redis_ops.string_get(hl_kill_switch()); return val == "1"`
- `deactivate`: `redis_ops.string_set(hl_kill_switch(), "0"); redis_ops.delete(hl_kill_switch_reason())`
- `get_reason`: returns `redis_ops.string_get(hl_kill_switch_reason())` if `is_active()` else `None`
- Wrap all Redis calls in try/except; log errors; return safe defaults on exception

### `src/risk/hl_circuit_breakers.py`
- Imports: `import json, time, logging; from redis_layer.keys import hl_circuit_breaker_state`
- Redis hash fields: `consecutive_rejects`, `slippage_history` (JSON str), `ws_disconnect_times` (JSON str), `tripped_at` (float as str, or ""), `trip_reason` (str)
- `_get_state() → dict`: `redis_ops.hash_get(hl_circuit_breaker_state())`; returns `{}` if not found
- `_set_field(field, value: str)`: `redis_ops.hash_set(hl_circuit_breaker_state(), {field: value})`
- `record_reject()`:
  1. Read `consecutive_rejects` from hash (default 0), increment
  2. Write back
  3. If new count >= `max_consecutive_rejects`: `_trip("consecutive_rejects")`
- `record_successful_order()`: set `consecutive_rejects="0"` in hash
- `record_slippage_breach(breached: bool)`:
  1. Read `slippage_history` JSON list (default `[]`)
  2. Append `1 if breached else 0`; keep last `slippage_window` entries
  3. Write back; if `sum(history) >= max_slippage_breaches_in_window`: `_trip("slippage_breaches")`
- `record_ws_disconnect()`:
  1. Read `ws_disconnect_times` JSON list (default `[]`)
  2. Append `time.time()`; filter to last `ws_disconnect_window_sec` seconds
  3. Write back; if `len >= max_ws_disconnects_in_window`: `_trip("ws_disconnects")`
- `_trip(reason: str)`: set `tripped_at=str(time.time())`, `trip_reason=reason` in hash
- `is_tripped() → bool`:
  1. Read `tripped_at` from hash; if `""` or absent → return False
  2. If `time.time() - float(tripped_at) >= cooldown_sec`: call `reset()`; return False
  3. Return True
- `reset()`: `hash_set({consecutive_rejects:"0", slippage_history:"[]", ws_disconnect_times:"[]", tripped_at:"", trip_reason:""})`
- All methods wrapped in try/except; log errors at WARNING level; fail-safe (do not re-raise)

### `src/risk/hl_sizing.py`
- No Redis dependency
- `Signal` as `Protocol` with `price: float`
- Guard: `if atr is None or atr <= 0 or signal.price <= 0: return 0.0`
- `raw = (risk_pct * capital_usd) / (k_atr * atr * signal.price)`
- `cap = capital_usd * max_position_pct`
- Return `min(raw, cap)`
- Wrap in try/except → return 0.0 on any error

### `src/redis_layer/keys.py`
Add at the end of the HL key section (after existing `hl_latency`):
```python
def hl_kill_switch() -> str:
    return "hl:kill_switch"

def hl_kill_switch_reason() -> str:
    return "hl:kill_switch:reason"

def hl_circuit_breaker_state() -> str:
    return "hl:circuit_breaker:state"
```

## Test plan

### `tests/unit/test_hl_risk.py`
Uses `fakeredis.FakeRedis` for all Redis-dependent tests.

**`HLRiskLimits` tests:**
- `test_daily_loss_below_cap` — pnl=-(cap-0.01) → approved=True
- `test_daily_loss_at_cap` — pnl=-(cap*capital) exactly → approved=False, reason="daily_loss_cap"
- `test_daily_loss_above_cap` — pnl=-(cap*capital + 1) → approved=False
- `test_daily_loss_zero_capital` — capital=0 → approved=True (guard)
- `test_position_size_within_cap` → approved=True
- `test_position_size_exceeds_cap` → approved=False, reason="position_too_large"
- `test_exposure_within_cap` → approved=True
- `test_exposure_exceeds_cap` — open_positions sum + new > limit → approved=False, reason="exposure_exceeded"
- `test_gate_never_raises` — all methods return RiskDecision even on bad input

**`HLKillSwitch` tests (fakeredis):**
- `test_kill_switch_inactive_by_default` — new instance, is_active()=False
- `test_kill_switch_activate` — activate("test"), is_active()=True, get_reason()="test"
- `test_kill_switch_persists_across_instances` — activate with one object, new object same redis → is_active()=True
- `test_kill_switch_deactivate` — activate then deactivate → is_active()=False, get_reason()=None
- `test_get_reason_when_inactive` — is_active()=False → get_reason()=None

**`HLCircuitBreaker` tests (fakeredis):**
- `test_cb_not_tripped_initially` → is_tripped()=False
- `test_cb_trips_on_5_consecutive_rejects` — 4 rejects → False; 5th → True
- `test_cb_reset_on_successful_order` — 3 rejects, record_successful_order(), 4 more rejects → still needs 5 fresh → trips at 5th
- `test_cb_trips_on_3_slippage_in_10` — 2 breaches → False; 3rd → True
- `test_cb_slippage_window_rolls` — 10 trades: [T,T,F,F,F,F,F,F,F,F] (2 breaches in last 10) → False; add another T → 3 → True
- `test_cb_trips_on_3_ws_disconnects_in_60s` — 2 disconnects → False; 3rd → True
- `test_cb_ws_disconnect_expires` — 3 disconnects with 2 > 60s old → only 1 fresh → False
- `test_cb_auto_reset_after_cooldown` — trip, advance time by cooldown_sec+1, is_tripped()=False
- `test_cb_still_tripped_before_cooldown` — trip, advance time by cooldown_sec-1 → True
- `test_cb_force_reset` — trip, reset() → is_tripped()=False immediately
- `test_cb_never_raises` — all methods return safely on Redis error

**`compute_size` tests:**
- `test_compute_size_none_atr` → 0.0
- `test_compute_size_zero_atr` → 0.0
- `test_compute_size_zero_price` → 0.0
- `test_compute_size_normal` — verify formula: `(0.01 * 10000) / (2.0 * 0.02 * 50000)` = expected float
- `test_compute_size_capped` — large ATR=small → raw > cap → returns cap value
- `test_compute_size_default_config` — empty config → uses defaults → returns float > 0

**`hl_keys` tests:**
- `test_hl_risk_keys` — assert hl_kill_switch() == "hl:kill_switch", hl_circuit_breaker_state() == "hl:circuit_breaker:state"

## Do not touch
- `src/risk/__init__.py` — Polymarket package; do NOT modify; HL files are colocated but not exported from `__init__.py`
- `src/risk/evaluator.py`, `loss_limits.py`, `position_sizing.py`, `exposure.py`, `trade_log_reader.py` — Polymarket risk; do not modify
- `src/contracts/` — Polymarket contracts; HL code must not import from here
- `src/agents/risk_agent.py` — Polymarket risk agent; untouched
- Any existing tests under `tests/unit/` other than the new file

## Pre-conditions / notes
- `src/risk/` already exists with `__init__.py` — do NOT replace or modify it; new `hl_*.py` files simply coexist in the same directory
- `RedisOperations` is imported from `redis_layer.operations` with `PYTHONPATH=src`
- `fakeredis` is already used in existing tests (`tests/conftest.py`) — confirm fixture pattern before writing tests
- For `HLCircuitBreaker` time advancement in tests: use `unittest.mock.patch("time.time", return_value=...)` to simulate cooldown elapsed
- The `Signal` Protocol in `hl_sizing.py` is a minimal duck-type (only `price: float` needed); the real TA signal type will be defined when the HL TA agent PR is implemented
- All HL files import domain types via `from domain import ...` but these files only need `from redis_layer.operations import RedisOperations` and `from redis_layer.keys import hl_*`
- Run `make test-hl` after implementation to verify (only HL tests)
