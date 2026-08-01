# Brief: Executor — Trigger-Order Placement, Trade Lifecycle State Machine, Failure-Safe (Closes Snag #36)

**Spec:** SPEC-009 S1, S8, S9  **Track:** HL  **Date:** 2026-06-08  **Story:** 06  **Depends on:** Story 02 (MAE/MFE), Story 04 (stop/target levels), Story 05 (net-expectancy gate)

---

## Goal

Wire the executor and OMS to place and actively manage protective stops and take-profit triggers immediately after every entry fill. Implement the canonical SPEC-009 §1 trade lifecycle state machine inside `HLExecutorAgent`, extend `HLExchangeClient.place_order` and `PaperSim.fill` with trigger-order support (stop-market/TP), and enforce a hard failure-safe: if a valid protective stop cannot be confirmed within `stop_verify_timeout_sec` of a fill, immediately flatten the position via a market reduce-only order. Lift `PreTradeContextValidator` to `blocking=True` for HL (closes Snag #36 and addresses Snag #38).

Addresses: EXIT_ENGINE_REVIEW.md §5 (stop-failure/exchange-failure logic), §9 (trade lifecycle state machine); hl_exit_engine_feedback.md §3 (execution reality + order management), §8 (circuit breaker on anomalous stop hits); epic design tenets #3 (integrate — stop distance feeds sizing) and #4 (failure-safe — no stop, no hold).

---

## Acceptance criteria

1. **Trigger-order API**: `HLExchangeClient.place_order` accepts `trigger_px: float | None = None`, `tpsl: Literal["sl", "tp"] | None = None`, `is_market: bool = False` and includes them in the HL wire payload when provided. Existing call sites (no trigger args) continue to work unchanged.
2. **Paper trigger simulation**: `PaperSim.fill` accepts the same new params; a stop trigger fires when mark_px moves through `trigger_px`; a TP trigger fires when mark_px reaches `trigger_px`. Returns a `PaperFillResult` with `trigger_fired: bool` field.
3. **Lifecycle state machine**: `TradeLifecycle` enum with states `SIGNAL, PRE_TRADE_VALIDATION, SIZE, STOP, TARGET, ENTRY_SUBMITTED, FILLED, STOP_VERIFIED, TARGET_VERIFIED, ACTIVE, TRAILING, PARTIAL_EXIT, FULL_EXIT, POST_TRADE` (SPEC-009 §1). `ActiveTrade` dataclass tracks current state plus stop/target order IDs.
4. **Failure-safe enforcement**: if `stop_verify_timeout_sec` elapses after fill without confirmed stop ack, executor calls `_flatten_position(symbol)` via market reduce-only and logs `"stop_verify_failed"` reason; no active trade is retained. Any exception during stop placement also triggers flatten.
5. **Stop placement on fill**: immediately after `_apply_fill`, executor places a stop-market reduce-only trigger via `_place_protective_stop(symbol, pos)` using the `stop_loss_px` from `PreTradeContext.stop_loss` (populated by Story 04); falls back to `entry_px - k_atr * atr` proxy if `stop_loss == DEFAULT_STOP_LOSS`. Returns `OrderAck`.
6. **TP placement on fill**: if `PreTradeContext.exit_rules.targets` is non-empty, place the first target as a TP trigger reduce-only immediately after stop confirmation.
7. **Blocking pre-trade validation**: `HLRiskAgent._initialize` constructs `PreTradeContextValidator(blocking=True)` when `strategy_config["pre_trade_blocking"]` is `True` (default remains `False` at config level but the executor now rejects signals with `pre_trade_blocked="1"` and logs the reason). New config key `pre_trade_blocking: true` in the HL risk config section activates Phase-2 blocking mode. This closes Snag #36.
8. **Anomalous stop-hit circuit breaker**: if `stop_hit_consecutive` reaches `max_consecutive_stop_hits` (default 5) within `stop_hit_window_sec` (default 300), record a circuit-breaker event via the existing `HLCircuitBreaker.record_reject()` and activate kill switch with reason `"anomalous_stop_hits"`. Tracked in a new `HLStopHitMonitor` class.
9. **Breakeven trailing management**: executor `run_cycle` checks open active trades; when unrealized PnL >= 1R (`breakeven_at_r`, tunable, default 1.0), move stop to entry_px (minus a tick buffer). This is tunable via `breakeven_at_r` config key per epic principle #6.
10. **Trade log extension**: `hl:trade_log:{trade_id}` hash gains new fields: `stop_loss_px`, `target_px`, `stop_order_id`, `tp_order_id`, `lifecycle_state`, `stop_verified_ts`, `flatten_reason` (empty string if normal). `hl_fills_repo.initialize(db)` migration adds these columns idempotently.
11. **Warmup/None safety**: if `atr` from features is `None` or `0`, executor does not place any trade (returns early at SIZE state). If `stop_loss_px` computes to `<= 0`, treat as stop placement failure and flatten.
12. **Paper-only gate**: trigger-order paths in `HLExchangeClient` are exercised in paper mode (PaperSim); live `place_order` calls with `tpsl` set raise `NotImplementedError` if mainnet flag is not set (consistent with existing behavior).
13. **Test coverage**: all lifecycle transitions covered; failure-safe flatten path has dedicated test; blocking pre-trade validator rejects signal with empty playbook; stop-hit circuit breaker trips on N consecutive hits.

---

## Files to modify

- `src/venues/hyperliquid/exchange_client.py` — extend `place_order(...)` signature with `trigger_px: float | None = None`, `tpsl: Literal["sl", "tp"] | None = None`, `is_market: bool = False`; update `order_spec` dict to include `"t"` trigger encoding when `tpsl` is set; add `_encode_trigger_order_type(tpsl, is_market)` helper
- `src/execution/paper_sim.py` — extend `PaperFillResult` with `trigger_fired: bool = False`; extend `PaperSim.fill` signature with `trigger_px: float | None = None`, `tpsl: Literal["sl", "tp"] | None = None`, `mark_px_for_trigger: float | None = None`; add trigger evaluation logic; extend `Order` dataclass with optional `trigger_px`, `tpsl`, `is_market` fields
- `src/agents/hl_executor_agent.py` — add `TradeLifecycle` enum and `ActiveTrade` dataclass; extend `_OpenPosition` with `stop_loss_px`, `target_px`, `stop_order_id`, `tp_order_id`, `lifecycle`; add `_place_protective_stop`, `_place_tp_order`, `_flatten_position`, `_verify_stop_placed`, `_manage_active_trades` (breakeven + trailing), `_check_stop_hit_monitor` methods; wire into `_apply_fill` and `run_cycle`; add `HLStopHitMonitor` inline helper class; extend `_write_trade_log` with new fields
- `src/agents/hl_risk_agent.py` — change `PreTradeContextValidator` construction to pass `blocking=bool(self._strategy_config.get("pre_trade_blocking", False))`; add explicit log when blocking rejects; propagate `pre_trade_blocked="1"` and `pre_trade_block_reason` into the published stream entry (already in the stream payload dict, just not set to meaningful values today)
- `src/execution/oms.py` — `OrderManagementSystem.submit` passes `pre_trade_context` down; add Gate 0 (blocking pre-trade validation when `pre_trade_validator` injected and context provided); extend `_write_trade_log` with new stop/target fields
- `src/storage/hl_fills_repo.py` — add migration columns in `HL_FILLS_MIGRATIONS`: `stop_loss_px REAL`, `target_px REAL`, `stop_order_id TEXT`, `tp_order_id TEXT`, `lifecycle_state TEXT`, `stop_verified_ts REAL`, `flatten_reason TEXT`; include in `insert_hl_fill` dict
- `src/redis_layer/keys.py` — add `hl_active_trades(symbol: str) -> str` returning `"hl:active_trades:{symbol}"` (hash keyed by trade_id for active lifecycle state persistence across restarts); add to `KEY_REGISTRY`
- `config/defaults.yaml` — add under HL risk config: `pre_trade_blocking: false`, `stop_verify_timeout_sec: 5.0`, `breakeven_at_r: 1.0`, `max_consecutive_stop_hits: 5`, `stop_hit_window_sec: 300`

---

## Files to create

- `src/execution/lifecycle.py` — `TradeLifecycle` enum; `ActiveTrade` dataclass; `LifecycleManager` class with `transition(trade_id, new_state)` and `is_terminal(state)` helpers; fully importable standalone (no Redis dependency)
- `src/risk/hl_stop_hit_monitor.py` — `HLStopHitMonitor(redis_ops, config: dict)` with `record_stop_hit(symbol: str) -> bool` (returns True if circuit-breaker threshold reached); uses a sliding deque of timestamps per symbol; config keys `max_consecutive_stop_hits` and `stop_hit_window_sec`; fail-safe (never raises)
- `tests/unit/test_hl_executor_lifecycle.py` — lifecycle state machine transitions; failure-safe flatten; stop-hit circuit breaker; breakeven trail; blocking pre-trade validator path; warmup/None ATR safety; trigger placement paper simulation; trade log field completeness
- `tests/unit/test_paper_sim_triggers.py` — trigger fire on stop threshold; TP fire; no-trigger when price does not cross; existing IOC fill behavior unchanged
- `tests/unit/test_hl_stop_hit_monitor.py` — records hits; trips at threshold; window expiry; fail-safe on Redis error

---

## New interfaces

```python
# src/execution/lifecycle.py

class TradeLifecycle(Enum):
    SIGNAL = "SIGNAL"
    PRE_TRADE_VALIDATION = "PRE_TRADE_VALIDATION"
    SIZE = "SIZE"
    STOP = "STOP"
    TARGET = "TARGET"
    ENTRY_SUBMITTED = "ENTRY_SUBMITTED"
    FILLED = "FILLED"
    STOP_VERIFIED = "STOP_VERIFIED"
    TARGET_VERIFIED = "TARGET_VERIFIED"
    ACTIVE = "ACTIVE"
    TRAILING = "TRAILING"
    PARTIAL_EXIT = "PARTIAL_EXIT"
    FULL_EXIT = "FULL_EXIT"
    POST_TRADE = "POST_TRADE"

@dataclass
class ActiveTrade:
    trade_id: str
    symbol: str
    side: Side
    size: float
    entry_px: float
    stop_loss_px: float           # real price level (from PreTradeContext or ATR proxy)
    target_px: float              # 0.0 if no target placed
    stop_order_id: str | None     # ack from exchange/paper
    tp_order_id: str | None
    filled_ts: float              # epoch seconds
    stop_verified_ts: float | None
    lifecycle: TradeLifecycle
    atr_at_entry: float           # snapshot for R-multiple calcs
    r_distance: float             # = |entry_px - stop_loss_px|

class LifecycleManager:
    def transition(self, trade: ActiveTrade, new_state: TradeLifecycle) -> ActiveTrade: ...
    def is_terminal(self, state: TradeLifecycle) -> bool: ...

# src/venues/hyperliquid/exchange_client.py  (extended signature)
def place_order(
    self,
    symbol: str,
    side: Side,
    size: float,
    price: float,
    order_type: str = "Limit",
    reduce_only: bool = False,
    cloid: str | None = None,
    trigger_px: float | None = None,
    tpsl: Literal["sl", "tp"] | None = None,
    is_market: bool = False,
) -> OrderAck: ...

# Wire payload addition (when tpsl is set):
# "t": {"trigger": {"tpsl": tpsl, "triggerPx": str(trigger_px), "isMarket": is_market}}

# src/execution/paper_sim.py  (extended)
@dataclass
class PaperFillResult:
    filled: bool
    filled_size: float
    avg_px: float | None
    slippage_bps: float | None
    reject_reason: str | None
    trigger_fired: bool = False   # NEW

@dataclass
class Order:
    market: str
    side: Side
    size: float
    trigger_px: float | None = None   # NEW
    tpsl: str | None = None           # NEW  "sl" | "tp"
    is_market: bool = False           # NEW

# PaperSim.fill extended signature:
def fill(
    self,
    order: Order,
    l2_snapshot: dict,
    oracle_px: float,
    mid_px: float,
    mark_px_for_trigger: float | None = None,  # NEW: current mark used for trigger eval
) -> PaperFillResult: ...

# src/risk/hl_stop_hit_monitor.py
class HLStopHitMonitor:
    def __init__(self, redis_ops: RedisOperations, config: dict) -> None: ...
    def record_stop_hit(self, symbol: str) -> bool: ...  # True = threshold reached

# New Redis key helper (src/redis_layer/keys.py):
def hl_active_trades(symbol: str) -> str:
    return f"hl:active_trades:{symbol}"
# Type: hash  key=trade_id  value=JSON-serialized ActiveTrade state

# Extended hl:trade_log:{trade_id} fields:
# stop_loss_px: str(float)
# target_px: str(float)
# stop_order_id: str          (empty if unverified)
# tp_order_id: str            (empty if no TP)
# lifecycle_state: str        (TradeLifecycle value at close)
# stop_verified_ts: str(float)  (epoch seconds; "0" if flatten path)
# flatten_reason: str         (empty if normal exit; "stop_verify_failed" | "stop_place_error" | ...)
```

---

## Design notes (rule-based + cited)

### Lifecycle state machine (SPEC-009 §1, EXIT_ENGINE_REVIEW.md §9)

Every signal entering the executor travels the following canonical path. Transitions are synchronous within a single `_consume_and_execute` cycle; ACTIVE→POST_TRADE transitions happen in `_manage_active_trades` on subsequent cycles.

```
SIGNAL
  → PRE_TRADE_VALIDATION  (blocking validator check; reject = no trade)
  → SIZE                  (ATR warmup check; atr=None or 0 = no trade)
  → STOP                  (compute stop_loss_px; <= 0 = no trade)
  → TARGET                (compute target_px from exit_rules or default to 0.0)
  → ENTRY_SUBMITTED       (PaperSim.fill / exchange_client.place_order)
  → FILLED                (paper_result.filled_size > 0)
  → STOP_VERIFIED         (place_protective_stop returns non-rejected OrderAck
                           within stop_verify_timeout_sec; timeout = FLATTEN)
  → TARGET_VERIFIED       (place_tp_order if targets exist; non-blocking)
  → ACTIVE
  → TRAILING              (when mark_px >= entry_px + breakeven_at_r * r_distance)
  → PARTIAL_EXIT          (on partial TP fill — deferred to v2, state reserved)
  → FULL_EXIT             (on full stop or TP trigger fire, or signal-driven close)
  → POST_TRADE            (write final trade log fields, emit MAE/MFE, clear ActiveTrade)
```

Terminal states: `FULL_EXIT`, `POST_TRADE`. Any exception in STOP_VERIFIED or earlier → flatten.

### Trigger-order wire encoding (SPEC-009 §8, hl_exit_engine_feedback.md §3)

HL API `normalTpsl` / `positionTpsl` encodes a stop-limit/stop-market as:
```json
"t": {"trigger": {"tpsl": "sl", "triggerPx": "97500.0", "isMarket": true}}
```
`isMarket: true` = stop-MARKET (get OUT, not a better price — epic Perps Specifics P3). `tpsl="sl"` for stop, `"tp"` for take-profit. `reduce_only=true` always for protective exits.

`_encode_trigger_order_type(tpsl, is_market)` replaces the `{"limit": ...}` branch in `_encode_order_type` when `tpsl` is non-None.

[VERIFY] Confirm HL testnet accepts `trigger` encoding in the `t` field vs a top-level `tpsl` field. The SDK docs show `normalTpsl` as a separate action type vs inline trigger — validate with a live testnet call before hardcoding the format.

### Stop-level computation (SPEC-009 §3, §3.1)

> **Reconcile (2026-06-08, Story 02 landed):** `compute_stop_plan` (regime-adaptive k from `hl:regime:current`) is now the canonical stop calculator and already populates `PreTradeContext.stop_loss` via `build_context_from_signal(stop_plan=)`. Prefer reading that real stop over the fixed-k `k_atr * atr` proxy below. If you do call `compute_stop_plan` directly, see the **config-sourcing gap** in Verified current-state assumptions — its `config` dict is not loader-reachable yet.

If `PreTradeContext.stop_loss > DEFAULT_STOP_LOSS (0.0)` (set by Story 04): use it directly as `stop_loss_px`.

Fallback when stop_loss is placeholder (Phase-1 path, until Story 04 is integrated):
```
stop_distance = k_atr * atr    # k_atr from risk_config, default 2.0 (Turtle 2N, SPEC-009 §3)
stop_loss_px = entry_px - stop_distance   # LONG
stop_loss_px = entry_px + stop_distance   # SHORT
```
Turtle N = 20-period EMA of True Range (Wilder). k=2 is the empirical Turtle 2N stop. [VERIFY] HL features snapshot carries `atr_1m` (14-period Wilder) not 20-period — confirm which period is appropriate for the 1m timeframe or read `atr_14` from the snapshot. Do NOT recompute ATR; read from `hl:features:{symbol}:latest`.

`r_distance = abs(entry_px - stop_loss_px)`. Stored on `ActiveTrade` for breakeven calc.

If `stop_loss_px <= 0` after computation → treat as stop placement failure → no trade (return at STOP state).

### Liquidation guard (SPEC-009 §6, epic Perps Specifics P1)

[VERIFY] HL maintenance margin formula: `liq_price ≈ entry_px * (1 - 1/leverage + maintenance_margin_rate)` for LONG. Exact formula from HL docs. After computing stop_loss_px, verify:
```
liq_distance = abs(entry_px - estimated_liq_px)
stop_distance = abs(entry_px - stop_loss_px)
assert liq_distance >= 2.0 * stop_distance  # "well inside liquidation" (SPEC-009 §6)
```
If liq guard fails → reject trade (log `"liq_guard_failed"`). The liq price estimation requires the leverage from the position, which in paper mode can be derived from `size * entry_px / capital_usd`. For paper mode with low leverage this guard will rarely fire but must be present.

### Failure-safe flatten (SPEC-009 §9, EXIT_ENGINE_REVIEW.md §5, tenet #4)

```python
def _place_protective_stop(self, symbol: str, pos: _OpenPosition, atr: float) -> OrderAck | None:
    """Place stop-market reduce_only. Returns OrderAck or None on failure."""
    try:
        stop_px = pos.stop_loss_px
        if stop_px <= 0:
            return None
        # Opposite side, reduce_only=True, is_market=True
        stop_side = Side.SHORT if pos.side == Side.LONG else Side.LONG
        ack = self._exchange_client.place_order(
            symbol=symbol, side=stop_side, size=pos.size,
            price=stop_px, order_type="Market",
            reduce_only=True, trigger_px=stop_px, tpsl="sl", is_market=True
        )
        return ack if ack.status != "rejected" else None
    except Exception:
        logger.error("[hl_executor] Stop placement error for %s", symbol, exc_info=True)
        return None

def _flatten_position(self, symbol: str, reason: str) -> None:
    """Market reduce-only flatten. Fail-safe — never raises."""
    ...
```

Timeout enforcement: after `_apply_fill`, record `filled_ts`. In the same cycle (synchronous paper mode) `_verify_stop_placed` is called immediately. In live mode it would poll with a short sleep but in paper mode the placement is synchronous, so the timeout guard is a belt-and-suspenders check against `time.time() - filled_ts > stop_verify_timeout_sec`. If exceeded, call `_flatten_position(symbol, "stop_verify_timeout")`.

### Blocking pre-trade validation (SPEC-009 §9, Snag #36)

Current: `HLRiskAgent` constructs `PreTradeContextValidator(blocking=False)`. Change:
```python
self._pre_trade_validator = PreTradeContextValidator(
    min_completeness_fields=int(self._strategy_config.get("pre_trade_min_fields", 5)),
    blocking=bool(self._strategy_config.get("pre_trade_blocking", False)),
)
```
When `pre_trade_blocking=True` (the Phase-2 gate), a signal with `stop_loss=0.0` and empty exit_rules will score `< 5/9` and be rejected before reaching the executor. The signal payload's `pre_trade_blocked` field is set to `"1"` and `pre_trade_block_reason` carries the reason string. Executor still receives these fields in the stream entry and logs them — providing the Snag #38 attribution trace.

The config default `pre_trade_blocking: false` means no behavior change until Story 04 is merged and `build_context_from_signal` emits real stop levels. At that point an operator sets `pre_trade_blocking: true` to enforce it. This is the documented Phase-2 acceptance gate (DOC-010 Snag #36).

### Breakeven trailing (SPEC-009 §5.2, epic principle #6)

In `_manage_active_trades` per cycle:
```
for each ACTIVE/TRAILING trade:
    mark = current mark_px from hl:features:{symbol}:latest
    unrealized_r = (mark - entry_px) / r_distance   for LONG
    if unrealized_r >= breakeven_at_r and state == ACTIVE:
        new_stop = entry_px  # move stop to entry (breakeven)
        cancel old stop_order_id; place new stop at new_stop
        transition to TRAILING
```
`breakeven_at_r` is tunable (config, default 1.0). Per epic principle #6: "Breakeven-at-1R is CONTESTED (can cut winners)" — this is deliberately tunable, not gospel.

### Stop-hit circuit breaker (hl_exit_engine_feedback.md §8, SPEC-009 §9)

`HLStopHitMonitor` maintains per-symbol deque of stop-hit timestamps. On each `FULL_EXIT` where `exit_reason="stop_hit"`, calls `record_stop_hit(symbol)`. If threshold reached (`max_consecutive_stop_hits=5` within `stop_hit_window_sec=300`), calls `circuit_breaker.record_reject()` x N which trips the existing `HLCircuitBreaker`, then activates kill switch with `"anomalous_stop_hits"`. Fails-safe (never raises; logged only).

### Paper-mode trigger simulation (SPEC-009 §8)

`PaperSim.fill` extended: when `order.tpsl` is set, evaluate trigger condition against `mark_px_for_trigger`:
- `"sl"` LONG: fire when `mark_px_for_trigger <= order.trigger_px`
- `"sl"` SHORT: fire when `mark_px_for_trigger >= order.trigger_px`
- `"tp"` LONG: fire when `mark_px_for_trigger >= order.trigger_px`
- `"tp"` SHORT: fire when `mark_px_for_trigger <= order.trigger_px`

If condition met → `PaperFillResult(filled=True, trigger_fired=True, avg_px=trigger_px, ...)`. If not met → `PaperFillResult(filled=False, trigger_fired=False, ...)`. Executor polls active trades each cycle using the latest mark_px as `mark_px_for_trigger`.

---

## Test plan

### unit: `tests/unit/test_hl_executor_lifecycle.py`

- `test_lifecycle_transitions_happy_path`: signal → fill → stop placed → STOP_VERIFIED → ACTIVE; assert `ActiveTrade.lifecycle == ACTIVE`
- `test_stop_verify_timeout_flattens_position`: stop placement returns None (mock); after timeout, `_flatten_position` called; no `ActiveTrade` retained; trade log has `flatten_reason="stop_verify_timeout"`
- `test_stop_placement_exception_flattens`: `place_order` raises; executor flattens; kill switch NOT activated (flatten is normal protective exit, not a CB event)
- `test_blocking_pretrade_rejects_empty_context`: `pre_trade_blocking=True` + context with `stop_loss=0`; `run_cycle` does not fill; `pre_trade_blocked="1"` in stream payload
- `test_blocking_pretrade_passes_complete_context`: context with real stop_loss + targets; `blocking=True`; fills normally
- `test_breakeven_trail_moves_stop`: ACTIVE trade with `unrealized_r >= 1.0`; `_manage_active_trades` transitions to TRAILING; new stop at entry_px
- `test_stop_hit_monitor_trips_at_threshold`: 5 consecutive stop hits for same symbol within window; `record_stop_hit` returns True on 5th; kill switch active
- `test_stop_hit_monitor_window_expiry`: hits outside window do not count toward threshold
- `test_warmup_atr_none_no_trade`: `atr_1m=None` in features; executor returns at SIZE state; no fill, no trade log
- `test_stop_loss_px_zero_no_trade`: stop computation yields 0.0; executor returns at STOP state; no trade
- `test_liq_guard_rejects_overleveraged`: mock liq_px < 2x stop_distance from entry; trade rejected at STOP state
- `test_trade_log_new_fields_present`: normal fill; `hl:trade_log:{id}` hash contains `stop_loss_px`, `target_px`, `stop_order_id`, `lifecycle_state`, `stop_verified_ts`
- `test_flatten_on_stop_verify_writes_flatten_reason`: flatten path; `flatten_reason="stop_verify_timeout"` in trade log
- `test_track_boundary_no_contracts_in_lifecycle`: AST check on `lifecycle.py` and `hl_stop_hit_monitor.py`

### unit: `tests/unit/test_paper_sim_triggers.py`

- `test_sl_long_fires_when_mark_below_trigger`: LONG stop at 97500; mark=97400; `trigger_fired=True`
- `test_sl_long_no_fire_when_mark_above_trigger`: mark=97600; `trigger_fired=False`
- `test_tp_long_fires_when_mark_above_trigger`: TP at 98000; mark=98100; `trigger_fired=True`
- `test_sl_short_fires_when_mark_above_trigger`: SHORT stop at 98500; mark=98600; `trigger_fired=True`
- `test_ioc_fill_unchanged`: regular IOC order (no trigger params); `trigger_fired=False`; existing fill logic untouched

### unit: `tests/unit/test_hl_stop_hit_monitor.py`

- `test_records_hit_and_returns_false_below_threshold`: 4 hits; returns False
- `test_returns_true_at_threshold`: 5th hit; returns True
- `test_hits_outside_window_ignored`: 4 hits at t=0; 1 hit at t=window+1; only 1 in window; returns False
- `test_fail_safe_on_redis_error`: Redis raises; `record_stop_hit` returns False (never raises)

---

## Do not touch

- `contracts/` (HL track boundary — absolutely no imports from here)
- Polymarket agents, executor, risk agent
- `src/agents/hl_ta_agent.py`, `src/agents/hl_data_pipeline_agent.py` (out of scope)
- Existing `HLCircuitBreaker` logic (only `record_reject()` called as already specified)
- `config/defaults.yaml` SPEC-000 parameters (`max_position_pct`, `daily_loss_cap_pct` — these are notional caps, orthogonal to new `risk_per_trade_pct`; do not change existing defaults)
- `src/pre_trade/framework_gate.py` — `PreTradeContextValidator` already supports `blocking=True`; no changes needed here

---

## Pre-conditions / notes

### Depends-on outputs consumed

- **Story 02** (MAE/MFE): `ActiveTrade.r_distance` feeds post-trade MAE/MFE attribution; Story 02 provides the `PostTradeRecord` dataclass where MAE/MFE are written. This story creates `ActiveTrade`; Story 02 reads it at POST_TRADE transition.
- **Story 04** (stop/target levels): provides `PreTradeContext.stop_loss` with a real price level and `exit_rules.targets[0]` with a real TP level. Until Story 04 merges, the ATR proxy fallback is active. `pre_trade_blocking=False` default ensures no regressions.
- **Story 05** (net-expectancy gate): provides the `ExpectancyGate` that checks gross target > entry slippage + estimated funding + stop slippage. The STOP and TARGET lifecycle states incorporate this gate's result. If Story 05 is not yet merged, the gate is a no-op (pass-through) at those states.

### Verified current-state assumptions

- `HLExchangeClient.place_order` has no trigger params today (confirmed from source); `_encode_order_type` only handles `"Market"` (IOC) and `"Limit"` (GTC) — trigger encoding is a new branch.
- `PaperSim.fill` has no trigger simulation today; `Order` has no trigger fields.
- `PreTradeContext.stop_loss` is `DEFAULT_STOP_LOSS = 0.0` for every signal from `build_context_from_signal` (confirmed). Story 02 added a `stop_plan` kwarg that populates the real `stop_loss` + `exit_rules.invalidation_price`, but **no caller passes it yet** — so until wired, `stop_loss` is still `0.0` at runtime and Snag #36 stays open.
- **Stop-engine config is not loader-reachable (verified 2026-06-08, Story 02 landed).** `compute_stop_plan` reads its multipliers from a `config` dict that must be the `hyperliquid.exits.stop_engine` sub-dict in `config/defaults.yaml`. `load_config()` drops the whole `hyperliquid:` block (`_SECTION_CLASSES` has no `hyperliquid` entry) and `load_hl_config()` parses only connection fields. Before this story calls `compute_stop_plan` (or replaces the fixed-k proxy in "Stop-level computation" above), add a config accessor for `hyperliquid.exits.stop_engine` and pass the sub-dict in. The engine falls back to documented defaults on a missing/partial dict, so this is a wiring gap, not a crash.
- `HLRiskAgent` constructs `PreTradeContextValidator(blocking=False)` (confirmed line 119 of `hl_risk_agent.py`). The `pre_trade_blocking` config key does not exist today — adding it is non-breaking (defaults to False).
- `_OpenPosition` (in `hl_executor_agent.py`) has only `symbol, side, size, entry_px` today — must be extended.
- Existing test `test_track_boundary_no_contracts_in_hl_executor_agent` must continue to pass; all new files in HL namespace must not import `contracts/`.

### [VERIFY] items to resolve before hardcoding

1. **HL trigger wire format**: confirm whether the HL testnet API accepts the inline `"t": {"trigger": {"tpsl": ..., "triggerPx": ..., "isMarket": ...}}` encoding within a standard `order` action, versus requiring a separate `"type": "order"` with `"tpsl"` as a top-level field. Test against testnet before finalising `_encode_trigger_order_type`.
2. **HL liquidation formula**: confirm exact `liq_price` formula for cross-margin vs isolated-margin. Paper mode uses cross by default. The guard must use the correct formula for the configured margin mode. [Ref: hl_exit_engine_feedback.md "Liquidation uses mark price + maintenance margin formula"]
3. **HL funding interval**: confirmed hourly (8h rate / 8 = 1h accrual per interval). Story 05 net-expectancy gate uses this. This story only needs to know it is hourly for the liq guard time horizon.
4. **ATR period**: `hl:features:{symbol}:latest` carries `atr_1m` (14-period Wilder via `StreamingATR(period=14)`). Turtle N is defined as 20-period EMA of True Range. For the fallback proxy path, 14-period Wilder ATR is a reasonable approximation; document explicitly that `atr_1m` is Wilder 14, not Turtle N, and that Story 03 (sizing) should align `k_atr` accordingly.
5. **`HLExchangeClient` in executor**: the current `HLExecutorAgent` does not instantiate `HLExchangeClient` — it uses `PaperSim` directly. To place trigger orders the executor needs a reference to the exchange client (paper wrapper or live). Add `exchange_client: HLExchangeClient | None = None` to `HLExecutorAgent.__init__`; default `None` triggers pure PaperSim path; non-None triggers real API path (raises NotImplementedError for mainnet until live gate is opened).
