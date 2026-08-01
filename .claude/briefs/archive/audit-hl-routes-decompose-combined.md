# Brief: Decompose `routes/hyperliquid.py` into services + Pydantic response models
**Spec:** N/A (audit issue #1 — see [Docs/AUDIT-2026-05-19.md](Docs/AUDIT-2026-05-19.md))  **Date:** 2026-05-22 (revised after second-opinion review)

## Recommended PR split

This work lands as **two PRs**, not one. See "Migration strategy" near the end for full detail.
- **PR1** — Pydantic models + `response_model=` + `_safe.py` consolidation (~600 LOC, low-risk, unblocks the Zod brief).
- **PR2** — Service extraction + `ManualOrderStore` + remaining DI cleanup (~1500 LOC moved).

Each PR is independently verifiable via JSON regression diff across all 12 endpoints.

## Acceptance criteria

- `src/dashboard_api/routes/hyperliquid.py` ≤ 200 LOC at the end of PR2. Every helper that does I/O, REST orchestration, hash→row mapping, or snapshot composition has been moved to a service module under `src/dashboard_api/services/hl/`. The route file holds only imports, the `APIRouter`, and the 12 route handlers.
- Each of the 12 HL route handlers ≤ 12 LOC (exceptions: `GET /hl/stream` due to SSE plumbing, see "Pre-conditions") and declares `response_model=` against a Pydantic model from `src/dashboard_api/models/hl_*_models.py`. Zero handlers return a bare `dict[str, Any]`.
- The module-global `_MANUAL_ORDERS` dict and `_MANUAL_ORDERS_LOCK` are replaced by a `ManualOrderStore` class in `src/dashboard_api/services/hl/manual_orders.py`. The store is exposed via `get_manual_order_store()` in `dashboard_api/deps.py` (FastAPI `Depends`-compatible, `@lru_cache(maxsize=1)`). No global mutable dict remains.
- `grep -nE "dict\[str, Any\]" src/dashboard_api/routes/hyperliquid.py` returns **0 matches** in route-handler signatures and return-types.
- All 13 existing tests in `tests/unit/test_hl_dashboard_api.py` pass with **one** change: the lone `monkeypatch.setattr(... _get_hl_db ...)` at line 320 is replaced by `app.dependency_overrides[get_hl_db] = lambda: None`. No other test-side edits.
- New service modules have parallel-tree unit tests under `tests/unit/dashboard_api/services/hl/` and `tests/unit/dashboard_api/models/`. (Parallel tree is the documented intentional repo deviation from the jbuitenhuis plugin's co-located default — see CLAUDE.md.)
- `make lint` passes; `make test-unit` passes; `make test-hl` passes.
- Track-boundary rule respected: no new imports from `src/contracts/` inside HL services. Existing imports (`venues.hyperliquid.config`, `storage.hl_fills_repo`, `redis_layer.keys.hl_*`) stay where they are.
- No frontend changes. Wire shape preserved exactly; the Zod brief consumes the new typed surface in a follow-up.
- JSON regression check passes: pre- and post-refactor `jq -S`-sorted dumps of all 12 endpoints diff byte-identical.

## Confirmed current state (re-verified 2026-05-22, post-DI refactor)

- [src/dashboard_api/routes/hyperliquid.py](src/dashboard_api/routes/hyperliquid.py) is **1113 LOC**. Anatomy:
  - 12 route handlers (lines 868–1113). Routes **already** use FastAPI `Depends`-based DI for `get_redis_ops`, `get_hl_symbol_source`, `get_hl_remote_info`, `get_clock_ms` (defined in [src/dashboard_api/deps.py](src/dashboard_api/deps.py)).
  - Only `HLOrderRequest` (POST body, line 61) is typed as Pydantic; **no handler declares `response_model=`** (verified: 0 occurrences).
  - ~30 private underscore-prefixed helpers spanning 6 logical concerns.
  - Module-global mutable state: `_MANUAL_ORDERS: dict[str, dict[str, Any]] = {}` + `_MANUAL_ORDERS_LOCK = Lock()` (lines 57–58).
  - 62 occurrences of `dict[str, Any]` across the file.
- [src/dashboard_api/hl_remote_info.py](src/dashboard_api/hl_remote_info.py) (172 LOC) **already exists** and owns REST fetches (`fetch_order_book`, `fetch_mid`, `fetch_candles`), injected via `get_hl_remote_info`. The new `services/hl/order_book.py` and `services/hl/candles.py` **call into the injected `HLRemoteInfo`** — they do not re-implement fetchers.
- `hl_remote_info.py` currently has its own private `_safe_float` / `_safe_int` — duplicated with the route file. PR1 consolidates both into `services/hl/_safe.py`.
- [src/dashboard_api/models/trade_log_models.py](src/dashboard_api/models/trade_log_models.py) (61 LOC) is the reference pattern — Pydantic v2, one class per row/response, optional fields use `| None = None`.
- [tests/unit/test_hl_dashboard_api.py](tests/unit/test_hl_dashboard_api.py) (534 LOC, 13 tests) **already uses** `app.dependency_overrides` for Redis, symbols, remote-info, clock. Only **one** `monkeypatch.setattr` remains (for `_get_hl_db` at line 320). After PR2 that single patch becomes a `dependency_overrides[get_hl_db]` line.
- `src/dashboard_api/services/` directory does **not yet exist**. PR2 creates it.
- Sibling briefs: [audit-hl-zod-schemas.md](.claude/briefs/audit-hl-zod-schemas.md) (#2) and [audit-redis-di-tests.md](.claude/briefs/audit-redis-di-tests.md) (#9). **Verify #9 against today's code before running** — much of its DI scope is already complete (Redis/symbols/remote-info/clock all DI'd).

## Files to create — PR1 (Pydantic models)

Split by concept (one concept per file, jbuitenhuis plugin rule):

- `src/dashboard_api/models/hl_request_models.py` — request bodies. Holds `HLOrderRequest` (moved from route file).
- `src/dashboard_api/models/hl_market_models.py` — market data: `HLCandle`, `HLCandleResponse`, `HLOrderBookLevel`, `HLOrderBook`, `HLRecentTrade`, `HLTopBarState`, `HLMarketSnapshot`.
- `src/dashboard_api/models/hl_account_models.py` — account / position / fills: `HLPositionState`, `HLOpenOrder`, `HLOpenOrdersResponse`, `HLAccountState`, `HLAccountResponse`, `HLFillRow`, `HLFillsResponse`, `HLFillsSummary`.
- `src/dashboard_api/models/hl_terminal_models.py` — terminal / UI composition: `HLSignalSummary` (+ nested `HLSignalMetrics`), `HLEventLogEntry`, `HLEventLogResponse`, `HLChartMarker`, `HLSystemStatus` (+ nested `HLCircuitBreaker`, `HLSystemMetrics`), `HLStatusResponse`, `HLMetaResponse`, `HLSnapshotResponse`, plus `HLTerminalHint` — Pydantic discriminated union (`Annotated[Union[...], Field(discriminator="kind")]`) of `HLTerminalHintFillsOnOtherSymbols`, `HLTerminalHintStaleSignal`, `HLTerminalHintStaleFeatures`.

Field-naming: **camelCase identifiers** (legal Python, matches existing wire shape 1:1, no alias config needed). Document the choice in a single-line docstring at the top of each file.

Splitting prevents the model module from exceeding the plugin's ~200 LOC soft ceiling — 20+ classes plus a discriminated union would otherwise land around 300 LOC.

## Files to create — PR2 (services)

Folder: `src/dashboard_api/services/hl/`. One concept per file. Each ≤ 200 LOC.

- `src/dashboard_api/services/__init__.py` — empty marker.
- `src/dashboard_api/services/hl/__init__.py` — empty marker.
- `src/dashboard_api/services/hl/_safe.py` — `safe_float`, `safe_int`, `safe_json`. **Created in PR1**; `hl_remote_info.py` and the route file both import from here in PR1 (kills today's duplication).
- `src/dashboard_api/services/hl/config.py` — `ensure_symbol(symbol: str | None, symbols: list[str]) → str` — keep the **two-argument signature**; symbols come from the `Depends(get_hl_symbol_source)` chain. Raises `HTTPException(400)` if the symbol is invalid and no default is available.
- `src/dashboard_api/services/hl/signals.py` — `stream_entries`, `latest_feature_snapshot`, `is_hl_feed_stale` (plugin: `is_` boolean prefix; rename from current `_hl_feed_stale`), `latest_signal`. Returns Pydantic `HLSignalSummary`.
- `src/dashboard_api/services/hl/candles.py` — `load_candles(symbol, timeframe, limit, ops, remote: HLRemoteInfo) → list[HLCandle]`. The `_TIMEFRAME_TO_MS` map already lives in `hl_remote_info.py`; **do not duplicate** — import or accept the timeframe as pre-validated.
- `src/dashboard_api/services/hl/order_book.py` — `load_order_book(ops, symbol, remote: HLRemoteInfo) → HLOrderBook`, `load_recent_trades(ops, symbol, limit=20) → list[HLRecentTrade]`. REST delegated to the injected `remote`.
- `src/dashboard_api/services/hl/fills.py` — `filled_ts_to_ms`, `redis_hash_to_hl_fill_row`, `hl_fills_rows_from_redis`, `merge_hl_fill_rows`, `hl_performance_summary_from_rows`, `scan_hl_trade_logs`, `load_trade_logs`. Pure functions; accept `RedisOperations | None` and `DatabaseManager | None` as args.
- `src/dashboard_api/services/hl/system_status.py` — `derive_risk_utilization`, `load_monitoring_metrics`, `is_halted`, `hl_halt_warning`, `system_status`. Returns `HLSystemStatus`.
- `src/dashboard_api/services/hl/terminal.py` — `build_snapshot(symbol, ops, symbols, remote, now_ms) → HLSnapshotResponse` plus the smaller composers (`top_bar`, `event_log`, `chart_markers`, `account`, `current_position`, `terminal_hints`). `build_snapshot` is **the orchestrator** and is one of two documented exceptions to the plugin's ~7-10 LOC function rule (the other is the SSE handler) — note in the file docstring. Dependency direction is one-way: `terminal.py` imports from every sibling; no sibling imports from `terminal.py`. `make lint` catches cycles.
- `src/dashboard_api/services/hl/manual_orders.py`:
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
  Internally holds `dict[str, HLOpenOrder]` + `Lock`. **No module-scoped singleton.** Accessor lives in `deps.py`.

## Files to modify — PR1

- `src/dashboard_api/routes/hyperliquid.py`:
  - Add `response_model=` to all 12 route decorators.
  - Inside each handler, wrap the existing `dict` return from `_build_snapshot` / `_load_candles` / etc. in `Model.model_validate(...)` at the boundary. Existing helpers stay; this is the transient shim that PR2 removes.
  - Replace local `_safe_float` / `_safe_int` / `_safe_json` with imports from `services/hl/_safe.py`.
  - Move `HLOrderRequest` definition to `models/hl_request_models.py`; import it.
- `src/dashboard_api/hl_remote_info.py`:
  - Replace local `_safe_float` / `_safe_int` with imports from `services/hl/_safe.py`. Pure DRY cleanup.

## Files to modify — PR2

- `src/dashboard_api/routes/hyperliquid.py` — replace contents with:
  - Imports for the new services + models.
  - 12 route handlers, each ≤ 12 LOC. Worked examples:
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
        validate_manual_order(order, snapshot)   # service: live-mode disabled, halted check, limit-price check; raises HTTPException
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
  - SSE handler (`/hl/stream`) — worked example, accepted exception to the 12-LOC handler rule:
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
  - Error mapping: services raise `ValueError` for unknown ids / invalid state; route handlers translate to `HTTPException(404)` / `HTTPException(400)` consistently. `validate_manual_order` is a thin service helper that wraps the existing inline checks (live-mode disabled → 400, system halted → 409, missing limit price → 422) and raises `HTTPException` directly.
  - Delete: `_MANUAL_ORDERS`, `_MANUAL_ORDERS_LOCK`, `_get_hl_db` (moved to `deps.py`), all ~30 underscore helpers, and the PR1 `Model.model_validate(...)` shims.
  - Keep: imports, `router = APIRouter()`, 12 route handlers.
  - Target LOC: ~150–200.

- `src/dashboard_api/deps.py` — add two providers:
  ```python
  from functools import lru_cache
  from dashboard_api.services.hl.manual_orders import ManualOrderStore
  from storage.database import DatabaseManager

  @lru_cache(maxsize=1)
  def get_manual_order_store() -> ManualOrderStore:
      return ManualOrderStore()

  def get_hl_db() -> DatabaseManager | None:
      # moved verbatim from routes/hyperliquid.py:_get_hl_db; semantics unchanged
      ...
  ```
  If `deps.py` grows past ~120 LOC after these additions, split HL-specific deps into `dashboard_api/deps_hl.py` (plugin: organize by concept, not technology).

- `tests/unit/test_hl_dashboard_api.py` — **single** edit: at line 320, replace
  ```python
  monkeypatch.setattr("dashboard_api.routes.hyperliquid._get_hl_db", lambda: None)
  ```
  with
  ```python
  app.dependency_overrides[get_hl_db] = lambda: None
  ```
  Add `get_hl_db` to the import block at the top. No other test-side changes — `app.dependency_overrides` already handles Redis, symbols, remote-info, and clock.

- `frontend/types/hyperliquid.ts`, `frontend/api/hyperliquid.ts` — **no changes**. Wire shape preserved.

## Files to create — co-located parallel-tree tests

(Repo convention is parallel `tests/unit/` tree, the documented intentional deviation from the jbuitenhuis plugin's co-located default — see CLAUDE.md.)

PR1:
- `tests/unit/dashboard_api/models/test_hl_request_models.py`
- `tests/unit/dashboard_api/models/test_hl_market_models.py`
- `tests/unit/dashboard_api/models/test_hl_account_models.py`
- `tests/unit/dashboard_api/models/test_hl_terminal_models.py`
- `tests/unit/dashboard_api/services/hl/test_safe.py` — `_safe.py` is shared infra, test directly.

PR2:
- `tests/unit/dashboard_api/services/hl/test_config.py`
- `tests/unit/dashboard_api/services/hl/test_signals.py`
- `tests/unit/dashboard_api/services/hl/test_candles.py`
- `tests/unit/dashboard_api/services/hl/test_order_book.py`
- `tests/unit/dashboard_api/services/hl/test_fills.py`
- `tests/unit/dashboard_api/services/hl/test_system_status.py`
- `tests/unit/dashboard_api/services/hl/test_terminal.py`
- `tests/unit/dashboard_api/services/hl/test_manual_orders.py`

Each service test uses the existing `redis_ops` fixture from `tests/conftest.py` (fakeredis).

## New interfaces

Service surface (types reference Pydantic models from the four `models/hl_*_models.py` files):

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
    add(request: HLOrderRequest, symbol: str, executed_price: float | None, now_ms: int) → HLOpenOrder
    cancel(order_id: str) → HLOpenOrder   # raises ValueError; route → HTTPException(404)

# dashboard_api/deps.py
get_hl_db() → DatabaseManager | None
get_manual_order_store() → ManualOrderStore   # @lru_cache(maxsize=1)
```

The two `dict[str, Any]` returns above (`latest_feature_snapshot`, `stream_entries`) are **deliberate internal-only escapes** — Redis hashes are loose by nature and the next call site immediately wraps them into typed models. They are **not** acceptable in route handlers.

Routes (URLs unchanged; `response_model=` is the new addition):

```
GET  /hl/bootstrap                       → HLSnapshotResponse
GET  /hl/market/{symbol}/candles         → HLCandleResponse
GET  /hl/account                         → HLAccountResponse
GET  /hl/open-orders                     → HLOpenOrdersResponse
GET  /hl/event-log                       → HLEventLogResponse
POST /hl/orders                          → HLOpenOrder
POST /hl/orders/{order_id}/cancel        → HLOpenOrder
GET  /hl/status                          → HLStatusResponse
GET  /hl/meta                            → HLMetaResponse
GET  /hl/fills                           → HLFillsResponse
GET  /hl/fills/summary                   → HLFillsSummary
GET  /hl/stream                          → StreamingResponse  (SSE; payload = HLSnapshotResponse via model_dump_json per tick)
```

## Test plan

- **unit (per-service):** seed fakeredis with realistic hashes/streams, call the service function, assert it returns the right Pydantic model with expected fields. Edge case: Redis key missing → function returns `None` / empty list (matches pre-refactor behaviour).
- **unit (`ManualOrderStore`):** `add`, `list(symbol=None)`, `list(symbol="BTC")`, `cancel`, `cancel(unknown_id)` raising `ValueError`, and thread-safety smoke (two threads adding + listing concurrently).
- **unit (model schemas):** each model parses a valid wire fixture and rejects an invalid one; `HLTerminalHint` discriminated-union variants parse independently and a wrong `kind` fails. Round-trip via `model_dump()` reproduces the original wire dict.
- **integration:** existing [tests/unit/test_hl_dashboard_api.py](tests/unit/test_hl_dashboard_api.py) exercises route → service → Redis through the FastAPI test client. After the one `monkeypatch` → `dependency_overrides` swap, all 13 tests must pass unchanged.
- **regression (manual, both PRs):** capture pre-refactor JSON for each of the 12 endpoints via `curl … | jq -S > /tmp/hl-pre/<endpoint>.json`, then post-refactor (`/tmp/hl-post/<endpoint>.json`), `diff -r` the two trees. Field set, key ordering (via `-S`), null vs missing — must be byte-identical.
- **lint:** `make lint` (catches import cycles between `services/hl/terminal.py` and its siblings).

## Migration strategy (2-PR split)

### PR1 — Pydantic surface (~600 LOC added; low risk)

Goal: every route is `response_model=`-annotated; wire shape unchanged; service layer untouched.

1. Create `services/hl/_safe.py` and `tests/unit/dashboard_api/services/hl/test_safe.py`.
2. Update `routes/hyperliquid.py` and `hl_remote_info.py` to import from `_safe.py` (kills duplication).
3. Create the four `models/hl_*_models.py` files + their parallel-tree tests.
4. Move `HLOrderRequest` from route file to `hl_request_models.py`; update import.
5. Add `response_model=` to all 12 route decorators. Inside each handler, wrap the existing dict return in `Model.model_validate(...)` at the boundary. Helpers like `_build_snapshot` stay untouched.
6. Run `make lint`, `make test-unit`, `make test-hl`. JSON regression check across all 12 endpoints.

**Unblocks:** [audit-hl-zod-schemas.md](.claude/briefs/audit-hl-zod-schemas.md) (#2). The OpenAPI schema is now well-typed; `datamodel-code-generator` (or equivalent) can derive frontend types in parallel.

### PR2 — Service extraction + DI cleanup (~1500 LOC moved)

Goal: route file ≤ 200 LOC, no globals, services own behaviour.

1. Create `services/hl/` package + the 8 service modules.
2. Move helpers out of route file into matching services; each service returns typed Pydantic models.
3. Replace `_MANUAL_ORDERS` global with `ManualOrderStore`; expose via `get_manual_order_store` in `deps.py`.
4. Move `_get_hl_db` from route file to `deps.py` as `get_hl_db`.
5. Replace the PR1 `Model.model_validate(...)` shims with direct service returns.
6. Update `test_hl_dashboard_api.py`: one `monkeypatch` → `app.dependency_overrides[get_hl_db]`.
7. Add the 8 service-level + 1 store-level unit-test files.
8. Run `make lint`, `make test-unit`, `make test-hl`. JSON regression check across all 12 endpoints.

Each PR is independently mergeable and revertible. Doing both as one PR is possible but yields ~2100 lines across ~25 files — review and revert cost is high. The 2-PR plan keeps each review under ~600 / ~1500 lines.

## Do not touch

- `frontend/` — wire shape preserved exactly; [audit-hl-zod-schemas.md](.claude/briefs/audit-hl-zod-schemas.md) consumes the new typed surface.
- `src/dashboard_api/routes/{health,trade_log,positions,learner,risk,risk_state,signal,latency,executor_metrics,bot_control,system_logs,market_data,polymarket_markets,docker_status,lifecycle,strategist,metrics}.py` — unrelated. Don't refactor sibling routes.
- `src/agents/` — agent code is untouched. (Audit issue #3 is the executor cross-track fix; issue #4 is `_process_market` decomposition. Both have their own briefs.)
- `tests/conftest.py` — shared fixtures unchanged.
- `src/redis_layer/keys.py` — HL key helpers already exist.

## Pre-conditions / notes

- **Field-naming approach:** camelCase identifiers in Pydantic models. Legal Python; matches existing wire 1:1; no alias config required. Document this in each model file's docstring.
- **SSE handler change:** `/hl/stream` switches from `json.dumps(snapshot)` to `snapshot.model_dump_json()` (Pydantic v2). Field order preserved by Pydantic. Capture pre/post regression with `jq -S` (sorted keys) for stable diff.
- **`get_redis_ops()`** returns `RedisOperations | None`. Services must handle `None` everywhere — do not change `None`-fallback semantics.
- **Inherited risk-bypass (preserved, not fixed here):** `POST /hl/orders` and the `_MANUAL_ORDERS` flow today do **not** route through `HLRiskLimits` / circuit-breaker checks (only an inline "live mode disabled" / halted / limit-price-required check, which `validate_manual_order` preserves). The operational rule "Never bypass risk checks or circuit breakers" applies to algorithmic flows; manual paper orders have been treated as exempt. If that exemption is to be revoked, file a follow-on brief — do **not** fold it into this refactor.
- **Documented function-size exceptions:** `build_snapshot` (orchestrator, 30–60 LOC) and `hl_stream_snapshot` (SSE plumbing, ~15 LOC). Both are pure orchestration; further extraction would obscure rather than clarify. Note each in its file docstring.
- **OpenAPI / Zod handoff:** PR1 alone makes `/openapi.json` a real contract. The Zod brief can derive `frontend/types/hyperliquid.ts` from the OpenAPI schema via `datamodel-code-generator` (or equivalent), removing hand-maintained TS types.
- **Boolean naming:** plugin requires `is_*` / `has_*` / `can_*` / `should_*`. Rename current `_hl_feed_stale` → `is_hl_feed_stale` during service extraction.
- **Lint guards the cycle:** `terminal.py` imports from every sibling under `services/hl/`; no sibling imports from `terminal.py`. `make lint` catches accidental reverse imports.
- **LOC budget for the route file after PR2:** aim for ≤ 200. If a handler exceeds 12 LOC (other than `/hl/stream`), extract another service function rather than letting the handler grow.
- **No new third-party deps.** Pydantic v2 already in `requirements.txt`.
- **Verify [audit-redis-di-tests.md](.claude/briefs/audit-redis-di-tests.md) (#9) against today's code before running** — much of its DI scope is already done (Redis, symbols, remote-info, clock).
