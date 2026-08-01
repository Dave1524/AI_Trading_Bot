# Brief: HL-PR-07 Backtest Simulator
**Spec:** N/A  **Date:** 2026-03-09

## Acceptance criteria
1. IOC fill model sweeps L2 asks (longs) / bids (shorts) in price order; remaining quantity is unfilled (not retried).
2. Taker fee 0.05% applied per fill; maker fee 0.02% applied if maker mode enabled (MVP: always taker).
3. Funding charges applied every 8h (using `funding_rate` from `activeAssetCtx`), or at position close, whichever comes first.
4. Walk-forward: parameters from test windows are not accessible in prior train windows (strict OOS).
5. `SimResult` dataclass has: `equity_curve: pd.Series`, `trade_ledger: pd.DataFrame`, `exec_kpis: ExecutionKPIs`.
6. `ExecutionKPIs` has: `slippage_p50_bps`, `slippage_p95_bps`, `reject_rate`, `ioc_hit_rate`, `fill_latency_mock_ms`.
7. `tests/unit/test_hl_simulator.py` passes with a single synthetic round-trip trade.

## Files to modify
- `src/agents/ta_agent.py` — restore mid-market abstain behavior in the baseline fallback path so playbook rejection does not still emit a TA signal
- `tests/unit/test_redis_keys.py` — bump `KEY_REGISTRY` count to match the current registry size

## Files to create
- `src/backtest/simulator.py` — `BacktestSimulator(config: dict)`, `SimResult`, `ExecutionKPIs`, IOC replay/fill/funding/fee accounting
- `src/backtest/reports.py` — `compute_metrics(sim_result: SimResult)`, `render_report(metrics)`, `BacktestMetrics`
- `src/backtest/walkforward.py` — `WalkForwardRunner(config, strategy_class)` with strict train/test/embargo splits
- `tests/unit/test_hl_simulator.py` — synthetic round-trip, partial-fill, metrics, and walk-forward embargo coverage

## New interfaces
ExecutionKPIs(slippage_p50_bps, slippage_p95_bps, reject_rate, ioc_hit_rate, fill_latency_mock_ms)
SimResult(equity_curve: pd.Series, trade_ledger: pd.DataFrame, exec_kpis: ExecutionKPIs)
BacktestSimulator(config: dict[str, Any] | None = None)
BacktestSimulator.run(strategy: object, events: list[object]) → SimResult
BacktestMetrics(sharpe, sortino, max_dd, win_rate, expectancy, turnover, capacity_proxy)
compute_metrics(sim_result: SimResult) → BacktestMetrics
render_report(metrics: BacktestMetrics) → str
WalkForwardRunner(config: dict[str, Any] | None, strategy_class: type)
WalkForwardRunner.run(events: list[object], train_days: int, test_days: int, embargo_days: int) → list[SimResult]

## Test plan
- unit: `tests/unit/test_hl_simulator.py` — assert round-trip fee/funding/slippage accounting, partial fills, positive metrics, and embargo-separated walk-forward behavior
- unit: `tests/integration/test_ta_agent.py` — assert TA abstains at mid-market after restoring the baseline fallback guard
- unit: `tests/unit/test_redis_keys.py` — assert registry count matches current `KEY_REGISTRY`
- full: `make test` — verify the full non-slow unit+integration suite passes

## Do not touch
- `frontend/views/LatencyView.tsx`
- `.claude/briefs/current.md` (currently belongs to HL-PR-08 work)
- unrelated HL risk / strategy work already in progress

## Pre-conditions / notes
- `OnlineFeatureEngine.on_event()` + `get_snapshot(symbol)` from HL-PR-06 are the simulator’s feature surface.
- `PaperSim.fill()` from HL-PR-13 is reused as the execution semantic baseline for IOC taker fills.
- `KEY_REGISTRY` already includes newer HL keys from parallel work, so the canary test count must stay in sync.
