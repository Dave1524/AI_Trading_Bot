# Brief: Unified Agents Phase 4 — HL Risk Agent + Executor Agent Extraction
**Spec:** N/A (Unified Agents Roadmap Phase 4)  **Date:** 2026-03-22

## Goal

Extract the **risk gates** and **execution/OMS** from the `HLTradingAgent` monolith into two standalone agents (`HLRiskAgent` and `HLExecutorAgent`) that extend `BaseAgent`. Implement `HLRiskSource` and `HLExecutionAdapter` (the remaining two adapter Protocols from Phase 1). After this PR, the monolith is **fully decomposed** — all four pipeline stages run as independent agents communicating via Redis.

**Pipeline after Phase 4:**
```
HLDataPipelineAgent (Phase 2) → hl:features:{symbol}:latest
  ↓
HLTAAgent (Phase 3) → hl:signals:{symbol}
  ↓
HLRiskAgent (Phase 4) → hl:risk_approved:{symbol}    ← NEW
  ↓
HLExecutorAgent (Phase 4) → hl:trade_log:{id}        ← NEW
```

## Acceptance criteria

1. **HLRiskAgent** extends BaseAgent (`name="hl_risk"`, 1s cadence):
   - Consumes signals from `hl:signals:{symbol}` via `HLSignalSource`
   - Computes position size via `compute_size(signal, capital, atr, config)`
   - Runs `PreTradeContextValidator.validate()` gate
   - Runs `HLRiskLimits` gates: `check_daily_loss`, `check_position_size`, `check_exposure`
   - Checks `HLKillSwitch.is_active()` — skips cycle if active
   - Publishes risk-approved signals to `hl:risk_approved:{symbol}` Redis Stream with fields: symbol, side, size, confidence, setup_id, exchange_ts, price, pre_trade_score, pre_trade_context
   - Reads `hl:executor:realized_pnl` (String) and `hl:executor:positions` (String/JSON) from Redis for daily-loss and exposure checks
   - Emits `signals_total` and `rejects_total` via MetricsEmitter
   - Heartbeat: `system:health:hl_risk`
   - Rejects default to HALT (no trades) — same fail-safe pattern as OMS

2. **HLExecutorAgent** extends BaseAgent (`name="hl_executor"`, 1s cadence):
   - Consumes risk-approved signals from `hl:risk_approved:{symbol}` stream (incremental, tracks last-read ID per symbol)
   - Checks `HLCircuitBreaker.is_tripped()` — rejects if tripped
   - Checks `HLKillSwitch.is_active()` — skips if active
   - Reads L2 snapshot from features for paper sim fill: `hl:features:{symbol}:latest` → `OnlineFeatureEngine.get_l2_snapshot` equivalent (or passes `None` for paper fills without L2)
   - Runs `PaperSim.fill()` for paper execution
   - Writes trade log to Redis (`hl:trade_log:{id}`) and SQLite (`hl_fills_repo`)
   - Tracks positions in-memory and publishes to `hl:executor:positions` (String/JSON)
   - Tracks realized PnL and publishes to `hl:executor:realized_pnl` (String)
   - Records CB events: `record_successful_order`, `record_reject`, `record_slippage_breach`
   - Activates kill switch on circuit breaker trip
   - Emits `fills_total` and `rejects_total` via MetricsEmitter
   - Heartbeat: `system:health:hl_executor`

3. **HLRiskSource** adapter in `src/venues/hyperliquid/adapters.py`:
   - Implements `RiskSource` Protocol
   - `get_risk_state()` → reads kill switch + daily PnL from Redis → returns `adapters.types.RiskDecision`
   - Maps HL risk state to unified `RiskDecision(approved, reason, max_size)`

4. **HLExecutionAdapter** adapter in `src/venues/hyperliquid/adapters.py`:
   - Implements `ExecutionAdapter` Protocol
   - `submit_order(order: UnifiedOrder) → OrderResult`: wraps PaperSim fill + risk gates
   - `cancel_order(order_id: str) → bool`: no-op for paper mode (returns True)
   - `get_positions() → list[UnifiedPosition]`: reads from `hl:executor:positions`

5. **Monolith Mode D** — `HLTradingAgent` gains `use_risk_executor: bool = False`:
   - Requires `use_ta_agent=True` (which requires `use_pipeline=True`)
   - When True: does NOT instantiate risk components, OMS, PaperSim, PreTradeValidator
   - The monolith becomes a health-monitoring shell only (runs `_health_loop`)
   - In Mode D the monolith is effectively retired — all work done by the 4 standalone agents

6. **`scripts/run_hl.py`** updated with `--fully-decomposed` flag:
   - Implies `--use-ta-agent` (which implies `--use-pipeline`)
   - Starts all 4 agents: HLDataPipelineAgent, HLTAAgent, HLRiskAgent, HLExecutorAgent
   - Passes `use_risk_executor=True` to HLTradingAgent (or skips starting it entirely)

7. **New Redis keys** (added to `src/redis_layer/keys.py`):
   - `hl:risk_approved:{symbol}` — Stream: risk-approved signals
   - `hl:executor:realized_pnl` — String: daily realized PnL (USD)
   - `hl:executor:positions` — String: JSON-encoded position dict

8. **Backward compatibility**: Modes A, B, C unchanged. Default (`--no-flags`) is Mode A.

9. **Track boundaries**: No `contracts` imports in risk agent, executor agent, or adapters.

10. **Tests pass**: `make test` green; no behavior change for default deployment.

## Files to modify

- `src/agents/hl_agent.py` — Add `use_risk_executor: bool = False` param; Mode D: skip risk/OMS init, run only health loop; validation: `use_risk_executor` requires `use_ta_agent`
- `src/venues/hyperliquid/adapters.py` — Add `HLRiskSource` (implements `RiskSource`) and `HLExecutionAdapter` (implements `ExecutionAdapter`)
- `src/redis_layer/keys.py` — Add `hl_risk_approved(symbol)`, `hl_executor_realized_pnl()`, `hl_executor_positions()` functions + KEY_REGISTRY entries
- `scripts/run_hl.py` — Add `--fully-decomposed` flag; start HLRiskAgent + HLExecutorAgent threads; pass `use_risk_executor` to monolith
- `Docs/Unified-Agents-Roadmap.md` — Link Phase 4 PR doc
- `CLAUDE.md` — Add `src/agents/hl_risk_agent.py` and `src/agents/hl_executor_agent.py` to Source Paths

## Files to create

- `src/agents/hl_risk_agent.py` — HLRiskAgent: BaseAgent, signal consumption, sizing, pre-trade, risk limits, publish approved
- `src/agents/hl_executor_agent.py` — HLExecutorAgent: BaseAgent, approved signal consumption, CB check, paper fill, trade log, position/PnL tracking
- `tests/unit/test_hl_risk_agent.py` — Unit tests for risk agent
- `tests/unit/test_hl_executor_agent.py` — Unit tests for executor agent
- `Docs/PR-Unified-Agents-04-HL-Risk-Executor-Extraction.md` — PR doc (detailed)

## New interfaces

### HLRiskAgent
```python
class HLRiskAgent(BaseAgent):
    def __init__(self, config: GlobalConfig, hl_config: HLConfig, redis_client: RedisClient,
                 risk_config: dict, strategy_config: dict, capital_usd: float = 10_000.0) -> None
    def _initialize(self) -> None
    def run_cycle(self) -> None
    def _process_signal(self, signal: UnifiedSignal) -> None
    def _get_cycle_interval_sec(self) -> float  # returns 1.0
```

### HLExecutorAgent
```python
class HLExecutorAgent(BaseAgent):
    def __init__(self, config: GlobalConfig, hl_config: HLConfig, redis_client: RedisClient,
                 risk_config: dict, capital_usd: float = 10_000.0,
                 db: DatabaseManager | None = None) -> None
    def _initialize(self) -> None
    def run_cycle(self) -> None
    def _consume_and_execute(self, symbol: str) -> None
    def _write_trade_log(self, trade_id: str, ...) -> None
    def _publish_state(self) -> None  # writes positions + PnL to Redis
    def _get_cycle_interval_sec(self) -> float  # returns 1.0
```

### HLRiskSource
```python
class HLRiskSource:
    def __init__(self, redis_ops: RedisOperations, capital_usd: float, risk_config: dict) -> None
    def get_risk_state(self) -> adapters.types.RiskDecision
```

### HLExecutionAdapter
```python
class HLExecutionAdapter:
    def __init__(self, redis_ops: RedisOperations, symbols: list[str]) -> None
    def submit_order(self, order: UnifiedOrder) -> OrderResult
    def cancel_order(self, order_id: str) -> bool
    def get_positions(self) -> list[UnifiedPosition]
```

### New Redis key functions
```python
def hl_risk_approved(symbol: str) -> str  # "hl:risk_approved:{symbol}"
def hl_executor_realized_pnl() -> str     # "hl:executor:realized_pnl"
def hl_executor_positions() -> str        # "hl:executor:positions"
```

## What moves out of monolith

| Component | Current location | Target | Phase |
|-----------|-----------------|--------|-------|
| `HLRiskLimits` init + checks | `__init__` line 96, OMS gates 2-4 | HLRiskAgent | 4 |
| `PreTradeContextValidator` init + validate | `__init__` lines 143-148, `_consume_signals_and_execute` | HLRiskAgent | 4 |
| `compute_size()` call | `_consume_signals_and_execute` line 422 | HLRiskAgent | 4 |
| `HLKillSwitch` check (risk gate) | `_consume_signals_and_execute` implicit via OMS | HLRiskAgent | 4 |
| `PaperSim` init + fill | `__init__` line 99, OMS | HLExecutorAgent | 4 |
| `OrderManagementSystem` | `__init__` lines 99-108 | HLExecutorAgent | 4 |
| `HLCircuitBreaker` init + checks | `__init__` line 95, OMS gate 5 | HLExecutorAgent | 4 |
| Position tracking | OMS `open_positions` | HLExecutorAgent | 4 |
| Trade log writing | OMS `_write_trade_log` | HLExecutorAgent | 4 |
| `MetricsEmitter` (fill/reject counters) | `_consume_signals_and_execute` | Split: risk emits signal/reject, executor emits fill/reject | 4 |
| Kill switch activation on CB trip | `_consume_signals_and_execute` lines 468-470 | HLExecutorAgent | 4 |

## What stays in monolith (permanent, until Phase 5 retires it)

| Component | Reason |
|-----------|--------|
| `_health_loop()` | Agent health monitoring; each agent has its own but monolith provides coordinator view |
| Mode A/B/C behavior | Backward compatibility until Phase 5 validates decomposed pipeline |

## Redis interface between Risk Agent and Executor Agent

### Written by HLRiskAgent
| Key | Type | Fields | New? |
|-----|------|--------|------|
| `hl:risk_approved:{symbol}` | Stream | symbol, side, size, confidence, setup_id, exchange_ts, price, pre_trade_score, pre_trade_context | **Yes** |

### Written by HLExecutorAgent
| Key | Type | Content | New? |
|-----|------|---------|------|
| `hl:trade_log:{trade_id}` | Hash | Trade fill record (same schema as OMS today) | No |
| `hl:executor:realized_pnl` | String | Daily realized PnL in USD (e.g. "-150.32") | **Yes** |
| `hl:executor:positions` | String | JSON dict of open positions per symbol | **Yes** |
| `hl:monitoring:metrics` | Hash | fills_total, rejects_total, signals_total | No |

### Read by HLRiskAgent
| Key | Purpose |
|-----|---------|
| `hl:signals:{symbol}` | Consume new TA signals (via HLSignalSource) |
| `hl:features:{symbol}:latest` | ATR for sizing, features for pre-trade context |
| `hl:executor:realized_pnl` | Daily loss gate |
| `hl:executor:positions` | Exposure gate |

### Read by HLExecutorAgent
| Key | Purpose |
|-----|---------|
| `hl:risk_approved:{symbol}` | Consume risk-approved signals |
| `hl:features:{symbol}:latest` | L2 snapshot for paper sim (oracle_px, mark_px) |

## Test plan

### tests/unit/test_hl_risk_agent.py
- **Lifecycle**: construct with fakeredis → start → verify heartbeat at `system:health:hl_risk`
- **Signal consumption**: write signal to `hl:signals:BTC` → run_cycle → verify `hl:risk_approved:BTC` written
- **Sizing**: signal with features containing atr_1m → verify computed size in approved stream
- **Pre-trade gate blocks**: set pre_trade_blocking=True, inject incomplete context → verify signal NOT published to approved stream; rejects_total incremented
- **Daily loss cap**: set `hl:executor:realized_pnl` to "-310" (>3% of $10k) → run_cycle → signal rejected, not published
- **Position size gate**: signal with size exceeding max_position_pct → rejected
- **Exposure gate**: set positions in `hl:executor:positions` near limit → new signal rejected
- **Kill switch**: set `hl:kill_switch` = "1" → run_cycle → no signals consumed, no approved published
- **Multiple symbols**: signals for BTC and ETH → both processed independently
- **No features**: signal arrives but no `hl:features:{symbol}:latest` → signal skipped (no crash)
- **Cycle interval**: `_get_cycle_interval_sec()` returns 1.0
- **Track boundary**: no `contracts` imports in `hl_risk_agent.py`

### tests/unit/test_hl_executor_agent.py
- **Lifecycle**: construct with fakeredis → start → verify heartbeat at `system:health:hl_executor`
- **Signal consumption + fill**: write approved signal to `hl:risk_approved:BTC` + features with oracle_px/mark_px → run_cycle → verify `hl:trade_log:*` written
- **Position tracking**: after fill → `hl:executor:positions` updated in Redis
- **PnL tracking**: after fill → `hl:executor:realized_pnl` updated in Redis
- **Circuit breaker rejects**: trip CB → write approved signal → run_cycle → signal rejected, rejects_total incremented
- **Kill switch**: set `hl:kill_switch` = "1" → run_cycle → no execution
- **CB trip activates kill switch**: simulate CB trip after reject → verify kill switch activated
- **Trade log fields**: verify all fields (trade_id, symbol, side, size, fill_px, slippage_bps, setup_id, confidence, exchange_ts, filled_ts, capital_usd, pre_trade fields) present
- **SQLite persistence**: pass mock DatabaseManager → verify `hl_fills_repo.insert_hl_fill` called
- **Incremental consumption**: write 3 entries → run_cycle → all 3 consumed; run_cycle again → none consumed
- **No features**: approved signal but no features → reject with "no_market_data"
- **Cycle interval**: `_get_cycle_interval_sec()` returns 1.0
- **Track boundary**: no `contracts` imports in `hl_executor_agent.py`

### Adapter tests (in test_hl_risk_agent.py or test_hl_executor_agent.py)
- **HLRiskSource protocol**: `isinstance(HLRiskSource(...), RiskSource)` is True
- **HLRiskSource.get_risk_state()**: kill switch inactive + PnL ok → approved; kill switch active → rejected
- **HLExecutionAdapter protocol**: `isinstance(HLExecutionAdapter(...), ExecutionAdapter)` is True
- **HLExecutionAdapter.get_positions()**: write positions JSON to Redis → read back as `list[UnifiedPosition]`
- **HLExecutionAdapter.cancel_order()**: returns True (no-op in paper mode)

### Monolith Mode D tests
- **Constructor**: `use_risk_executor=True` requires `use_ta_agent=True` → raises ValueError if violated
- **Mode D init**: no risk/OMS components instantiated (verify attributes are None)
- **Modes A/B/C unchanged**: existing monolith tests still pass

### Existing tests
- `make test` passes; no behavior change for default (Mode A) deployment

## Do not touch

- `src/agents/hl_data_pipeline.py` — Phase 2, stable
- `src/agents/hl_ta_agent.py` — Phase 3, stable
- `src/execution/paper_sim.py` — PaperSim is reused as-is by HLExecutorAgent
- `src/risk/hl_limits.py` — HLRiskLimits is reused as-is by HLRiskAgent
- `src/risk/hl_circuit_breakers.py` — HLCircuitBreaker is reused as-is by HLExecutorAgent
- `src/risk/hl_kill_switch.py` — HLKillSwitch is reused as-is by both agents
- `src/risk/hl_sizing.py` — compute_size is reused as-is by HLRiskAgent
- `src/pre_trade/` — PreTradeContextValidator is reused as-is by HLRiskAgent
- `src/adapters/interfaces.py` — Protocols are stable from Phase 1
- `src/adapters/types.py` — Canonical types are stable from Phase 1
- `src/agents/base.py` — BaseAgent is stable
- Polymarket agents, contracts, data pipeline — different track

## Pre-conditions / notes

- Phase 3 is complete: `HLTAAgent` writes to `hl:signals:{symbol}`, Mode C consumes from it.
- `HLSignalSource` in `src/venues/hyperliquid/adapters.py` already exists and works for incremental stream reads.
- `adapters.types.RiskDecision` is distinct from `risk.hl_limits.RiskDecision` — the adapter type has `max_size: float`, the HL type has only `approved: bool, reason: str`. The risk agent uses `risk.hl_limits.RiskDecision` internally but publishes `max_size` in the approved stream for the executor.
- OMS is reused inside HLExecutorAgent but configured without the risk gates (since risk agent already checked). The executor wraps `PaperSim` directly rather than going through OMS's full gate chain, to avoid double-checking risk. Alternatively, a slim executor-only OMS variant can be used.
- `_exclusive_start()` from `adapters.py` is reused for incremental stream consumption in the executor.
- The executor needs L2 data for paper fills. In Phase 2+, features contain `mark_px` and `oracle_px` but not the raw L2 snapshot. PaperSim can fill with `mid_px` only (no partial-fill simulation from L2 book). This matches Mode C behavior where `l2_snapshot=None` is already passed.
- `hl:executor:realized_pnl` defaults to "0.0" when not set (first startup). Risk agent treats missing key as 0.0 PnL.
- `hl:executor:positions` defaults to "{}" when not set. Risk agent treats missing key as no open positions.
