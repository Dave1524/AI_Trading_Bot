# PR Title
HL-PR-10: Paper Trading Runner + Monitoring Metrics + Report Generator

## Description
Wire all components into a complete paper trading loop: WS ingestion → feature engine → strategy signals → risk gates → paper OMS → paper fills (via PaperSim) → trade storage → metrics emission. The `OrderManagementSystem` manages open positions and submits signals through all risk gates before handing to PaperSim. A `MetricsEmitter` writes Prometheus-style counters to Redis hash `hl:monitoring:metrics`. A `HealthChecker` reports WS connection state, data freshness, and kill switch status. The report generator produces a final Sharpe/Sortino/DD/win-rate summary after any replay run.

## Acceptance Criteria
1. Paper loop processes ≥100 events/s without queue buildup (benchmark measured in integration test).
2. `oms.submit(signal)` runs kill switch → daily loss → exposure → circuit breaker → PaperSim.fill(); only fills if all pass.
3. Paper fills written to `hl:trade_log:{trade_id}` Redis hash; mirrors existing Polymarket trade log field names where applicable.
4. `hl:monitoring:metrics` hash updated after each cycle: fields `fills_total`, `rejects_total`, `signals_total`, `reconnects_total`, `last_cycle_ts`.
5. `HealthChecker.check() → dict` includes: `ws_connected: bool`, `data_fresh: bool`, `kill_switch_active: bool`, `last_event_age_sec: float`.
6. `reports.generate(sim_result)` prints Sharpe, Sortino, max_DD, win_rate, expectancy to stdout and returns `BacktestMetrics` (shared with HL-PR-07).
7. `tests/integration/test_hl_paper_runner.py` replays 100 synthetic events end-to-end and asserts metrics incremented.

## Files to Change / Create
**Create:**
- `src/execution/__init__.py` — package stub
- `src/execution/oms.py` — `OrderManagementSystem(paper_sim, risk_limits, kill_switch, circuit_breaker, redis_ops)`: `submit(signal: Signal) → FillResult`; `FillResult(filled: bool, fill_px: float | None, size: float, reject_reason: str | None)`; tracks `open_positions: dict[str, Position]`
- `src/execution/router.py` — `ExecutionRouter(config)`: `get_adapter() → PaperSim | LiveAdapter`; returns `PaperSim` when `paper_mode=True`
- `src/monitoring/__init__.py` — package stub
- `src/monitoring/metrics.py` — `MetricsEmitter(redis_ops)`: `increment(field: str, by: int = 1)`, `set(field: str, value)`, `get_all() → dict`; writes to `hl:monitoring:metrics`
- `src/monitoring/health.py` — `HealthChecker(ws_client, redis_ops, kill_switch)`: `check() → dict`
- `tests/integration/test_hl_paper_runner.py` — end-to-end replay; assert fills stored, metrics incremented, health check passes

## Test Plan
- **Integration:** `tests/integration/test_hl_paper_runner.py`
  - Build minimal pipeline: feature engine (stub) → TrendStrategy → HLRiskLimits (allow all) → PaperSim → OMS
  - Feed 100 synthetic events; assert `metrics["signals_total"] >= 1`
  - Assert at least 1 `hl:trade_log:*` key written to fakeredis
  - Assert `HealthChecker.check()["data_fresh"] == True` after recent event
  - Time 100 events; assert elapsed < 1s (≥100 events/s)

## Risk Notes (§6)
- Paper runner must use the identical risk gate stack as the eventual live runner. Any bypass here invalidates paper validation (PLAN §6 intent).
- `hl:trade_log:{trade_id}` key schema must not conflict with existing Polymarket `trade:log:{trade_id}` keys.

## Links to Relevant PLAN Sections
- §4 Week 2 Day 10: "Paper trading runner + monitoring metrics + report generator"
- §6 Risk requirements (identical gates for paper and live)
- §10 Monitoring/alerting MVP set
- §11 First Implementation Tasks item 10
