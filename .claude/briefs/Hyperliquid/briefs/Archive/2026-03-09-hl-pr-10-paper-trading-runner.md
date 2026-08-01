# Brief: HL-PR-10 Paper Trading Runner + Monitoring Metrics + Report Generator
**Spec:** N/A  **Date:** 2026-03-09

## Acceptance Criteria
1. Paper loop processes ≥100 events/s without queue buildup (benchmark measured in integration test).
2. `oms.submit(signal)` runs kill switch → daily loss → exposure → circuit breaker → PaperSim.fill(); only fills if all pass.
3. Paper fills written to `hl:trade_log:{trade_id}` Redis hash; mirrors existing Polymarket trade log field names where applicable.
4. `hl:monitoring:metrics` hash updated after each cycle: fields `fills_total`, `rejects_total`, `signals_total`, `reconnects_total`, `last_cycle_ts`.
5. `HealthChecker.check() → dict` includes: `ws_connected: bool`, `data_fresh: bool`, `kill_switch_active: bool`, `last_event_age_sec: float`.
6. `reports.generate(sim_result)` prints Sharpe, Sortino, max_DD, win_rate, expectancy to stdout and returns `BacktestMetrics` (shared with HL-PR-07).
7. `tests/integration/test_hl_paper_runner.py` replays 100 synthetic events end-to-end and asserts metrics incremented.

## Files to modify
- `src/redis_layer/keys.py` — add `hl_trade_log(trade_id: str) → str` (key `hl:trade_log:{trade_id}`) and `hl_monitoring_metrics() → str` (key `hl:monitoring:metrics`); register both in `KEY_REGISTRY`
- `src/execution/__init__.py` — extend to re-export `OrderManagementSystem`, `FillResult`, `Position`
- `src/monitoring/__init__.py` — extend to re-export `MetricsEmitter`, `HealthChecker`
- `src/backtest/reports.py` — add `generate(sim_result: SimResult) → BacktestMetrics` function that calls `compute_metrics()`, prints `render_report()` to stdout, and returns the metrics

## Files to create
- `src/execution/oms.py` — `Position`, `FillResult`, `OrderManagementSystem`
- `src/execution/router.py` — `ExecutionRouter`
- `src/monitoring/metrics.py` — `MetricsEmitter`
- `src/monitoring/health.py` — `HealthChecker`
- `tests/integration/test_hl_paper_runner.py` — end-to-end replay integration test

## New interfaces

### redis_layer/keys.py
```python
hl_trade_log(trade_id: str) → str      # hl:trade_log:{trade_id} (hash)
hl_monitoring_metrics() → str          # hl:monitoring:metrics (hash)
```

### execution/oms.py
```python
@dataclass
Position(symbol: str, side: Side, size: float, entry_px: float, entry_ts: float)

@dataclass
FillResult(filled: bool, fill_px: float | None, size: float, reject_reason: str | None)

class OrderManagementSystem:
    def __init__(
        self,
        paper_sim: PaperSim,
        risk_limits: HLRiskLimits,
        kill_switch: HLKillSwitch,
        circuit_breaker: HLCircuitBreaker,
        redis_ops: RedisOperations,
        capital_usd: float = 10_000.0,
    ) → None
    open_positions: dict[str, Position]  # symbol → Position; public attribute
    realized_pnl_usd: float              # accumulated today; public attribute

    def submit(
        self,
        signal: Signal,
        l2_snapshot: dict | None = None,
        oracle_px: float | None = None,
        mid_px: float | None = None,
    ) → FillResult
    # Gate chain (fail-safe — never raises):
    #   1. kill_switch.is_active() → FillResult(filled=False, reject_reason="kill_switch")
    #   2. risk_limits.check_daily_loss(realized_pnl_usd, capital_usd)
    #   3. risk_limits.check_position_size(size_usd, capital_usd) where size_usd = signal.size * (oracle_px or mid_px or 1.0)
    #   4. risk_limits.check_exposure(open_positions_sizes, size_usd, capital_usd)
    #   5. circuit_breaker.is_tripped() → FillResult(filled=False, reject_reason="circuit_breaker")
    #   6. Build Order(market=signal.symbol, side=signal.side, size=signal.size)
    #      If l2_snapshot is None → return FillResult(filled=False, reject_reason="no_market_data")
    #      Call paper_sim.fill(order, l2_snapshot, oracle_px or 0.0, mid_px or 0.0)
    #   7. On PaperFillResult.filled:
    #      - Add/update open_positions[symbol] = Position(...)
    #      - Write hl:trade_log:{trade_id} hash (fields below)
    #      - circuit_breaker.record_successful_order()
    #      - circuit_breaker.record_slippage_breach(slippage_bps > 50.0)
    #   8. On !filled: circuit_breaker.record_reject()
    # Trade log hash fields (written on fill):
    #   trade_id, symbol, side, size, fill_px, slippage_bps, reject_reason,
    #   setup_id (from signal.setup_id), confidence (from signal.confidence),
    #   exchange_ts (from signal.exchange_ts), filled_ts (time.time()), capital_usd
```

### execution/router.py
```python
class ExecutionRouter:
    def __init__(self, config: dict) → None
    # config keys: paper_mode (bool, default True)
    def get_adapter(self) → PaperSim
    # Returns PaperSim() when paper_mode=True; raises NotImplementedError for live mode
```

### monitoring/metrics.py
```python
class MetricsEmitter:
    def __init__(self, redis_ops: RedisOperations) → None
    def increment(self, field: str, by: int = 1) → None
    # HINCRBY hl:monitoring:metrics field by; fail-safe (logs error, never raises)
    def set(self, field: str, value: int | float | str) → None
    # HSET hl:monitoring:metrics field value (as str); fail-safe
    def get_all(self) → dict
    # HGETALL hl:monitoring:metrics; returns {} on error
```

### monitoring/health.py
```python
class HealthChecker:
    def __init__(self, ws_client, redis_ops: RedisOperations, kill_switch: HLKillSwitch) → None
    # ws_client: duck-typed; must have .get_stats() → dict with "disconnect_count" and "_running" or "is_connected"
    def check(self) → dict
    # Returns:
    #   ws_connected: bool         — ws_client.get_stats()["subscription_count"] > 0 AND ws_client has _running attr True (or no _running)
    #   data_fresh: bool           — system:data_stale key != "1"
    #   kill_switch_active: bool   — kill_switch.is_active()
    #   last_event_age_sec: float  — time.time() - _last_event_ts (updated via record_event())
    def record_event(self) → None
    # Update internal _last_event_ts = time.time()
```

### backtest/reports.py addition
```python
generate(sim_result: SimResult) → BacktestMetrics
# calls compute_metrics(sim_result), prints render_report(metrics) to stdout, returns metrics
```

## Test plan
- **integration:** `tests/integration/test_hl_paper_runner.py`
  - Fixture: fakeredis FakeServer, RedisOperations, HLKillSwitch (inactive), HLCircuitBreaker (fresh), HLRiskLimits (permissive), PaperSim, OMS
  - Feed 100 synthetic Signal objects; use a valid L2 snapshot (asks=[[100.0, 1000.0]], bids=[[99.0, 1000.0]], oracle_px=100.0, mid_px=99.5)
  - Assert `metrics_emitter.get_all()["fills_total"]` or `rejects_total` is non-zero
  - Assert at least 1 `hl:trade_log:*` key written to fakeredis (for a fill scenario)
  - Assert `HealthChecker.check()["data_fresh"] == True` (data_stale key absent/0)
  - Assert `HealthChecker.check()["kill_switch_active"] == False`
  - Time 100 events: assert elapsed < 1.0s (throughput gate)
  - Assert kill_switch gate: activate kill switch → oms.submit(...) returns FillResult(filled=False, reject_reason="kill_switch")
  - Assert circuit_breaker gate: trip CB → oms.submit(...) returns FillResult(filled=False, reject_reason="circuit_breaker")

## Do not touch
- `src/contracts/` — Polymarket contracts; no HL types here
- `src/agents/` — Polymarket agents; no HL changes
- `src/venues/hyperliquid/` — not modified in this PR
- `src/backtest/simulator.py` — SimResult unchanged
- `src/risk/hl_limits.py`, `hl_kill_switch.py`, `hl_circuit_breakers.py`, `hl_sizing.py` — read-only
- `tests/unit/test_hl_risk.py` — not modified

## Pre-conditions / notes
- `HLKillSwitch`, `HLRiskLimits`, `HLCircuitBreaker`, `PaperSim` all exist and are tested (HL-PR-09/13).
- `hl_kill_switch()`, `hl_circuit_breaker_state()` keys already in `keys.py`.
- `BacktestMetrics`, `compute_metrics`, `render_report` already exist in `backtest/reports.py`.
- `Signal` dataclass from `strategy/base.py` has: symbol, side, size, confidence, setup_id, metadata, exchange_ts.
- `HLWebSocketClient.get_stats()` returns `{"disconnect_count": int, "subscription_count": int}` — use `subscription_count > 0` as proxy for connected.
- HealthChecker's `ws_client` is duck-typed; the integration test can pass a stub with `get_stats()`.
- Trade IDs for `hl:trade_log:{trade_id}`: generate as `f"hl_{signal.symbol}_{int(time.time()*1000)}"` inside OMS.submit().
- OMS tracks `open_positions` per symbol but for simplicity in paper mode, positions are replaced on new signal (not accumulated stacks). `realized_pnl_usd` starts at 0.0 per OMS instance (not persisted — fine for paper).
- `system:data_stale` key: HealthChecker reads via `redis_ops.string_get(system_data_stale())` — import from `redis_layer.keys`.
- `ExecutionRouter` returns `PaperSim()` (default config) for `paper_mode=True`; for `paper_mode=False` raises `NotImplementedError("Live adapter not implemented")`.
- Metric fields for MetricsEmitter HINCRBY: fakeredis supports HINCRBY via `client.hincrby`. Use raw `redis_ops._client.client.hincrby` or add a new `hash_increment` method. **Prefer:** expose a thin `_raw_hincrby(key, field, by)` helper in RedisOperations, OR just use `hash_get` → mutate → `hash_set` pattern to avoid modifying operations.py. **Decision:** MetricsEmitter can use `redis_ops._ops` directly only if needed. Simpler: read current value, increment, write back — but non-atomic. **Recommended approach:** Add `hash_increment(key, field, by=1) → int` to `RedisOperations` in `redis_layer/operations.py` for proper HINCRBY support. This is minimal and correct.
