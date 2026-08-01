# Brief: PR-O — SMOKE_TEST=1 End-to-End + /api/debug/trades Endpoint
**Spec:** N/A (forensic remediation)  **Date:** 2026-03-02

## Background

Even after PR-N fixes visibility, confirming the write path works requires a live run
with real Polymarket data and a 5-minute cycle. We need a deterministic short-circuit:
`SMOKE_TEST=1` forces ONE synthetic trade through the **exact same write functions**
(`write_trade_log_to_redis`, `write_trade_log_to_sqlite`) used by real trades,
bypassing market discovery, signal computation, risk evaluation, and CLOB.

Additionally, `GET /api/trade-log` falls back to Redis only when SQLite returns zero rows —
but there is no endpoint that returns recent Redis-only entries unconditionally for debugging.
`GET /api/debug/trades` fills that gap.

This PR does NOT alter any real-trade codepath when `SMOKE_TEST` is absent.

---

## Acceptance criteria

AC-O-01: When `SMOKE_TEST=1` is set and `AGENT=executor`, the executor runs ONE synthetic
  trade per process start (not per cycle), logs:
  ```
  event=smoke_test_start
  event=smoke_test_redis_ok  trade_id=smoke_test_market:NNNNN
  event=smoke_test_sqlite_ok trade_id=smoke_test_market:NNNNN   (if storage_db present)
  event=smoke_test_complete
  ```
  then continues its normal run loop.

AC-O-02: The synthetic trade log entry written to Redis has these fields:
  - `market_id = "smoke_test_market"`
  - `direction = "YES"`
  - `outcome = "win"`
  - `is_smoke_test = "true"` (extra field appended to the hash; not in TradeLog contract)
  - `setup_id = "smoke_test"`
  Key pattern: `trade:log:smoke_test_market:NNNNN`

AC-O-03: The synthetic trade is written to SQLite when `storage.enabled=true` using the
  existing `write_trade_log_to_sqlite()` function. The `trades` table row has
  `setup_id = "smoke_test"` and `simulated = 1`.

AC-O-04: `GET /api/debug/trades` returns a JSON object:
  ```json
  { "count": N, "source": "redis", "trades": [ { "trade_id": \"...\", ... }, ... ] }
  ```
  - Returns last 20 entries from `trade:log:*` Redis keys sorted by timestamp descending.
  - Does NOT touch SQLite.
  - Works even when `GET /api/trade-log` returns `{\"count\": 0}` due to SQLite being empty.

AC-O-05: `GET /api/debug/trades` returns the smoke-test entry within 5 seconds of
  `SMOKE_TEST=1` executor startup. Proof:
  ```bash
  SMOKE_TEST=1 AGENT=executor python scripts/run_agent.py &
  sleep 3
  curl -s http://localhost:8000/api/debug/trades | python3 -m json.tool
  # "count" >= 1, "trades[0].setup_id" == "smoke_test"
  ```

AC-O-06: When `SMOKE_TEST` is absent or `!= "1"`, the executor behaves identically to
  before this PR. Unit tests must confirm no new code path is taken in normal mode.

AC-O-07: `make test` passes.

---

## Files to modify

- `src/agents/executor_agent.py`
  - Add `_run_smoke_test()` private method
  - Call it ONCE from `_initialize()` when `os.environ.get("SMOKE_TEST") == "1"`
  - Import `os` (already likely imported), `build_trade_log`, `write_trade_log_to_redis`,
    `write_trade_log_to_sqlite` (both already imported)
- `src/dashboard_api/routes/trade_log.py`
  - Add `GET /debug/trades` route (no auth, no SQLite)
  - Add import for `redis_layer.keys.trade_log as trade_log_key`

## Files to create

- `tests/unit/test_smoke_test_mode.py` — unit tests for AC-O-01 through AC-O-06
- `tests/integration/test_smoke_test_api.py` — integration test: smoke run → API returns entry

---

## New interfaces

### src/agents/executor_agent.py
```python
def _run_smoke_test(self) -> None:
    \"\"\"Write one synthetic trade log entry through the real write path.

    Called once from _initialize() when SMOKE_TEST=1.
    Does NOT place an order, open a position, or alter any metrics.
    Sets is_smoke_test=true extra field in the Redis hash.
    \"\"\"
```

Smoke entry parameters (all hardcoded inside the method):
```python
market_id   = \"smoke_test_market\"
trade_id    = f\"smoke_test_market:{int(time.time() * 1000)}\"
direction   = \"YES\"
size        = 1.0        # $1 nominal
outcome     = TradeOutcome.WIN
pnl_pct     = 0.01       # 1% synthetic win
setup_id    = \"smoke_test\"
exit_code   = ExitReasonCode.FILLED_TP
order_intent = OrderIntent.MAKER_LIMIT
expected_cost_bps = 10.0
realized_cost_bps = 10.0
gas_usd     = 0.0
llm_usd     = 0.0
market_slug = \"smoke-test\"
```

After building the `TradeLog` with `build_trade_log()`, write the extra field:
```python
extra = log.to_redis_hash()
extra[\"is_smoke_test\"] = \"true\"
self.redis_ops.hash_set(f\"trade:log:{trade_id}\", extra)
```

### src/dashboard_api/routes/trade_log.py
```python
@router.get(\"/debug/trades\")
def get_debug_trades(limit: int = Query(default=20, ge=1, le=100)) -> dict[str, Any]:
    \"\"\"Return last N trade log entries from Redis only — no SQLite.

    Use for smoke-test verification and debugging when SQLite is unavailable.
    Returns:  {\"count\": N, \"source\": \"redis\", \"trades\": [...]}
    Each trade dict is the raw Redis hash (string values) plus \"trade_id\".
    \"\"\"
```

Implementation detail: scan `trade:log:*` with `ops.keys_scan(...)`, fetch each hash with
`ops.hash_get(key)`, sort by `timestamp_placed` descending, return top `limit`.

---

## Test plan

### tests/unit/test_smoke_test_mode.py
Use `fakeredis`, minimal `GlobalConfig` with `storage.enabled=false` (SQLite off) and then
`storage.enabled=true` (SQLite path = tmp file).

```
test_smoke_writes_redis_entry
  - set os.environ[\"SMOKE_TEST\"] = \"1\"
  - construct ExecutorAgent(config, redis_client, storage_db=None)
    (which calls _initialize() which calls _run_smoke_test())
  - ops.hash_get(\"trade:log:smoke_test_market:*\") returns a non-empty hash
  - assert hash[\"market_id\"] == \"smoke_test_market\"
  - assert hash[\"is_smoke_test\"] == \"true\"

test_smoke_writes_sqlite_when_storage_enabled
  - use tmp_path for sqlite_path
  - storage_db = DatabaseManager(tmp_path/\"smoke.db\"); storage_db.initialize()
  - construct ExecutorAgent(config, redis_client, storage_db=storage_db) with SMOKE_TEST=1
  - query: SELECT count(*) FROM trades WHERE setup_id='smoke_test'
  - assert count == 1

test_smoke_does_not_run_in_normal_mode
  - unset SMOKE_TEST from os.environ (or set to \"0\")
  - construct ExecutorAgent, check no trade:log:smoke* keys in redis

test_smoke_does_not_affect_run_cycle
  - SMOKE_TEST=1, call run_cycle() manually
  - assert no ADDITIONAL smoke entries written (only the one from _initialize)
  - assert no real-market orders attempted from smoke path
```

### tests/integration/test_smoke_test_api.py
Use `fakeredis` + FastAPI `TestClient`.

```
test_debug_trades_returns_smoke_entry
  - write a trade:log:smoke_test_market:123 hash directly to fakeredis
    with is_smoke_test=true, timestamp_placed=time.time()
  - GET /debug/trades
  - assert response.status_code == 200
  - assert response.json()[\"count\"] >= 1
  - assert response.json()[\"trades\"][0][\"is_smoke_test\"] == \"true\"

test_debug_trades_empty_when_no_keys
  - GET /debug/trades with fresh fakeredis
  - assert response.json()[\"count\"] == 0
  - assert response.json()[\"trades\"] == []

test_debug_trades_limit_param
  - write 25 trade:log:* entries
  - GET /debug/trades?limit=5
  - assert len(response.json()[\"trades\"]) <= 5
```

---

## Do not touch

- `src/contracts/` — TradeLog stays as-is; `is_smoke_test` is an extra Redis field only
- `src/executor/trade_log_writer.py` — `write_trade_log_to_redis` / `write_trade_log_to_sqlite`
  used as-is (no changes to the shared write functions)
- `src/executor/fusion.py`, `consumption_rule.py`, `slippage_check.py` — not invoked in smoke path
- `src/risk/` — not invoked in smoke path
- `src/data_pipeline/` — not invoked in smoke path
- `src/agents/ta_agent.py`, `risk_agent.py` — not changed
- `config/defaults.yaml` — no new config fields needed
- `docker-compose.yml` — covered by PR-Q
- Any frontend files — debug banner covered by PR-Q

---

## Implementation order

1. `src/agents/executor_agent.py` — add `_run_smoke_test()` + call from `_initialize()`
2. `tests/unit/test_smoke_test_mode.py` — write & run (TDD)
3. `src/dashboard_api/routes/trade_log.py` — add `GET /debug/trades`
4. `tests/integration/test_smoke_test_api.py`
5. `make test`

---

## Verification commands (post-implementation)

```bash
# Terminal 1: start API
cd /path/to/repo && PYTHONPATH=src python -m dashboard_api.main &

# Terminal 2: run smoke executor once
SMOKE_TEST=1 AGENT=executor PYTHONPATH=src python scripts/run_agent.py 2>&1 | grep smoke
# Expected:
# event=smoke_test_start
# event=smoke_test_redis_ok   trade_id=smoke_test_market:NNNNNNNNNNNNN
# event=smoke_test_sqlite_ok  trade_id=smoke_test_market:NNNNNNNNNNNNN
# event=smoke_test_complete

# Terminal 3: verify API
sleep 3
curl -s http://localhost:8000/api/debug/trades | python3 -m json.tool
# Expected: {\"count\": 1, \"source\": \"redis\", \"trades\": [{..., \"is_smoke_test\": \"true\"}]}

# Confirm normal trade-log also picks it up via Redis fallback
curl -s http://localhost:8000/api/trade-log | python3 -m json.tool | grep '\"count\"'
# Expected: \"count\": 1  (Redis fallback triggered since SQLite is empty)

# Verify Redis key directly
redis-cli keys \"trade:log:smoke*\"
redis-cli hgetall \"trade:log:smoke_test_market:$(redis-cli keys 'trade:log:smoke*' | cut -d: -f4)\"
```

