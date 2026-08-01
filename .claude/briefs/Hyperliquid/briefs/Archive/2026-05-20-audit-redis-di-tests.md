# Brief: Audit — FastAPI Redis (and adjacent) dependency injection for HL dashboard routes
**Spec:** N/A (audit issue #9)  **Date:** 2026-05-20

## Acceptance criteria
- Every HL dashboard route handler in `src/dashboard_api/routes/hyperliquid.py` receives `RedisOperations` via `Depends(get_redis_ops)` (same pattern as `routes/lifecycle.py`, `routes/risk.py`, `routes/executor_metrics.py`, `routes/strategist.py`).
- The private `_get_redis_ops()` shim in `hyperliquid.py` is removed; nothing in the module references the module-global `get_redis_ops` directly.
- `tests/unit/test_hl_dashboard_api.py` injects fakeredis via `app.dependency_overrides[get_redis_ops] = lambda: fake_ops`.
- `tests/unit/test_hl_dashboard_api.py` contains **zero** `@patch` / `mock.patch` / `with patch(...)` calls. (Other boundaries currently mocked — `_load_symbols`, `_fetch_remote_order_book`, `_fetch_remote_mid`, `_fetch_remote_candles`, `time.time` — must also be reachable via `dependency_overrides`.)
- `make test-unit` passes.
- `make lint` clean.

## Confirmed current state (verified, 2026-05-20)
- `src/dashboard_api/deps.py` already exports `get_redis_ops() -> RedisOperations | None`. Four other route modules use it via `Depends`:
  - `routes/lifecycle.py:14`, `routes/risk.py:24`, `routes/executor_metrics.py:28`, `routes/strategist.py:33`.
- `src/dashboard_api/routes/hyperliquid.py`:
  - Line 29 imports `get_redis_ops` but does NOT pass it through `Depends`.
  - Line 96–97 wraps it as a private `_get_redis_ops()` (so tests can patch the local symbol).
  - Lines 172, 967, 1120, 1159, 1179 reach into Redis directly via `_get_redis_ops()` inside `_build_snapshot`, `get_hl_meta`, `get_hl_fills`, etc.
  - Internal helpers (`_stream_entries`, `_latest_feature_snapshot`, `_load_candles`, `_load_order_book`, `_latest_signal`, `_load_recent_trades`, `_hl_fills_rows_from_redis`, `_scan_hl_trade_logs`, `_load_trade_logs`, `_load_monitoring_metrics`, `_is_halted`, `_system_status`) already accept `ops: RedisOperations | None` as a positional arg — they are ready for DI; only the route entry points and `_build_snapshot` need to thread the ops through.
- `tests/unit/test_hl_dashboard_api.py` has 42 occurrences of `patch(...)` patching one of five symbols: `_get_redis_ops`, `_load_symbols`, `_fetch_remote_order_book`, `_fetch_remote_mid`, `_fetch_remote_candles`, `time.time`.
- The dashboard `app` is exported by `src/dashboard_api/main.py` (imported by the test as `from dashboard_api.main import app`). FastAPI's `dependency_overrides` mechanism is available on the app instance.

## Files to modify
- `src/dashboard_api/deps.py` — add three new dependency providers (small, no business logic):
  - `get_hl_symbol_source() -> list[str]` — returns the symbol list (currently produced by `_load_symbols()` in `hyperliquid.py`; move the implementation here unchanged).
  - `get_hl_remote_info() -> HLRemoteInfo` — small object with three methods (`fetch_order_book(symbol) -> dict | None`, `fetch_mid(symbol) -> float | None`, `fetch_candles(symbol, timeframe, limit) -> list[dict]`). The concrete class wraps the current `_fetch_remote_*` helpers. Implementation can live in `deps.py` (one class, ~30 LOC) or in a new file `src/dashboard_api/hl_remote_info.py` (preferred — keeps `deps.py` thin). Pick the file that satisfies "one concept per file" per the coding standards.
  - `get_clock_ms() -> int` — returns `int(time.time() * 1000)`. Trivial, but injecting it lets tests freeze time without `patch("...time.time")`.
- `src/dashboard_api/routes/hyperliquid.py` — refactor:
  - Delete `_get_redis_ops` (line 96–97).
  - Update every `@router.get/post(...)` handler to declare its dependencies via `Depends`:
    ```python
    @router.get("/hl/bootstrap")
    def get_hl_bootstrap(
        symbol: str | None = Query(default=None),
        ops: RedisOperations | None = Depends(get_redis_ops),
        symbols: list[str] = Depends(get_hl_symbol_source),
        remote: HLRemoteInfo = Depends(get_hl_remote_info),
        now_ms: int = Depends(get_clock_ms),
    ) -> dict[str, Any]: ...
    ```
  - Refactor `_build_snapshot(symbol)` → `_build_snapshot(symbol, ops, symbols, remote, now_ms)` and thread these into the existing helpers that already accept `ops`.
  - Replace direct calls `_load_symbols()` → use injected `symbols` list.
  - Replace `_fetch_remote_*` → use `remote.fetch_*(...)`.
  - Replace `time.time()` (every site that participates in staleness logic) → `now_ms / 1000` or the helper accepts `now_ms`.
  - `_load_symbols` and the `_fetch_remote_*` private helpers can be removed once their callers are migrated, OR kept as the implementation backing the new `HLRemoteInfo` class. Either is fine; pick whichever leaves fewer dead lines.
- `tests/unit/test_hl_dashboard_api.py` — replace every `patch(...)` block with `dependency_overrides`:
  - At the top of each test (or in a shared helper):
    ```python
    from dashboard_api.deps import (
        get_clock_ms,
        get_hl_remote_info,
        get_hl_symbol_source,
        get_redis_ops,
    )
    from dashboard_api.main import app

    app.dependency_overrides[get_redis_ops] = lambda: ops
    app.dependency_overrides[get_hl_symbol_source] = lambda: ["BTC", "ETH"]
    app.dependency_overrides[get_hl_remote_info] = lambda: FakeHLRemoteInfo(...)
    app.dependency_overrides[get_clock_ms] = lambda: frozen_ms
    try:
        client = TestClient(app)
        ...
    finally:
        app.dependency_overrides.clear()
    ```
  - Add a small `FakeHLRemoteInfo` fixture (in `tests/conftest.py` or a co-located helper) that returns canned responses; default to "no remote data" (`None`/`[]`). Tests that need specific remote fixtures pass an instance with the canned values.
  - A `dependency_overrides` cleanup fixture (autouse, scope=function) is the cleanest way to avoid bleed between tests:
    ```python
    @pytest.fixture(autouse=True)
    def _clear_overrides():
        yield
        app.dependency_overrides.clear()
    ```
  - Remove all `from unittest.mock import patch` and `with patch(...)` usages from this file.

## Files to create (optional, prefer if it keeps `deps.py` thin)
- `src/dashboard_api/hl_remote_info.py` — `class HLRemoteInfo` with `fetch_order_book`, `fetch_mid`, `fetch_candles`. Methods own the existing `requests.get` logic currently inlined in the `_fetch_remote_*` helpers.

## New interfaces
- `get_hl_symbol_source() -> list[str]` (FastAPI dependency).
- `get_hl_remote_info() -> HLRemoteInfo` (FastAPI dependency).
- `get_clock_ms() -> int` (FastAPI dependency).
- `class HLRemoteInfo` with `fetch_order_book(symbol: str) -> dict | None`, `fetch_mid(symbol: str) -> float | None`, `fetch_candles(symbol: str, timeframe: str, limit: int) -> list[dict]`.
- Route handler signatures gain four `Depends(...)` parameters each.

## Test plan
- `make test-unit` — must pass. `tests/unit/test_hl_dashboard_api.py` is the primary target; every test must continue to assert the same response shape.
- `make lint` clean.
- Grep gate: `grep -nE "(@patch|patch\(|mock\.patch)" tests/unit/test_hl_dashboard_api.py` returns empty.
- Grep gate: `grep -n "_get_redis_ops" src/dashboard_api/routes/hyperliquid.py` returns empty.
- Smoke: `python -c "from fastapi.testclient import TestClient; from dashboard_api.main import app; print(TestClient(app).get('/api/hl/status').status_code)"` — must not 500.

## Do not touch
- Other route modules (lifecycle, risk, executor_metrics, strategist) — they already follow the DI pattern; no edits needed.
- `src/redis_layer/*` — Redis client/operations unchanged.
- Polymarket tests / routes — out of scope; the audit issue is scoped to `test_hl_dashboard_api.py` + its routes.
- The integration test suite — out of scope.

## Pre-conditions / notes
- FastAPI `dependency_overrides` is the documented way to inject fakes; it composes with `Depends(...)`. The same pattern is already used implicitly elsewhere in the test suite when tests call route modules that follow the `Depends` convention. This brief brings the HL routes in line with the existing pattern.
- The `get_redis_ops()` provider returns `RedisOperations | None` (None when Redis is down). Tests overriding it must return a concrete `RedisOperations` instance — the `redis_ops` fixture in `tests/conftest.py` is exactly that.
- If brief `audit-redis-fixture-dedup` lands first, the test can use the existing `redis_ops` fixture directly:
  ```python
  def test_hl_bootstrap(redis_ops):
      _seed_hl_data(redis_ops)
      app.dependency_overrides[get_redis_ops] = lambda: redis_ops
      ...
  ```
  Both briefs are compatible; whichever lands first, the other should rebase.
- Single atomic commit — title: `refactor(api): inject Redis + symbol/remote/clock deps into HL routes; drop @patch from tests`.
