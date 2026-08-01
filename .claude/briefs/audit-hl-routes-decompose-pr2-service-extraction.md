# Brief: HL routes decompose — PR2 of 2 — Service extraction + DI cleanup

**Spec:** N/A (audit issue #1 — see [Docs/AUDIT-2026-05-19.md](Docs/AUDIT-2026-05-19.md))
**Date:** 2026-05-22
**Pre-condition:** [audit-hl-routes-decompose-pr1-pydantic-surface.md](.claude/briefs/audit-hl-routes-decompose-pr1-pydantic-surface.md) **MUST** be merged to master before this brief runs.

## Scope

Move the ~30 underscore helpers from `routes/hyperliquid.py` into 8 service modules under `src/dashboard_api/services/hl/`. Replace the module-global `_MANUAL_ORDERS` dict with a `ManualOrderStore` class exposed via `Depends`-compatible accessor in `deps.py`. Move `_get_hl_db` to `deps.py` as `get_hl_db`. Replace the lone `monkeypatch.setattr` in the test file with `app.dependency_overrides[get_hl_db]`.

Wire shape preserved exactly. No frontend changes.

## Acceptance criteria

- `src/dashboard_api/routes/hyperliquid.py` ≤ 200 LOC. Holds only imports, `router = APIRouter()`, and the 12 route handlers.
- Each of the 12 route handlers ≤ 12 LOC (exception: `GET /hl/stream` due to SSE plumbing). Each calls into services and returns a Pydantic model directly (the PR1 `Model.model_validate(...)` shims are removed).
- `grep -nE "dict\[str, Any\]" src/dashboard_api/routes/hyperliquid.py` returns **0 matches** in route-handler signatures and return types.
- `_MANUAL_ORDERS` and `_MANUAL_ORDERS_LOCK` are gone. `ManualOrderStore` (in `src/dashboard_api/services/hl/manual_orders.py`) replaces them. Routes obtain the store via `Depends(get_manual_order_store)`.
- `_get_hl_db` is gone from the route file; `get_hl_db` is in `dashboard_api/deps.py`; routes obtain it via `Depends(get_hl_db)`.
- All 13 existing tests in `tests/unit/test_hl_dashboard_api.py` pass with **one** edit: the `monkeypatch.setattr` at line 320 (pre-PR1 line number; verify against current file) is replaced by `app.dependency_overrides[get_hl_db] = lambda: None`. No other test-file edits.
- Each new service module has a parallel-tree unit test under `tests/unit/dashboard_api/services/hl/`.
- `make lint` passes; `make test-unit` passes; `make test-hl` passes.
- JSON regression check: pre- and post-PR2 `jq -S`-sorted dumps of all 12 endpoints diff byte-identical.
- Track-boundary rule respected. No new imports from `src/contracts/`. No frontend changes.

## Confirmed current state (post-PR1)

- `routes/hyperliquid.py` is ~1113 LOC and has:
  - 12 route handlers with `response_model=` annotations (PR1).
  - ~30 private underscore helpers spanning 6 concerns (config, signals, candles, order-book, fills, terminal-composition, manual-orders, system-status).
  - `_MANUAL_ORDERS` + `_MANUAL_ORDERS_LOCK` globals.
  - `_get_hl_db` helper.
  - `Model.model_validate(...)` shim at each handler return (PR1 — to be removed).
- `tests/unit/test_hl_dashboard_api.py` uses `app.dependency_overrides` for Redis, symbols, remote-info, clock; has **one** `monkeypatch.setattr` for `_get_hl_db`.
- `services/hl/_safe.py` exists (PR1); other services do not.
- `models/hl_*_models.py` files exist (PR1).
- `dashboard_api/deps.py` exposes `get_redis_client`, `get_redis_ops`, `get_hl_symbol_source`, `get_hl_remote_info`, `get_clock_ms`. PR2 adds `get_hl_db` and `get_manual_order_store`.

## Files to create

Folder: `src/dashboard_api/services/hl/`. One concept per file. Each ≤ 200 LOC.

- `services/hl/config.py` — `ensure_symbol(symbol: str | None, symbols: list[str]) → str`. **Two-argument signature preserved** (symbols come from `Depends(get_hl_symbol_source)`). Raises `HTTPException(400)` if unresolvable.
- `services/hl/signals.py` — `stream_entries(ops, key, count)`, `latest_feature_snapshot(ops, symbol)`, `is_hl_feed_stale(feature_snapshot, now_ms)` (**renamed** from `_hl_feed_stale` — jbuitenhuis plugin's `is_*` boolean prefix), `latest_signal(ops, symbol, feature_snapshot) → HLSignalSummary`.
- `services/hl/candles.py` — `load_candles(symbol, timeframe, limit, ops, remote: HLRemoteInfo) → list[HLCandle]`. REST delegated to the injected `remote`; the `_TIMEFRAME_TO_MS` map already lives in `hl_remote_info.py` — do not duplicate.
- `services/hl/order_book.py` — `load_order_book(ops, symbol, remote: HLRemoteInfo) → HLOrderBook`, `load_recent_trades(ops, symbol, limit=20) → list[HLRecentTrade]`.
- `services/hl/fills.py` — `filled_ts_to_ms`, `redis_hash_to_hl_fill_row`, `hl_fills_rows_from_redis`, `merge_hl_fill_rows`, `hl_performance_summary_from_rows`, `scan_hl_trade_logs`, `load_trade_logs`. Pure functions; accept `RedisOperations | None` and `DatabaseManager | None` as args.
- `services/hl/system_status.py` — `derive_risk_utilization`, `load_monitoring_metrics`, `is_halted`, `hl_halt_warning`, `system_status` (returns `HLSystemStatus`).
- `services/hl/terminal.py` — `build_snapshot(symbol, ops, symbols, remote, now_ms) → HLSnapshotResponse` plus smaller composers (`top_bar`, `event_log`, `chart_markers`, `account`, `current_position`, `terminal_hints`, `validate_manual_order`). `build_snapshot` is the **orchestrator** — accepted exception to the plugin's ~7-10 LOC function rule (30–60 LOC). Note in file docstring. Import direction is one-way: `terminal.py` imports from every sibling; no sibling imports from `terminal.py`.
- `services/hl/manual_orders.py` — `ManualOrderStore`:
  ```python
  class ManualOrderStore:
      def __init__(self) -> None: ...
      def list(self, symbol: str | None = None) -> list[HLOpenOrder]: ...
      def add(
          self,
          request: HLOrderRequest,
          symbol: str,
          executed_price: float | None,
          now_ms: int,
      ) -> HLOpenOrder: ...
      def cancel(self, order_id: str) -> HLOpenOrder: ...   # raises ValueError if unknown
  ```
  Internally holds `dict[str, HLOpenOrder]` + `Lock`. **No module-scoped singleton** — accessor lives in `deps.py`.

### Tests (parallel `tests/unit/` tree, per repo convention)

- `tests/unit/dashboard_api/services/hl/test_config.py`
- `tests/unit/dashboard_api/services/hl/test_signals.py`
- `tests/unit/dashboard_api/services/hl/test_candles.py`
- `tests/unit/dashboard_api/services/hl/test_order_book.py`
- `tests/unit/dashboard_api/services/hl/test_fills.py`
- `tests/unit/dashboard_api/services/hl/test_system_status.py`
- `tests/unit/dashboard_api/services/hl/test_terminal.py`
- `tests/unit/dashboard_api/services/hl/test_manual_orders.py`

Each service test uses the existing `redis_ops` fixture from `tests/conftest.py` (fakeredis).

## Files to modify

### `src/dashboard_api/deps.py`

Add two providers:
```python
from functools import lru_cache
from dashboard_api.services.hl.manual_orders import ManualOrderStore
from storage.database import DatabaseManager

@lru_cache(maxsize=1)
def get_manual_order_store() -> ManualOrderStore:
    return ManualOrderStore()

def get_hl_db() -> DatabaseManager | None:
    # body moved verbatim from routes/hyperliquid.py:_get_hl_db; semantics unchanged
    ...
```

If `deps.py` grows past ~120 LOC after these additions, split HL-specific deps into `dashboard_api/deps_hl.py` (plugin: organize by concept, not technology).

### `src/dashboard_api/routes/hyperliquid.py`

Replace contents with:
- Imports for the new services + models + `deps.py` providers.
- 12 route handlers, each ≤ 12 LOC. Each calls into services and returns a Pydantic model directly. The PR1 `Model.model_validate(...)` shims are removed.

Worked examples:
```python
@router.get("/hl/bootstrap", response_model=HLSnapshotResponse)
def get_hl_bootstrap(
    symbol: str | None = Query(default=None),
    ops: RedisOperations | None = Depends(get_redis_ops),
    symbols: list[str] = Depends(get_hl_symbol_source),
    remote: HLRemoteInfo = Depends(get_hl_remote_info),
    now_ms: int = Depends(get_clock_ms),
) -> HLSnapshotResponse:
    return build_snapshot(ensure_symbol(symbol, symbols), ops, symbols, remote, now_ms)

@router.post("/hl/orders", response_model=HLOpenOrder)
def create_hl_order(
    order: HLOrderRequest,
    store: ManualOrderStore = Depends(get_manual_order_store),
    ops: RedisOperations | None = Depends(get_redis_ops),
    symbols: list[str] = Depends(get_hl_symbol_source),
    remote: HLRemoteInfo = Depends(get_hl_remote_info),
    now_ms: int = Depends(get_clock_ms),
) -> HLOpenOrder:
    symbol = ensure_symbol(order.symbol, symbols)
    snapshot = build_snapshot(symbol, ops, symbols, remote, now_ms)
    validate_manual_order(order, snapshot)   # service helper; raises HTTPException on bad input/state
    return store.add(order, symbol, snapshot.topBar.price, now_ms)

@router.post("/hl/orders/{order_id}/cancel", response_model=HLOpenOrder)
def cancel_hl_order(
    order_id: str,
    store: ManualOrderStore = Depends(get_manual_order_store),
) -> HLOpenOrder:
    try:
        return store.cancel(order_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
```

SSE handler (accepted exception to the 12-LOC handler rule):
```python
@router.get("/hl/stream")
async def hl_stream_snapshot(
    symbol: str | None = Query(default=None),
    ops: RedisOperations | None = Depends(get_redis_ops),
    symbols: list[str] = Depends(get_hl_symbol_source),
    remote: HLRemoteInfo = Depends(get_hl_remote_info),
    now_ms: int = Depends(get_clock_ms),
) -> StreamingResponse:
    async def generator():
        normalized = ensure_symbol(symbol, symbols)
        while True:
            try:
                snapshot = build_snapshot(normalized, ops, symbols, remote, now_ms)
                yield f"data: {snapshot.model_dump_json()}\n\n"
            except Exception as exc:
                yield f"event: error\ndata: {json.dumps({'error': str(exc)})}\n\n"
            await asyncio.sleep(1.0)
    return StreamingResponse(generator(), media_type="text/event-stream")
```

**Delete:** `_MANUAL_ORDERS`, `_MANUAL_ORDERS_LOCK`, `_get_hl_db`, all ~30 underscore helpers, and the PR1 `Model.model_validate(...)` shims.

**Keep:** imports, `router = APIRouter()`, 12 route handlers.

**Target LOC:** ~150–200.

### `tests/unit/test_hl_dashboard_api.py`

Single edit at the lone `monkeypatch.setattr` site: replace
```python
monkeypatch.setattr("dashboard_api.routes.hyperliquid._get_hl_db", lambda: None)
```
with
```python
app.dependency_overrides[get_hl_db] = lambda: None
```
Add `get_hl_db` to the existing import block at the top. **No other test-file edits.**

### Frontend

**No changes.** Wire shape preserved.

## New interfaces

```
# services/hl/terminal.py
build_snapshot(symbol, ops, symbols, remote, now_ms) → HLSnapshotResponse
top_bar(symbol, feature_snapshot, system_status, signals) → HLTopBarState
event_log(symbol, signals, trades, system_status, manual_orders) → list[HLEventLogEntry]
chart_markers(trades, manual_orders) → list[HLChartMarker]
account(symbol, position, system_status, trades) → HLAccountState
current_position(symbol, mark_price, trades) → HLPositionState | None
terminal_hints(symbol, signals, feature_snapshot, fills_by_symbol) → list[HLTerminalHint]
validate_manual_order(order: HLOrderRequest, snapshot: HLSnapshotResponse) → None   # raises HTTPException

# services/hl/system_status.py
system_status(ops, feature_snapshot) → HLSystemStatus
is_halted(ops, feature_snapshot) → bool
hl_halt_warning(metrics, feature_snapshot, kill_switch_reason) → str | None
load_monitoring_metrics(ops) → dict[str, str]
derive_risk_utilization(metrics) → float | None

# services/hl/order_book.py
load_order_book(ops, symbol, remote: HLRemoteInfo) → HLOrderBook
load_recent_trades(ops, symbol, limit=20) → list[HLRecentTrade]

# services/hl/candles.py
load_candles(symbol, timeframe, limit, ops, remote: HLRemoteInfo) → list[HLCandle]

# services/hl/fills.py
load_trade_logs(ops, symbol, limit=25) → list[HLEventLogEntry]
hl_fills_rows_from_redis(ops) → list[HLFillRow]
merge_hl_fill_rows(redis_rows, sqlite_rows) → list[HLFillRow]
hl_performance_summary_from_rows(rows) → HLFillsSummary
scan_hl_trade_logs(ops, symbol, limit) → list[tuple[str, HLFillRow]]

# services/hl/signals.py
latest_feature_snapshot(ops, symbol) → dict[str, Any]   # internal-only escape; immediately wrapped by callers
latest_signal(ops, symbol, feature_snapshot) → HLSignalSummary
is_hl_feed_stale(feature_snapshot, now_ms) → bool
stream_entries(ops, key, count) → list[tuple[str, dict[str, Any]]]   # internal-only Redis pass-through

# services/hl/config.py
ensure_symbol(symbol: str | None, symbols: list[str]) → str   # raises HTTPException(400) if unresolvable

# services/hl/manual_orders.py
class ManualOrderStore:
    list(symbol: str | None = None) → list[HLOpenOrder]
    add(request, symbol, executed_price, now_ms) → HLOpenOrder
    cancel(order_id) → HLOpenOrder   # raises ValueError; route → HTTPException(404)

# dashboard_api/deps.py (additions)
get_hl_db() → DatabaseManager | None
get_manual_order_store() → ManualOrderStore   # @lru_cache(maxsize=1)
```

The two `dict[str, Any]` returns above (`latest_feature_snapshot`, `stream_entries`) are deliberate internal-only escapes — Redis hashes are loose by nature and the next call site immediately wraps them into typed models. They are **not** acceptable in route handlers.

## Test plan

- **Unit (per service):** seed fakeredis with realistic hashes/streams, call the service, assert it returns the right Pydantic model with expected fields. Edge case: Redis key missing → function returns `None` / empty list (matches pre-refactor behavior).
- **Unit (`ManualOrderStore`):** `add`, `list(symbol=None)`, `list(symbol="BTC")`, `cancel`, `cancel(unknown_id)` raising `ValueError`, and thread-safety smoke (two threads adding + listing concurrently).
- **Integration:** existing [tests/unit/test_hl_dashboard_api.py](tests/unit/test_hl_dashboard_api.py) — after the single `monkeypatch` → `dependency_overrides` swap, all 13 tests must pass unchanged. If any test fails, behavior preservation is broken — fix the service, not the test.
- **Regression (manual):** capture pre-PR2 JSON for each of the 12 endpoints (`curl … | jq -S > /tmp/hl-pre/<endpoint>.json`) from master-with-PR1, then on the PR2 branch (`/tmp/hl-post/<endpoint>.json`). `diff -r /tmp/hl-pre /tmp/hl-post` must produce zero output.
- **Lint:** `make lint` (catches import-cycle risk between `terminal.py` and its siblings).

## Order of work within PR2

1. Create `services/hl/__init__.py` if missing.
2. `services/hl/config.py` + `ensure_symbol` move + test. Update route file to import.
3. `services/hl/signals.py` + 4 functions + test (including `is_hl_feed_stale` rename). Update route file.
4. `services/hl/order_book.py` + test. Update route file.
5. `services/hl/candles.py` + test. Update route file.
6. `services/hl/system_status.py` + test. Update route file.
7. `services/hl/fills.py` + 7 functions + test. Update route file.
8. `services/hl/manual_orders.py` + `ManualOrderStore` + test.
9. Update `deps.py`: add `get_hl_db` (move body from route file) and `get_manual_order_store`.
10. `services/hl/terminal.py` + composers + `build_snapshot` + `validate_manual_order` + test. Imports from every sibling.
11. Final route file rewrite: 12 thin handlers; delete all `_*` helpers and `_MANUAL_ORDERS` globals; remove PR1 `Model.model_validate(...)` shims.
12. Test file: swap the one `monkeypatch` for `dependency_overrides[get_hl_db]`.
13. Capture pre-PR2 JSON (from master-with-PR1) and post-PR2 JSON; `diff -r`.
14. `make lint`, `make test-unit`, `make test-hl`.

After each step that touches the route file, run `make test-unit -k test_hl_dashboard_api` to catch regressions early.

## Do not touch

- `frontend/` — wire shape preserved.
- Other route files in `src/dashboard_api/routes/`.
- `src/agents/`.
- `tests/conftest.py`.
- `src/redis_layer/keys.py`.
- `src/dashboard_api/hl_remote_info.py` — already shared in PR1; PR2 doesn't touch it.
- `src/dashboard_api/models/hl_*_models.py` — created in PR1; PR2 only imports from them.
- `src/dashboard_api/services/hl/_safe.py` — created in PR1; PR2 only imports from it.

## Pre-conditions / notes

- **PR1 has merged.** Models, `response_model=` annotations, and `_safe.py` are on master.
- **Inherited risk-bypass (preserved, not fixed here):** `POST /hl/orders` does not route through `HLRiskLimits` / circuit-breaker checks (only the inline live-mode / halted / limit-price checks, which `validate_manual_order` preserves). The operational rule "Never bypass risk checks or circuit breakers" applies to algorithmic flows; manual paper orders have been treated as exempt. If that exemption is to be revoked, file a follow-on brief — do **not** fold it into this refactor.
- **Documented function-size exceptions:** `build_snapshot` (orchestrator, 30–60 LOC) and `hl_stream_snapshot` (SSE plumbing, ~15 LOC). Both are pure orchestration; further extraction would obscure.
- **Boolean naming:** plugin requires `is_*` / `has_*` / `can_*` / `should_*`. `_hl_feed_stale` → `is_hl_feed_stale` during the signals extraction.
- **Lint guards the cycle:** `terminal.py` imports from every sibling under `services/hl/`; no sibling imports from `terminal.py`. `make lint` catches accidental reverse imports.
- **LOC budget for the route file:** ≤ 200 after step 11. If a handler exceeds 12 LOC (other than `/hl/stream`), extract another service function.
- **No new third-party deps.** Pydantic v2 already in `requirements.txt`.
- Verify [audit-redis-di-tests.md](.claude/briefs/audit-redis-di-tests.md) (#9) against today's code before running it — much of its DI scope is already done.
