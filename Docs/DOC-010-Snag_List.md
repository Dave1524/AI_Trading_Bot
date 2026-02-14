# PolyScalper AI — Snag List

Tracks outstanding items, tech debt, and deviations across all specs. Review at the start of each session.

## Open

| # | Severity | Spec | Item | Notes |
|---|----------|------|------|-------|
| 1 | Low | SPEC-000 | `src/redis/` renamed to `src/redis_layer/` to avoid pip collision | Works but unconventional; revisit if we add a top-level package wrapper |
| 2 | Low | SPEC-000 | `redis_layer/operations.py` coverage at 57% | Error-handling branches untested; needs fakeredis error injection |
| 3 | Low | SPEC-000 | `redis_layer/client.py` coverage at 67% | `connect()`, `reconnect()` use real Redis; need mock or integration test |
| 4 | Low | SPEC-000 | `agents/base.py` coverage at 79% | `_run_loop()`, `_wait_for_redis()`, signal handlers partially uncovered |
| 5 | Info | SPEC-000 | `utils/logging.py` agent_name record factory not fully tested | Edge case; low priority |
| 6 | Low | SPEC-001 | Polymarket Gamma API `condition_ids` param format unverified | When `market_ids` config used, `/markets` called with array; verify against real API |
| 7 | Low | SPEC-001 | E2E with real Gamma API + Binance WebSocket deferred | Plan listed as optional; integration tests use mocks only |

## Resolved

| # | Spec | Item | Resolution | Date |
|---|------|------|------------|------|
