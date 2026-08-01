# Brief: Audit — Deduplicate Redis test fixtures and seeding helpers
**Spec:** N/A (audit issue #11)  **Date:** 2026-05-20

## Acceptance criteria
- Zero local Redis-operations helper definitions (`_make_redis_ops`, `make_redis_ops`, `_make_ops`, `_make_redis_and_ops`) in `tests/unit/`. All tests obtain Redis through the existing `redis_ops` / `redis_client` / `fake_redis_server` fixtures in `tests/conftest.py`.
- Shared HL event factories (`make_candle`, `make_l2book`/`make_book`, `make_oi`) extracted to a single co-located helper module and re-used by both `test_hl_features.py` and `test_hl_simulator.py`.
- Shared trade-log factory (`_make_log` / `_make_logs` / `_make_trade_log`) extracted to a single co-located helper module and re-used wherever a `TradeLog` is built in tests.
- `make test-unit` passes (same or higher count, no regressions).
- `make lint` clean.
- Grep gate: `grep -rnE "^def (_make_redis_ops|make_redis_ops|_make_ops|_make_redis_and_ops)" tests/unit/` returns empty.

## Confirmed current state (verified, 2026-05-20)
- `tests/conftest.py` already exposes:
  - `fake_redis_server` — `fakeredis.FakeServer()` (session-scoped reusable).
  - `fake_redis` — `FakeRedis(server=fake_redis_server, decode_responses=True)`.
  - `redis_client` — `RedisClient` wrapping the fake server.
  - `redis_ops` — `RedisOperations(redis_client)`.
- 14 test files re-implement the same `RedisClient + fakeredis + RedisOperations` triple:
  1. `tests/unit/test_hl_clock.py:20` `_make_redis_ops`
  2. `tests/unit/test_hl_agent.py:30` `_make_redis_ops`
  3. `tests/unit/test_hl_dashboard_api.py:18` `_make_ops(server)`
  4. `tests/unit/test_hl_features.py:52` `make_redis_ops`
  5. `tests/unit/test_hl_fills_repo.py:52` `_make_redis_ops`
  6. `tests/unit/test_hl_monitoring_alerts.py:26` `_make_redis_ops`
  7. `tests/unit/test_hl_monitoring_health.py:18` `_make_redis_ops`
  8. `tests/unit/test_hl_strategies.py:71` `make_redis_ops`
  9. `tests/unit/test_hl_stream_writer.py:22` `_make_redis_ops`
  10. `tests/unit/test_min_ticket_floor.py:25` `_make_redis_and_ops(server)`
  11. `tests/unit/test_observability_endpoints.py:21` `_make_ops(fake_server)`
  12. `tests/unit/test_pending_trade_log.py:25` `_make_redis_and_ops(server)`
  13. `tests/unit/test_smoke_test_mode.py:28` `_make_redis_and_ops(server)`
  14. `tests/unit/test_trade_log_reader_scan.py:19` `_make_redis_ops(fake_server)`
- Two distinct HL event factories exist in two files: `make_candle` / `make_l2book` (`test_hl_features.py:29,277`) and `make_candle` / `make_book` / `make_oi` (`test_hl_simulator.py:15,29,39`). Same domain types, slightly different signatures.
- Trade-log builders: `_make_log` (`test_weight_updater.py:11`), `_make_logs` (`test_enhanced_weight_updater.py:8`), `_make_trade_log` (`test_trade_context.py:29`). Three nearly-identical builders.

## Files to create
- `tests/unit/_helpers/__init__.py` — empty package marker.
- `tests/unit/_helpers/hl_factories.py` — co-located helper module exporting:
  - `make_candle(symbol: str, ts_ms: int, close: float, *, high: float | None = None, low: float | None = None, volume: float = 100.0, trades: int = 10, timeframe: Timeframe = Timeframe.M1) -> Candle`
  - `make_l2book(symbol: str, ts_ms: int, *, asks: list[list[float]], bids: list[list[float]]) -> L2Book` (alias `make_book = make_l2book` for the simulator's older name during transition; both call the same impl).
  - `make_oi(symbol: str, ts_ms: int, *, funding_rate: float, mark_px: float, oracle_px: float, open_interest: float = 1_000.0) -> OI`
  - Signatures must be a superset of all current call sites (verified by reading both source files in full).
- `tests/unit/_helpers/trade_log_factories.py` — co-located helper module exporting:
  - `make_trade_log(*, outcome: TradeOutcome = TradeOutcome.WIN, ts: float = 1_700_000_000.0, **overrides) -> TradeLog`
  - `make_trade_logs(n_wins: int, n_losses: int, *, base_ts: float = 1_700_000_000.0) -> list[TradeLog]` — returns alternating wins/losses (or all wins followed by all losses; pick whichever matches the existing `_make_logs` semantics — confirm by reading `tests/unit/test_enhanced_weight_updater.py:8` first).

## Files to modify
- `tests/conftest.py` — already provides `redis_ops`, no changes expected. If any of the 14 helpers had a slight quirk that the fixture cannot replicate (e.g. binding to a caller-supplied server instance), the implementer should:
  - Use the existing `fake_redis_server` fixture which is session-scoped and naturally shared between `redis_client` and any other fixture asking for the same server in the same test.
  - If a test legitimately needs two independent fake servers in the same test, add a small `make_redis_ops_for(server)` helper to `tests/conftest.py` (NOT in individual test files) and document it. Default expectation: nobody needs this; flag any exception in the PR description.
- For each of the 14 listed files: delete the local helper definition and replace every call site with the `redis_ops` (or `redis_client`) fixture parameter on the test function. For tests inside classes, add the fixture via method arg.
  - Example transformation (`test_hl_strategies.py`):
    ```
    # before
    def test_trend_true(self):
        redis_ops = make_redis_ops()
        ...
    # after
    def test_trend_true(self, redis_ops):
        ...
    ```
- `tests/unit/test_hl_features.py` and `tests/unit/test_hl_simulator.py` — replace local `make_candle` / `make_l2book` / `make_book` / `make_oi` with imports from `tests.unit._helpers.hl_factories`.
- `tests/unit/test_weight_updater.py`, `tests/unit/test_enhanced_weight_updater.py`, `tests/unit/test_trade_context.py` — replace local trade-log builders with imports from `tests.unit._helpers.trade_log_factories`.

## New interfaces
- `tests.unit._helpers.hl_factories.make_candle(...) -> Candle`
- `tests.unit._helpers.hl_factories.make_l2book(...) -> L2Book` (with `make_book` alias for transition only — drop the alias in the same PR if it stays unused)
- `tests.unit._helpers.hl_factories.make_oi(...) -> OI`
- `tests.unit._helpers.trade_log_factories.make_trade_log(...) -> TradeLog`
- `tests.unit._helpers.trade_log_factories.make_trade_logs(n_wins, n_losses, ...) -> list[TradeLog]`

## Test plan
- `make test-unit` — must pass.
- `make test-hl` — must pass.
- `make test` — must pass.
- `make lint` — must pass.
- Grep gate: `grep -rnE "^def (_make_redis_ops|make_redis_ops|_make_ops|_make_redis_and_ops)" tests/unit/` returns empty.
- Grep gate: `grep -rn "^def make_candle\|^def make_l2book\|^def make_book\|^def make_oi" tests/unit/*.py | grep -v _helpers/` returns empty.
- Verify no test was silently dropped: `pytest --collect-only -q tests/unit/ | tail -1` should report the same or higher test count as before the change. Capture the baseline before refactoring.

## Do not touch
- `src/` — no source code changes.
- `tests/conftest.py` fixtures — leave existing `fake_redis_server`, `fake_redis`, `redis_client`, `redis_ops` signatures as-is. Only add a helper if a legitimate dual-server case forces it (none expected).
- `tests/integration/` — out of scope (audit issue is `tests/unit/` only).
- Helper files for unrelated patterns (`_make_executor`, `_make_minimal_agent`, `_make_agent`, `_make_cb`, `_make_signal`, `_make_mode_c_agent`, `_seed_executor_market`, `_seed_base_executor_inputs`, `_seed_hl_data`, `_seed_trades`) — these are coupled to specific test scenarios and not duplicated in the same shape across files. Leave them. The audit criterion is "shared seeding helpers extracted to a single location"; only the three duplicated trade-log builders and the HL event factories qualify.

## Pre-conditions / notes
- `tests/unit/_helpers/` (with leading underscore) signals "test-only helper, not a test module" — pytest's default `python_files = test_*.py` collector skips it, so the helpers will not be picked up as tests. No `conftest.py` needed inside the helpers directory.
- The existing CLAUDE.md note "Backend tests live in `tests/unit/` parallel tree (deviation from plugin's co-located default — intentional, do not migrate)" applies to **source code** test placement, not internal helper modules. Placing helpers under `tests/unit/_helpers/` keeps them co-located with their consumers and respects the project's existing structure.
- Test-only brief — exempt from full SOLID audit. The intent is reduction of duplication, not architectural redesign.
- Single atomic commit — title: `refactor(tests): replace 14 local Redis-ops helpers with conftest fixture; extract HL + TradeLog factories`.
