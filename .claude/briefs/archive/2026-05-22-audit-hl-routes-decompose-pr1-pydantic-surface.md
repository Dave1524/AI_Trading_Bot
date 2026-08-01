# Brief: HL routes decompose — PR1 of 2 — Pydantic surface + `response_model=` + `_safe.py` consolidation

**Spec:** N/A (audit issue #1 — see [Docs/AUDIT-2026-05-19.md](Docs/AUDIT-2026-05-19.md))
**Date:** 2026-05-22
**Sibling:** [audit-hl-routes-decompose-pr2-service-extraction.md](.claude/briefs/audit-hl-routes-decompose-pr2-service-extraction.md) — runs after this one merges.

## Scope

Type the wire surface of `routes/hyperliquid.py` without changing behavior. Every route declares `response_model=`. Existing helper functions stay untouched — handlers wrap their dict returns in `Model.model_validate(...)` at the boundary. PR2 will replace those shims with direct service returns.

This is a strict surface refactor: zero new behavior, zero deletions of helpers, zero changes to the manual-order store or DI wiring.

## Acceptance criteria

- All 12 HL route decorators declare `response_model=` against a Pydantic model from `src/dashboard_api/models/hl_*_models.py`. Zero handlers return a bare `dict[str, Any]`.
- `HLOrderRequest` lives in `src/dashboard_api/models/hl_request_models.py` (not the route file).
- `src/dashboard_api/services/hl/_safe.py` exists and exports `safe_float`, `safe_int`, `safe_json`. Both `routes/hyperliquid.py` and `src/dashboard_api/hl_remote_info.py` import from it (today they each have their own copies — DRY cleanup).
- All 13 existing tests in `tests/unit/test_hl_dashboard_api.py` pass **unchanged**.
- Each new model file has a parallel-tree unit test under `tests/unit/dashboard_api/models/`.
- `make lint` passes; `make test-unit` passes; `make test-hl` passes.
- JSON regression check: pre- and post-PR1 `jq -S`-sorted dumps of all 12 endpoints diff byte-identical.
- Track-boundary rule respected. No new imports from `src/contracts/`. No frontend changes.

## Confirmed current state (verified 2026-05-22)

- [src/dashboard_api/routes/hyperliquid.py](src/dashboard_api/routes/hyperliquid.py) is 1113 LOC. Already uses FastAPI `Depends`-based DI (`get_redis_ops`, `get_hl_symbol_source`, `get_hl_remote_info`, `get_clock_ms` from [src/dashboard_api/deps.py](src/dashboard_api/deps.py)).
- Only `HLOrderRequest` (line 61) is typed as Pydantic; **no handler declares `response_model=`** (verified: 0 occurrences).
- 62 occurrences of `dict[str, Any]` in the file.
- [src/dashboard_api/hl_remote_info.py](src/dashboard_api/hl_remote_info.py) (172 LOC) already exists and owns REST fetches (`fetch_order_book`, `fetch_mid`, `fetch_candles`).
- Both `routes/hyperliquid.py` and `hl_remote_info.py` define their own `_safe_float` / `_safe_int` — duplicated, ripe for consolidation.
- [src/dashboard_api/models/trade_log_models.py](src/dashboard_api/models/trade_log_models.py) (61 LOC) is the reference Pydantic v2 pattern.
- `src/dashboard_api/services/` directory does **not yet exist**. PR1 creates it for `_safe.py` only; PR2 fills it with HL services.

## Files to create

### Model modules (one concept per file)

- `src/dashboard_api/models/hl_request_models.py` — `HLOrderRequest` (moved from route file).
- `src/dashboard_api/models/hl_market_models.py` — `HLCandle`, `HLCandleResponse`, `HLOrderBookLevel`, `HLOrderBook`, `HLRecentTrade`, `HLTopBarState`, `HLMarketSnapshot`.
- `src/dashboard_api/models/hl_account_models.py` — `HLPositionState`, `HLOpenOrder`, `HLOpenOrdersResponse`, `HLAccountState`, `HLAccountResponse`, `HLFillRow`, `HLFillsResponse`, `HLFillsSummary`.
- `src/dashboard_api/models/hl_terminal_models.py` — `HLSignalSummary` (+ nested `HLSignalMetrics`), `HLEventLogEntry`, `HLEventLogResponse`, `HLChartMarker`, `HLSystemStatus` (+ nested `HLCircuitBreaker`, `HLSystemMetrics`), `HLStatusResponse`, `HLMetaResponse`, `HLSnapshotResponse`, plus `HLTerminalHint` discriminated union (`Annotated[Union[...], Field(discriminator="kind")]`) over `HLTerminalHintFillsOnOtherSymbols`, `HLTerminalHintStaleSignal`, `HLTerminalHintStaleFeatures`.

Field-naming: **camelCase identifiers** (legal Python, matches existing wire shape 1:1; no alias config required). Document the choice in each file's top docstring.

### Shared helpers

- `src/dashboard_api/services/__init__.py` — empty marker.
- `src/dashboard_api/services/hl/__init__.py` — empty marker.
- `src/dashboard_api/services/hl/_safe.py` — `safe_float(value: Any) → float | None`, `safe_int(value: Any) → int | None`, `safe_json(raw: str | None) → dict[str, Any]`. Lifted verbatim from `routes/hyperliquid.py:71–97`; strip the leading underscore on the function names.

### Tests (parallel `tests/unit/` tree, per repo convention — documented intentional deviation from the jbuitenhuis plugin's co-located default, see CLAUDE.md)

- `tests/unit/dashboard_api/models/test_hl_request_models.py`
- `tests/unit/dashboard_api/models/test_hl_market_models.py`
- `tests/unit/dashboard_api/models/test_hl_account_models.py`
- `tests/unit/dashboard_api/models/test_hl_terminal_models.py`
- `tests/unit/dashboard_api/services/hl/test_safe.py`

Each model test exercises: parse a valid wire fixture, reject an invalid one, round-trip via `model_dump()` reproduces the original dict. The `HLTerminalHint` test covers all three discriminated-union variants plus rejection of an unknown `kind`.

## Files to modify

### `src/dashboard_api/routes/hyperliquid.py`

1. Delete the local `class HLOrderRequest(BaseModel)` (lines 61–68). Import from `dashboard_api.models.hl_request_models`.
2. Delete local `_safe_float`, `_safe_int`, `_safe_json` (lines 71–97). Import from `dashboard_api.services.hl._safe` as `safe_float`, `safe_int`, `safe_json`. Update all call sites.
3. Add `response_model=` to all 12 route decorators. For each handler, wrap the existing dict return in `<Model>.model_validate(...)` at the `return` boundary. Helpers like `_build_snapshot`, `_load_candles`, `_manual_orders`, etc. stay **untouched** — PR2 extracts them.

Worked example:
```python
@router.get("/hl/bootstrap", response_model=HLSnapshotResponse)
def get_hl_bootstrap(
    symbol: str | None = Query(default=None),
    ops: RedisOperations | None = Depends(get_redis_ops),
    symbols: list[str] = Depends(get_hl_symbol_source),
    remote: HLRemoteInfo = Depends(get_hl_remote_info),
    now_ms: int = Depends(get_clock_ms),
) -> HLSnapshotResponse:
    snapshot = _build_snapshot(_ensure_symbol(symbol, symbols), ops, symbols, remote, now_ms)
    return HLSnapshotResponse.model_validate(snapshot)
```

SSE handler (`/hl/stream`) switches `json.dumps(snapshot)` → `HLSnapshotResponse.model_validate(snapshot).model_dump_json()`.

Manual order endpoints (`POST /hl/orders`, `POST /hl/orders/{order_id}/cancel`) keep returning the existing `order_record` dict, wrapped in `HLOpenOrder.model_validate(...)`. Handler bodies otherwise unchanged.

### `src/dashboard_api/hl_remote_info.py`

Replace local `_safe_float` (line 28) and `_safe_int` (line 37) with imports from `dashboard_api.services.hl._safe`. Update internal call sites. Pure DRY cleanup; behavior unchanged.

### `tests/unit/test_hl_dashboard_api.py`

**No changes.** The test file already uses `app.dependency_overrides` for everything and has one `monkeypatch` for `_get_hl_db` — none of which move in PR1. All 13 tests must pass unchanged.

### Frontend

**No changes.** Wire shape preserved exactly.

## New interfaces

```
# models/hl_request_models.py
class HLOrderRequest(BaseModel): ...

# models/hl_market_models.py
class HLCandle(BaseModel): ...
class HLCandleResponse(BaseModel): ...
class HLOrderBookLevel(BaseModel): ...
class HLOrderBook(BaseModel): ...
class HLRecentTrade(BaseModel): ...
class HLTopBarState(BaseModel): ...
class HLMarketSnapshot(BaseModel): ...

# models/hl_account_models.py
class HLPositionState(BaseModel): ...
class HLOpenOrder(BaseModel): ...
class HLOpenOrdersResponse(BaseModel): ...
class HLAccountState(BaseModel): ...
class HLAccountResponse(BaseModel): ...
class HLFillRow(BaseModel): ...
class HLFillsResponse(BaseModel): ...
class HLFillsSummary(BaseModel): ...

# models/hl_terminal_models.py
class HLSignalMetrics(BaseModel): ...
class HLSignalSummary(BaseModel): ...
class HLEventLogEntry(BaseModel): ...
class HLEventLogResponse(BaseModel): ...
class HLChartMarker(BaseModel): ...
class HLCircuitBreaker(BaseModel): ...
class HLSystemMetrics(BaseModel): ...
class HLSystemStatus(BaseModel): ...
class HLStatusResponse(BaseModel): ...
class HLMetaResponse(BaseModel): ...
class HLSnapshotResponse(BaseModel): ...

class HLTerminalHintFillsOnOtherSymbols(BaseModel): ...
class HLTerminalHintStaleSignal(BaseModel): ...
class HLTerminalHintStaleFeatures(BaseModel): ...
HLTerminalHint = Annotated[Union[<three above>], Field(discriminator="kind")]

# services/hl/_safe.py
safe_float(value: Any) → float | None
safe_int(value: Any) → int | None
safe_json(raw: str | None) → dict[str, Any]
```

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

- **Unit (per model):** each Pydantic class parses a valid wire fixture (captured from `curl /api/hl/<endpoint> | jq` on master, or hand-built from the helper's known output shape) and rejects an invalid one. Round-trip via `model_dump()` reproduces the original dict — proves the response_model wrapper preserves the wire shape.
- **Unit (`_safe.py`):** `safe_float("3.14") == 3.14`, `safe_float("") is None`, `safe_float(None) is None`, `safe_int("3.14") == 3`, `safe_json("not json") == {}`, `safe_json(None) == {}`. Trivial coverage, locks the contract.
- **Unit (discriminated union):** each of the three `HLTerminalHint` variants parses on its own; mixing variants is rejected; an unknown `kind` is rejected.
- **Integration:** existing [tests/unit/test_hl_dashboard_api.py](tests/unit/test_hl_dashboard_api.py) — all 13 tests pass unchanged. If any test fails, the model schema disagrees with the observed wire shape — fix the model, not the test.
- **Regression (manual):** capture pre-refactor JSON for each of the 12 endpoints (`curl … | jq -S > /tmp/hl-pre/<endpoint>.json`) from `master`, then again on the PR1 branch (`/tmp/hl-post/<endpoint>.json`). `diff -r /tmp/hl-pre /tmp/hl-post` must produce zero output.
- **Lint:** `make lint`.

## Order of work within PR1

1. `services/hl/_safe.py` + its test. Verify it stands alone.
2. Update `hl_remote_info.py` and `routes/hyperliquid.py` to import from `_safe.py`. Run `make test-unit` — all green.
3. `models/hl_request_models.py` + `HLOrderRequest` move + its test. Update import in route file.
4. `models/hl_market_models.py` + its test.
5. `models/hl_account_models.py` + its test.
6. `models/hl_terminal_models.py` + its test (including discriminated-union coverage).
7. Capture pre-refactor JSON for the 12 endpoints (`/tmp/hl-pre/`).
8. Add `response_model=` + `Model.model_validate(...)` wrappers to all 12 routes. SSE handler: switch to `model_dump_json()`.
9. Capture post-refactor JSON; `diff -r`.
10. `make lint`, `make test-unit`, `make test-hl`.

## Do not touch

- `frontend/` — wire shape preserved.
- Other route files in `src/dashboard_api/routes/`.
- `src/agents/`.
- `tests/conftest.py`.
- `src/redis_layer/keys.py`.
- `src/dashboard_api/routes/hyperliquid.py` helpers (the ~30 `_load_*`, `_build_snapshot`, etc.) — stay untouched in PR1. PR2 extracts them.
- `src/dashboard_api/deps.py` — PR2 adds `get_hl_db` + `get_manual_order_store`. PR1 changes nothing.
- The module-global `_MANUAL_ORDERS` dict + `_MANUAL_ORDERS_LOCK` — PR2 replaces with `ManualOrderStore`.

## Pre-conditions / notes

- camelCase identifiers in Pydantic models match the existing wire shape; no alias config required. Document in each model file's docstring.
- The SSE handler change is the only behavioral edge: `json.dumps(snapshot)` → `HLSnapshotResponse.model_validate(snapshot).model_dump_json()`. Field order preserved by Pydantic; capture pre/post with `jq -S` for stable diff.
- `make test-hl` should pass after step 8. If it doesn't, a model field name or type disagrees with the observed wire — fix the model.
- No new third-party deps. Pydantic v2 already in `requirements.txt`.
- After PR1 lands, `/openapi.json` becomes a real contract — [audit-hl-zod-schemas.md](.claude/briefs/audit-hl-zod-schemas.md) can derive `frontend/types/hyperliquid.ts` via `datamodel-code-generator`.
