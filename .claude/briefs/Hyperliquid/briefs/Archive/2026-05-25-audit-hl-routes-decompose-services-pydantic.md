# Brief: Decompose `routes/hyperliquid.py` into services + Pydantic response models
**Spec:** N/A (audit issue #1 — see `Docs/AUDIT-2026-05-19.md`)  **Date:** 2026-05-22

## Acceptance criteria
- `src/dashboard_api/routes/hyperliquid.py` ≤ 200 LOC. Every helper that does I/O, REST fetching, hash→row mapping, or snapshot composition has been moved to a service module under `src/dashboard_api/services/hl/`. The route file holds only: imports, the `APIRouter`, the 12 route handlers, and the `HLOrderRequest` request model.
- Each of the 12 HL route handlers ≤ 12 LOC and declares `response_model=` against a Pydantic model from `src/dashboard_api/models/hl_terminal_models.py`. Zero handlers return a bare `dict[str, Any]`.
- The module-global `_MANUAL_ORDERS` dict and `_MANUAL_ORDERS_LOCK` are replaced by a `ManualOrderStore` class in `src/dashboard_api/services/hl/manual_orders.py`. A single module-scoped instance is exposed via a `Depends`-compatible accessor; no global mutable dict remains in the route file.
- `grep -nE "dict\[str, Any\]" src/dashboard_api/routes/hyperliquid.py` returns **0 matches** in route-handler signatures and return-types (acceptable only inside internal helpers that immediately wrap into a Pydantic model; goal is zero).
- All existing tests in `tests/unit/test_hl_dashboard_api.py` still pass after patch-paths are repointed (see Pre-conditions). No behaviour change visible to clients: every response body has the same field set, the same JSON shape, and the same status codes as before. Smoke test: hit each of the 12 endpoints in dev and `diff` the JSON body against pre-refactor capture.
- New service modules have co-located unit tests (`<module>.test.py` next to source, parallel `tests/unit/` tree per repo convention — see "Files to create" for paths).
- `make lint` passes; `make test-unit` passes; `make test-hl` passes.
- Track-boundary rule respected: no new imports from `src/contracts/` inside HL services. Existing imports (`venues.hyperliquid.config`, `storage.hl_fills_repo`, `redis_layer.keys.hl_*`) stay where they are.
- No frontend changes in this brief. Wire shapes are preserved exactly; the frontend Zod-schema brief (`audit-hl-zod-schemas.md`) consumes the new typed surface in a follow-up.

## Confirmed current state (verified 2026-05-22)
- `src/dashboard_api/routes/hyperliquid.py` is **1221 LOC**. Anatomy:
  - 12 route handlers (lines 1020–1228): `GET /hl/bootstrap`, `GET /hl/market/{symbol}/candles`, `GET /hl/account`, `GET /hl/open-orders`, `GET /hl/event-log`, `POST /hl/orders`, `POST /hl/orders/{order_id}/cancel`, `GET /hl/status`, `GET /hl/meta`, `GET /hl/fills`, `GET /hl/fills/summary`, `GET /hl/stream`. Only `HLOrderRequest` (POST body, line 65) is typed as Pydantic; **no handler declares `response_model=`**.
  - 35+ private helpers spanning 6 logical concerns (config, signals, candles, order-book, fills, terminal-composition, manual-orders, system-status).
  - Module-global mutable state: `_MANUAL_ORDERS: dict[str, dict[str, Any]] = {}` + `_MANUAL_ORDERS_LOCK = Lock()` (lines 61–62).
  - 63 occurrences of `dict[str, Any]` across this single file (per audit).
- `src/dashboard_api/models/trade_log_models.py` (61 LOC) is the reference pattern for response models — Pydantic v2, one class per row/response, optional fields use `| None = None`. Mirror this style.
- `src/dashboard_api/deps.py` already exposes `get_redis_ops()` — used by `routes/signal.py`, `routes/risk.py`, `routes/lifecycle.py`, etc. Route file currently shadows this with a private `_get_redis_ops()` (line 96). Replace the shadow.
- `tests/unit/test_hl_dashboard_api.py` (520 LOC) patches `dashboard_api.routes.hyperliquid.<helper>` in **~40 sites** across these names: `_get_redis_ops`, `_load_symbols`, `_fetch_remote_order_book`, `_fetch_remote_mid`, `_fetch_remote_candles`, `_get_hl_db`, `time.time`. After the split each patch must be re-pointed to the new module home, e.g. `dashboard_api.services.hl.order_book._fetch_remote_order_book`. Test logic stays identical — only string paths change.
- The companion audit briefs `audit-hl-zod-schemas.md` (#2) and `audit-redis-di-tests.md` (#9) live alongside this brief. **This brief does NOT** introduce frontend Zod, and does NOT convert tests to `Depends`-overrides — those are deliberate scope-cuts handed to the sibling briefs.
- `src/dashboard_api/services/` directory does **not yet exist**. This brief creates it.
- The companion brief `audit-events-pydantic.md` (audit issue #5, domain events) is independent — no coupling.

## Files to create

### Pydantic response models
- `src/dashboard_api/models/hl_terminal_models.py` — one Pydantic v2 `BaseModel` per HL response payload. **Field names must match the current JSON keys exactly** (camelCase — the existing code emits camelCase via dict literals; preserve it with `model_config = ConfigDict(populate_by_name=True)` + `Field(alias=...)` where Python identifier rules force snake_case, or just use camelCase identifiers since they are valid Python). Required classes — derived from the camelCase keys observed in `_build_snapshot`, `_top_bar`, `_account`, `_system_status`, `_event_log`, `_chart_markers`, `_current_position`, `_load_recent_trades`, `_terminal_hints`, `_manual_orders`, `_load_order_book`, `_load_candles`, and the frontend reference `frontend/types/hyperliquid.ts`:
  - `HLCandle`, `HLCandleResponse`
  - `HLTopBarState`, `HLMarketSnapshot`
  - `HLOrderBookLevel`, `HLOrderBook`
  - `HLRecentTrade`
  - `HLSignalSummary` (with nested `HLSignalMetrics`)
  - `HLPositionState`
  - `HLOpenOrder`, `HLOpenOrdersResponse`
  - `HLEventLogEntry`, `HLEventLogResponse`
  - `HLTerminalHint` — Pydantic discriminated union (`Annotated[Union[...], Field(discriminator="kind")]`) of three variants: `HLTerminalHintFillsOnOtherSymbols`, `HLTerminalHintStaleSignal`, `HLTerminalHintStaleFeatures`
  - `HLSystemStatus` (with nested `HLCircuitBreaker`, `HLSystemMetrics`)
  - `HLChartMarker`
  - `HLAccountState`, `HLAccountResponse`
  - `HLSnapshotResponse` (bootstrap)
  - `HLStatusResponse` (for `GET /hl/status` — currently returns `dict[str, Any]`, capture observed shape)
  - `HLMetaResponse` (for `GET /hl/meta` — `{symbols, timeframes, …}`)
  - `HLFillRow`, `HLFillsResponse`, `HLFillsSummary`
  - Reuse `HLOrderRequest` from the route file (move into `models/hl_terminal_models.py` so all request+response models live together).

### Service modules
Folder: `src/dashboard_api/services/hl/`. One file per concept. Each file ≤ 200 LOC.

- `src/dashboard_api/services/__init__.py` — empty marker.
- `src/dashboard_api/services/hl/__init__.py` — empty marker.
- `src/dashboard_api/services/hl/config.py` — `hl_config_paths() → list[Path]`, `load_hl_config_safe() → HLConfig | None`, `load_symbols() → list[str]`, `ensure_symbol(symbol: str | None) → str`. Strip leading `_` from names (these are now the module's public API).
- `src/dashboard_api/services/hl/signals.py` — `stream_entries`, `latest_feature_snapshot`, `hl_feed_stale`, `latest_signal`. Returns Pydantic `HLSignalSummary` (not a `dict`).
- `src/dashboard_api/services/hl/candles.py` — `load_candles`, `fetch_remote_candles`. Returns `list[HLCandle]`. Internal `_TIMEFRAME_TO_MS` map stays here.
- `src/dashboard_api/services/hl/order_book.py` — `load_order_book`, `fetch_remote_order_book`, `fetch_remote_mid`, `load_recent_trades`. Returns `HLOrderBook` / `list[HLRecentTrade]`.
- `src/dashboard_api/services/hl/fills.py` — `filled_ts_to_ms`, `redis_hash_to_hl_fill_row`, `hl_fills_rows_from_redis`, `merge_hl_fill_rows`, `hl_performance_summary_from_rows`, `scan_hl_trade_logs`, `load_trade_logs`. Pure functions; no Redis I/O constructed here — accept `RedisOperations | None` and `DatabaseManager | None` as args. Returns `HLFillsResponse`, `HLFillsSummary`, `list[HLFillRow]`.
- `src/dashboard_api/services/hl/system_status.py` — `derive_risk_utilization`, `load_monitoring_metrics`, `is_halted`, `hl_halt_warning`, `system_status`. Returns `HLSystemStatus`.
- `src/dashboard_api/services/hl/terminal.py` — `top_bar`, `event_log`, `chart_markers`, `account`, `current_position`, `terminal_hints`, `build_snapshot`. `build_snapshot(symbol: str) → HLSnapshotResponse` is the only function called by the bootstrap route + stream route. Internally composes the other services.
- `src/dashboard_api/services/hl/manual_orders.py` — defines:
  ```
  class ManualOrderStore:
      def __init__(self) -> None: ...
      def list(self, symbol: str | None = None) -> list[HLOpenOrder]: ...
      def add(self, request: HLOrderRequest) -> HLOpenOrder: ...
      def cancel(self, order_id: str) -> HLOpenOrder: ...   # raises ValueError if unknown
  ```
  Internally holds `dict[str, HLOpenOrder]` + `Lock`. Module exposes a single `_store = ManualOrderStore()` instance and a `get_manual_order_store() → ManualOrderStore` accessor (so the route can `Depends(get_manual_order_store)` later when issue #9 wires DI; for now the route can import the accessor directly).
- `src/dashboard_api/services/hl/_safe.py` — `safe_float`, `safe_int`, `safe_json`. Three trivial coercers used across multiple services; co-locate.

### Co-located tests (parallel `tests/unit/` tree, per repo convention)
- `tests/unit/dashboard_api/services/hl/test_config.py`
- `tests/unit/dashboard_api/services/hl/test_signals.py`
- `tests/unit/dashboard_api/services/hl/test_candles.py`
- `tests/unit/dashboard_api/services/hl/test_order_book.py`
- `tests/unit/dashboard_api/services/hl/test_fills.py`
- `tests/unit/dashboard_api/services/hl/test_system_status.py`
- `tests/unit/dashboard_api/services/hl/test_terminal.py`
- `tests/unit/dashboard_api/services/hl/test_manual_orders.py`
- `tests/unit/dashboard_api/models/test_hl_terminal_models.py` — schema-level: each model parses a valid fixture and rejects an obviously wrong one. Discriminated-union variants for `HLTerminalHint`. Round-trip via `model_dump(by_alias=True)` matches the original wire dict, byte-for-byte field set.

Each service test uses the existing `redis_ops` fixture from `tests/conftest.py` (fakeredis) where Redis I/O is involved — no `_make_redis_ops()` clones.

## Files to modify

- `src/dashboard_api/routes/hyperliquid.py` — replace contents with:
  - Imports for the new services + models.
  - The 12 route handlers, each ≤ 12 LOC, calling into services and returning Pydantic models, with `response_model=` on each decorator. Examples:
    ```
    @router.get("/hl/bootstrap", response_model=HLSnapshotResponse)
    def get_hl_bootstrap(symbol: str | None = Query(default=None)) -> HLSnapshotResponse:
        normalized = ensure_symbol(symbol)
        return build_snapshot(normalized)
    ```
    ```
    @router.post("/hl/orders", response_model=HLOpenOrder)
    def create_hl_order(order: HLOrderRequest) -> HLOpenOrder:
        return get_manual_order_store().add(order)
    ```
  - Delete: `_MANUAL_ORDERS`, `_MANUAL_ORDERS_LOCK`, `_get_redis_ops` (use `dashboard_api.deps.get_redis_ops` directly inside services), `HLOrderRequest` (moved to models), all 35+ underscore helpers.
  - Keep: `from fastapi import APIRouter, HTTPException, Query, Request`, `router = APIRouter()`, the 12 route handlers, and the `GET /hl/stream` SSE handler (still calls `build_snapshot` in its loop — only the import path changes).
  - Target LOC: ~150–200.

- `tests/unit/test_hl_dashboard_api.py` — mechanical re-point of patch strings only. No test logic changes. Mapping:
  - `dashboard_api.routes.hyperliquid._get_redis_ops` → drop (services call `dashboard_api.deps.get_redis_ops` directly; patch that single canonical location, or — preferred — leave the test using `redis_ops` fixture + monkey-patching `dashboard_api.deps.get_redis_ops`).
  - `dashboard_api.routes.hyperliquid._load_symbols` → `dashboard_api.services.hl.config.load_symbols`
  - `dashboard_api.routes.hyperliquid._fetch_remote_order_book` → `dashboard_api.services.hl.order_book.fetch_remote_order_book`
  - `dashboard_api.routes.hyperliquid._fetch_remote_mid` → `dashboard_api.services.hl.order_book.fetch_remote_mid`
  - `dashboard_api.routes.hyperliquid._fetch_remote_candles` → `dashboard_api.services.hl.candles.fetch_remote_candles`
  - `dashboard_api.routes.hyperliquid._get_hl_db` → `dashboard_api.services.hl.fills.get_hl_db` (move the helper, keep the same private semantics)
  - `dashboard_api.routes.hyperliquid.time.time` → `dashboard_api.services.hl.terminal.time.time` (or whichever service calls `time.time()` for `now_ms`). Use `freeze_time` from `freezegun` if available; otherwise stay with `patch(..., time.time)`.
  - Where a single test patches helpers across two new modules, just add a second `patch(...)` line. Avoid consolidating patches into a `setUp` — keep the diff small.

- `src/dashboard_api/deps.py` — no changes required for this brief. (Issue #9 will add `get_manual_order_store` and `get_hl_db` providers; not in scope here.)

- `frontend/types/hyperliquid.ts`, `frontend/api/hyperliquid.ts` — **no changes**. This brief preserves the wire shape exactly.

## New interfaces

Services (all callable from routes; types use Pydantic models from `models/hl_terminal_models.py`):

```
# services/hl/terminal.py
build_snapshot(symbol: str) → HLSnapshotResponse
top_bar(symbol, feature_snapshot, system_status, signals) → HLTopBarState
event_log(symbol, signals, trades, system_status, manual_orders) → list[HLEventLogEntry]
chart_markers(trades, manual_orders) → list[HLChartMarker]
account(symbol, position, system_status, trades) → HLAccountState
current_position(symbol, mark_price, trades) → HLPositionState | None
terminal_hints(symbol, signals, feature_snapshot, fills_by_symbol) → list[HLTerminalHint]

# services/hl/system_status.py
system_status(ops, feature_snapshot) → HLSystemStatus
is_halted(ops, feature_snapshot) → bool
hl_halt_warning(metrics, feature_snapshot, kill_switch_reason) → str | None
load_monitoring_metrics(ops) → dict[str, str]
derive_risk_utilization(metrics) → float | None

# services/hl/order_book.py
load_order_book(ops, symbol) → HLOrderBook
fetch_remote_order_book(symbol) → dict[str, Any] | None
fetch_remote_mid(symbol) → float | None
load_recent_trades(ops, symbol, limit=20) → list[HLRecentTrade]

# services/hl/candles.py
load_candles(symbol, timeframe, limit, ops=None) → list[HLCandle]
fetch_remote_candles(symbol, timeframe, limit) → list[HLCandle]

# services/hl/fills.py
load_trade_logs(ops, symbol, limit=25) → list[dict[str, Any]]   # raw rows for terminal composition
hl_fills_rows_from_redis(ops) → list[HLFillRow]
merge_hl_fill_rows(redis_rows, sqlite_rows) → list[HLFillRow]
hl_performance_summary_from_rows(rows) → HLFillsSummary
scan_hl_trade_logs(ops, symbol, limit) → list[tuple[str, dict[str, Any]]]
get_hl_db() → DatabaseManager | None

# services/hl/signals.py
latest_feature_snapshot(ops, symbol) → dict[str, Any]
latest_signal(ops, symbol, feature_snapshot) → HLSignalSummary
hl_feed_stale(feature_snapshot, now_ms) → bool
stream_entries(ops, key, count) → list[tuple[str, dict[str, Any]]]

# services/hl/config.py
load_symbols() → list[str]
ensure_symbol(symbol: str | None) → str
load_hl_config_safe() → HLConfig | None

# services/hl/manual_orders.py
class ManualOrderStore:
    list(symbol: str | None = None) → list[HLOpenOrder]
    add(request: HLOrderRequest) → HLOpenOrder
    cancel(order_id: str) → HLOpenOrder

get_manual_order_store() → ManualOrderStore
```

Routes (all 12 — `response_model=` is the new addition; URLs unchanged):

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
GET  /hl/stream                          → StreamingResponse  (SSE; payload is HLSnapshotResponse JSON per tick)
```

## Test plan

- **unit (per-service):** for each new `services/hl/<name>.py`, the matching `tests/unit/dashboard_api/services/hl/test_<name>.py` exercises:
  - happy path: seed fakeredis with realistic hashes/streams, call the service function, assert it returns the right Pydantic model with expected field values.
  - edge case: Redis key missing → function returns `None` / empty list (matches pre-refactor behaviour observed in source).
  - `ManualOrderStore`: covers `add`, `list(symbol=None)`, `list(symbol="BTC")`, `cancel`, `cancel(unknown_id)` raising `ValueError`, and thread-safety smoke (two threads adding + listing).
- **unit (model schemas):** `tests/unit/dashboard_api/models/test_hl_terminal_models.py` — every model parses a valid wire fixture and rejects an invalid one; `HLTerminalHint` discriminated-union variants parse independently and a wrong `kind` fails.
- **integration:** the existing `tests/unit/test_hl_dashboard_api.py` becomes the integration check — it exercises the full route → service → Redis path through the FastAPI test client. After patch-string repoint it should pass unchanged; that confirms the refactor preserved behaviour.
- **regression (manual):** spin up the dev API, hit `/api/hl/bootstrap`, `/api/hl/account`, `/api/hl/fills`, `/api/hl/event-log` against a Redis with seeded HL state, and `diff` the JSON body against a pre-refactor capture in `/tmp/hl-pre.json`. Field set, field order, null vs missing — all identical.
- **lint:** `make lint` (catches the import-cycle risk between `services/hl/terminal.py` ← `services/hl/{order_book,candles,fills,system_status,signals}.py`).

## Do not touch

- `frontend/` — wire shape is preserved exactly; `audit-hl-zod-schemas.md` is the brief that introduces Zod and consumes the new typed surface.
- `src/dashboard_api/routes/{health,trade_log,positions,learner,risk,risk_state,signal,latency,executor_metrics,bot_control,system_logs,market_data,polymarket_markets,docker_status,lifecycle,strategist,metrics}.py` — unrelated. Don't refactor sibling routes.
- `src/agents/` — agent code is untouched. (Audit issue #3 is the executor cross-track fix; issue #4 is `_process_market` decomposition. Both have their own briefs.)
- `tests/conftest.py` — do not modify the shared fixtures.
- `dashboard_api/deps.py` — leave as-is. Adding `Depends(...)` for HL deps is issue #9's scope.
- `src/redis_layer/keys.py` — read-only; HL key helpers already exist.

## Pre-conditions / notes

- The route file currently emits **camelCase** keys (e.g. `oraclePrice`, `markPrice`, `signalAgeSec`). Preserve those exact key names in Pydantic models. Two viable approaches:
  1. Name model fields in camelCase (legal Python; matches existing dict literals 1:1).
  2. Name model fields in snake_case + `Field(alias="signalAgeSec")` + `model_config = ConfigDict(populate_by_name=True, alias_generator=to_camel)`, and use `response_model_by_alias=True` on each route.
  Option (1) is preferred — smaller diff, no alias config required, matches frontend exactly. Document the choice in the model module's docstring.
- The `GET /hl/stream` SSE handler builds a snapshot on each tick and writes `json.dumps(snapshot)` to the stream. After the refactor, change to `snapshot.model_dump_json()` (Pydantic v2). Field order is preserved by Pydantic; the frontend `JSON.parse` doesn't care about key order, but the manual `diff` regression check does — capture both pre- and post-refactor with the same `jq -S` (sorted keys) to make the diff stable.
- `dashboard_api/deps.py::get_redis_ops()` returns `RedisOperations | None`. Services must handle `None` everywhere (same as the current `_get_redis_ops()` callers do). Do not change the `None`-fallback semantics.
- Test patch-paths: there are ~40 sites in `test_hl_dashboard_api.py`. A blunt sed will work for ~80% of them; the remaining ~8 sites use combined patches (one `with patch(...) as a, patch(...) as b:` line) and need manual review. Suggest applying changes file-by-file and running `make test-unit -k test_hl_dashboard_api` after each block.
- This brief deliberately stops short of `Depends(redis_ops)` route-level DI. That refactor is `audit-redis-di-tests.md` (issue #9). Keeping these separate means each brief produces a small, reviewable PR.
- The companion brief `audit-hl-zod-schemas.md` (issue #2) is written against the **current** untyped HL wire shape. Once this brief lands, that brief's schemas can be derived directly from the Pydantic models via a `datamodel-code-generator` step — but that's a future optimization, not in either brief's scope.
- LOC budget for the route file after refactor: aim for ≤ 200. If a route handler exceeds 12 LOC, extract another service function rather than letting the handler grow.
- No new third-party deps. Pydantic v2 is already in `requirements.txt`.
