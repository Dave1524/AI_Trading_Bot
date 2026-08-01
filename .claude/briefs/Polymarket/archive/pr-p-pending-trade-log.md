# Brief: PR-P — Pending/Open Trade Log Entry at Paper Entry + Update on Settlement
**Spec:** N/A (forensic remediation)  **Date:** 2026-03-02

## Background

In paper mode, the trade log (both Redis and SQLite) is only written when a position
SETTLES — which requires at minimum one additional 5-minute cycle after entry. This creates
a 5-10 minute window where a position is genuinely open but completely invisible:
- `redis-cli keys "trade:log:*"` returns nothing
- `GET /api/trade-log` returns count=0
- Frontend shows "no trades"

The paper:position:{market_id} Redis key exists during this window but is not exposed by
the API.

This PR introduces a lightweight `trade:pending:{market_id}` Redis key that is:
- Written at position OPEN (same cycle as `PaperPosition` is created)
- Deleted at position SETTLE (same step that writes `trade:log:{trade_id}`)
- Exposed by a new `GET /api/pending-positions` endpoint
- Included in `GET /api/debug/trades` response (marked `status=open`)

This PR does NOT alter the final `trade:log` write path or the `TradeLog` contract.
"Pending" entries are a separate concern from settled trade logs.

---

## Acceptance criteria

AC-P-01: When executor opens a paper position (line ~365 in executor_agent.py, after
  `self._position_tracker.store(position)`), it immediately writes a Redis hash at
  `trade:pending:{market_id}` with fields:
  ```
  trade_id, market_id, direction, size, entry_odds, entry_time,
  setup_id, order_intent, status="open"
  ```
  TTL = `time_horizon_sec * 3` seconds.

AC-P-02: When executor settles a paper position (`_settle_open_positions()`), AFTER writing
  the final `trade:log:{trade_id}`, it deletes `trade:pending:{market_id}`.

AC-P-03: `GET /api/pending-positions` returns:
  ```json
  {"count": N, "positions": [{"trade_id": "...", "market_id": "...", "status": "open", ...}]}
  ```
  Reading from `trade:pending:*` Redis scan. No SQLite dependency.

AC-P-04: `GET /api/debug/trades` (from PR-O) is extended to also return pending entries
  interleaved, with `status="open"` field. Settled entries from `trade:log:*` get
  `status="closed"`.

AC-P-05: The new `trade:pending:{market_id}` key is listed in `redis_layer/keys.py`
  `KEY_REGISTRY` with type "hash".

AC-P-06: `make test` passes. New tests must verify:
  - pending key written after position open
  - pending key deleted after settlement
  - `GET /api/pending-positions` returns the entry
  - `GET /api/pending-positions` returns empty after settlement

---

## Files to modify

- `src/redis_layer/keys.py`
  - Add `def trade_pending(market_id: str) -> str: return f"trade:pending:{market_id}"`
  - Add to `KEY_REGISTRY`: `"trade:pending:{market_id}": "hash"`

- `src/agents/executor_agent.py`
  - In `_process_market()`: after `self._position_tracker.store(position)` (~line 366),
    write `trade:pending:{market_id}` hash with the fields in AC-P-01
  - In `_settle_open_positions()`: after `write_trade_log_to_redis(...)` succeeds (~line 521),
    delete `trade:pending:{market_id}` via `self.redis_ops.delete(trade_pending(market_id))`

- `src/dashboard_api/routes/trade_log.py`
  - Add `GET /pending-positions` route
  - Extend `GET /debug/trades` to also fetch `trade:pending:*` keys and merge with status field
  - Add import for `trade_pending` from `redis_layer.keys`

## Files to create

- `tests/unit/test_pending_trade_log.py`
- `tests/integration/test_pending_positions_api.py`

---

## New interfaces

### src/redis_layer/keys.py
```python
def trade_pending(market_id: str) -> str:
    """Hash: lightweight pending position snapshot for dashboard visibility.

    Written at paper position open; deleted at settlement.
    Fields: trade_id, market_id, direction, size, entry_odds,
            entry_time, setup_id, order_intent, status='open'
    """
    return f"trade:pending:{market_id}"
```

KEY_REGISTRY addition:
```python
"trade:pending:{market_id}": "hash",
```

### src/dashboard_api/routes/trade_log.py  
```python
@router.get("/pending-positions")
def get_pending_positions() -> dict[str, Any]:
    """Return all currently open paper positions from trade:pending:* Redis keys.

    Use to see what is in-flight before settlement writes to trade:log.
    """
```

### src/agents/executor_agent.py (inline writes, no new function needed)
```python
# After position_tracker.store(position):
from redis_layer.keys import trade_pending
pending_hash = {
    "trade_id": position.trade_id,
    "market_id": position.market_id,
    "direction": position.direction,
    "size": str(position.size),
    "entry_odds": str(position.entry_odds),
    "entry_time": str(position.entry_time),
    "setup_id": position.setup_id,
    "order_intent": position.order_intent,
    "status": "open",
}
self.redis_ops.hash_set(trade_pending(market_id), pending_hash)
self.redis_ops.set_ttl(trade_pending(market_id), position.time_horizon_sec * 3)

# After write_trade_log_to_redis() succeeds in _settle_open_positions():
self.redis_ops.delete(trade_pending(market_id))
```

---

## Test plan

### tests/unit/test_pending_trade_log.py
Use fakeredis + minimal config.

```
test_pending_key_written_when_position_opened
  - construct ExecutorAgent with fakeredis, paper_mode=True
  - mock _clob_adapter.place_order → PlaceResult(success=True)
  - write valid signal:ta, risk:portfolio (approved, max_size_pct=0.003),
    system:data:stale="0", pipeline:active_market_ids=["mkt1"]
  - call run_cycle()
  - assert redis has key "trade:pending:mkt1"
  - assert hash_get("trade:pending:mkt1")["status"] == "open"
  - assert hash_get("trade:pending:mkt1")["direction"] in ("YES", "NO")

test_pending_key_has_ttl
  - same setup as above
  - after run_cycle(), redis.ttl("trade:pending:mkt1") > 0

test_pending_key_deleted_after_settlement
  - pre-populate a PaperPosition in fakeredis (paper:position:mkt1)
  - pre-populate trade:pending:mkt1 with status=open
  - write market odds so settlement can compute current_mid
  - call run_cycle() (settlement fires first, then new market loop)
  - OR call _settle_open_positions() directly
  - assert redis does NOT have "trade:pending:mkt1"
  - assert redis DOES have "trade:log:mkt1:*"

test_no_pending_key_written_when_size_zero
  - write risk:portfolio with max_size_pct=0.0
  - call run_cycle()
  - assert no "trade:pending:*" keys exist
```

### tests/integration/test_pending_positions_api.py
Use fakeredis + FastAPI TestClient.

```
test_pending_positions_returns_entry
  - write trade:pending:mkt1 hash directly to fakeredis
  - GET /pending-positions
  - assert status_code == 200
  - assert response.json()["count"] == 1
  - assert response.json()["positions"][0]["status"] == "open"

test_pending_positions_empty
  - no keys in redis
  - GET /pending-positions → {"count": 0, "positions": []}

test_debug_trades_includes_pending
  - write trade:log:mkt1:111 (settled) and trade:pending:mkt2 (open)
  - GET /debug/trades
  - assert two entries returned
  - one has status="closed", one has status="open"
```

---

## Do not touch

- `src/contracts/trade_log.py` — `TradeLog` dataclass is not modified; pending uses raw hash
- `src/executor/trade_log_writer.py` — write functions unchanged
- `src/executor/paper_position_tracker.py` — `PaperPosition` and `paper:position:*` unchanged;
  `trade:pending:*` is a separate parallel key
- `src/risk/` — not touched
- `src/agents/ta_agent.py`, `risk_agent.py`, `narrative_agent.py` — not touched
- `config/defaults.yaml` — no new config
- `docker-compose.yml` — covered by PR-Q
- Frontend files — the existing `useTradeLogDiagnostics` hook already polls for context

---

## Implementation order

1. `src/redis_layer/keys.py` — add `trade_pending()` + KEY_REGISTRY entry
2. `src/agents/executor_agent.py` — write pending at open + delete at settle
3. `tests/unit/test_pending_trade_log.py` (TDD — write tests, run to see fail, then implement)
4. `src/dashboard_api/routes/trade_log.py` — add `/pending-positions` + extend `/debug/trades`
5. `tests/integration/test_pending_positions_api.py`
6. `make test`

---

## Verification commands (post-implementation)

```bash
# Start executor (normal mode, need live/mock data to open a position)
AGENT=executor PYTHONPATH=src python scripts/run_agent.py &

# Check pending positions while waiting for settlement
curl -s http://localhost:8000/api/pending-positions | python3 -m json.tool
# Expected after first position opens: {"count": 1, "positions": [..., "status": "open"]}

# Check debug trades — shows both pending and settled
curl -s http://localhost:8000/api/debug/trades | python3 -m json.tool
# Expected: mixed "status":"open" and "status":"closed" depending on phase

# Verify redis directly
redis-cli keys "trade:pending:*"    # → non-empty while position open
redis-cli keys "trade:log:*"         # → non-empty after settlement

# After settlement cycle runs (5 min in prod, 30s with reduced cycle):
redis-cli keys "trade:pending:*"    # → empty (deleted)
redis-cli keys "trade:log:*"         # → populated
```
