# PR: Unified Agents Phase 4 — HL Risk Agent + Executor Agent Extraction

**Status:** Implemented  
**Date:** 2026-03-22  
**Depends on:** Phase 3 (`HLTAAgent`, `hl:signals:{symbol}`), Phase 1 (`RiskSource`, `ExecutionAdapter` protocols)

## Summary

Splits Hyperliquid **risk gates** and **paper execution** out of `HLTradingAgent` into `HLRiskAgent` and `HLExecutorAgent` (both extend `BaseAgent`). Adds `HLRiskSource` and `HLExecutionAdapter` in `src/venues/hyperliquid/adapters.py`. Introduces Redis streams/strings for the risk→executor handoff and executor state.

## Pipeline (fully decomposed)

```
HLDataPipelineAgent → hl:features:{symbol}:latest
  → HLTAAgent → hl:signals:{symbol}
  → HLRiskAgent → hl:risk_approved:{symbol}
  → HLExecutorAgent → hl:trade_log:{id}, hl:executor:positions, hl:executor:realized_pnl
```

## New / changed Redis keys

| Key | Type | Writer | Purpose |
|-----|------|--------|---------|
| `hl:risk_approved:{symbol}` | Stream | HLRiskAgent | Risk-approved signals |
| `hl:executor:realized_pnl` | String | HLExecutorAgent | Daily realized PnL (USD) |
| `hl:executor:positions` | String (JSON) | HLExecutorAgent | Open positions per symbol |

Helpers: `hl_risk_approved()`, `hl_executor_realized_pnl()`, `hl_executor_positions()` in `src/redis_layer/keys.py`.

## HLTradingAgent Mode D

- Parameter: `use_risk_executor: bool = False` (requires `use_ta_agent=True`).
- When `True`: no `OrderManagementSystem`, `PaperSim`, `HLRiskLimits`, `HLCircuitBreaker`, or `PreTradeContextValidator` in the monolith; `_kill_switch` is a read-only `_KillSwitchReader` for health/main-loop polling.
- `run()` branch: sleeps until kill switch (no signal consumption).
- CLI: `scripts/run_hl.py --fully-decomposed` starts pipeline + TA + risk + executor threads and passes `use_risk_executor=True` to the monolith.

## Adapters

- **`HLRiskSource`**: `get_risk_state()` → `adapters.types.RiskDecision` (kill switch + daily loss vs `hl:executor:realized_pnl`; `max_size` = USD cap from `max_position_pct`).
- **`HLExecutionAdapter`**: `__init__(redis_ops, symbols)` only (matches Phase 1 brief). `submit_order` (paper `PaperSim` + CB/KS, default CB config + `capital_usd=10_000` for trade-log fields), `cancel_order` → `True`, `get_positions()` from `hl:executor:positions`. SQLite persistence for adapter fills is out of scope — use `HLExecutorAgent` with `db=` for fills DB.

## Shared utilities

- `redis_layer/stream_utils.exclusive_stream_start` — public XRANGE cursor helper (replaces private `_exclusive_start` in adapters; used by `HLSignalSource`, `HLExecutorAgent`, `HLTradingAgent` Mode C).

## Testing

- `tests/unit/test_hl_risk_agent.py` — lifecycle, gates, kill switch, adapters.
- `tests/unit/test_hl_executor_agent.py` — fills, PnL/positions, CB/KS, incremental stream consumption.
- `tests/unit/test_hl_agent.py` — Mode D constructor and null OMS stack.
- `tests/unit/test_redis_keys.py` — registry count updated for new keys.

## Track boundaries

No `contracts` imports in `hl_risk_agent.py`, `hl_executor_agent.py`, or HL adapter module (existing rule).
