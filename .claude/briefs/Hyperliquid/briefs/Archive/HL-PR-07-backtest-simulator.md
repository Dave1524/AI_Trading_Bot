# PR Title
HL-PR-07: Backtest Simulator (IOC Taker Model + Fees/Slippage/Funding)

## Description
Implement `src/backtest/simulator.py` — a backtest simulator that replays historical events through a strategy, simulates IOC fills against L2 snapshots, and applies realistic costs: maker/taker fees (0.02%/0.05%), spread-based slippage, and funding charges (every 8h or at close). Produces a `SimResult` containing equity curve, trade ledger, and execution KPIs. The walk-forward runner provides rolling-window OOS splits with parameter embargo. A report generator computes Sharpe/Sortino/max-DD/win-rate/expectancy/turnover.

## Acceptance Criteria
1. IOC fill model sweeps L2 asks (longs) / bids (shorts) in price order; remaining quantity is unfilled (not retried).
2. Taker fee 0.05% applied per fill; maker fee 0.02% applied if maker mode enabled (MVP: always taker).
3. Funding charges applied every 8h (using `funding_rate` from `activeAssetCtx`), or at position close, whichever comes first.
4. Walk-forward: parameters from test windows are not accessible in prior train windows (strict OOS).
5. `SimResult` dataclass has: `equity_curve: pd.Series`, `trade_ledger: pd.DataFrame`, `exec_kpis: ExecutionKPIs`.
6. `ExecutionKPIs` has: `slippage_p50_bps`, `slippage_p95_bps`, `reject_rate`, `ioc_hit_rate`, `fill_latency_mock_ms`.
7. `tests/unit/test_hl_simulator.py` passes with a single synthetic round-trip trade.

## Files to Change / Create
**Create:**
- `src/backtest/simulator.py` — `BacktestSimulator(config: dict)`: `run(strategy, events: list) → SimResult`; `SimResult`, `ExecutionKPIs` dataclasses
- `src/backtest/reports.py` — `compute_metrics(sim_result: SimResult) → BacktestMetrics`; `render_report(metrics) → str`; `BacktestMetrics(sharpe, sortino, max_dd, win_rate, expectancy, turnover, capacity_proxy)`
- `src/backtest/walkforward.py` — `WalkForwardRunner(config, strategy_class)`: `run(events, train_days, test_days, embargo_days) → list[SimResult]`
- `tests/unit/test_hl_simulator.py` — synthetic entry + exit pair; assert fee, slippage, funding correct

## Test Plan
- **Unit:** `tests/unit/test_hl_simulator.py`
  - Construct a single long entry at known L2 ask price; assert `avg_fill_px >= ask_px`
  - Assert taker fee = `fill_value * 0.0005` deducted from PnL
  - Assert funding charged at 8h boundary using known `funding_rate`
  - Assert partial fill when L2 depth insufficient for full order size
  - Assert `compute_metrics()` returns Sharpe > 0 for a profitable sim result

## Risk Notes (§6)
- Slippage model accuracy is critical. Over-optimistic slippage → backtest overfits; under-optimistic → valid strategies rejected. Use actual L2 depth from replay events, not mid-price approximation.
- OOS embargo must be strictly enforced. Leakage of test-window data into training invalidates all walk-forward results.

## Links to Relevant PLAN Sections
- §4 Week 2 Day 7: "Backtest simulator (IOC-only) + realistic fees/slippage; funding hook"
- §7 Validation requirements (walk-forward, OOS, costs, report metrics)
- §12 Assumptions: "MVP execution is IOC-only (taker) for determinism"
- §11 First Implementation Tasks item 7
