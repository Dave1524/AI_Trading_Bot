# Brief: HL-PR-16 HL Trading Agent — Live Async Loop
**Spec:** N/A  **Date:** 2026-03-10

## Acceptance Criteria

1. `HLTradingAgent` starts a single async event loop that: connects WS via `HLWebSocketClient`, feeds events into `OnlineFeatureEngine`, runs all three baseline strategies on each bar-close, submits non-None `Signal`s to `OrderManagementSystem.submit()`, emits metrics via `MetricsEmitter`, and exposes health via `HealthChecker`.
2. Agent runs in `paper_mode=True` by default; `ExecutionRouter` raises `NotImplementedError` for live mode (no accidental live trading).
3. `HLKillSwitch`, `HLCircuitBreaker`, and `HLRiskLimits` are wired into the OMS gate chain (already implemented — just need constructor wiring).
4. `compute_size` (hl_sizing) is called per signal to set `Signal.size` before OMS submission. Returns `0.0` during ATR warmup → OMS rejects with `position_too_large=False` → signal skipped cleanly.
5. `scripts/run_hl.py` starts the agent: loads `config/hyperliquid.yaml`, bootstraps meta, creates all components, calls `agent.run()`. Accepts `--testnet` flag (default True), `--symbols` override, `--config` path.
6. `HealthChecker.check()` result is logged every 60s. Kill switch activation from `HLCircuitBreaker` also triggers `HLKillSwitch.activate(reason)`.
7. Agent handles `asyncio.CancelledError` and `KeyboardInterrupt` cleanly: calls `collector.stop()`, logs shutdown.
8. Integration test: feeds 50 synthetic events (L2Book + Candle alternating) through a mock WS → feature engine → strategy → OMS; asserts at least one `FillResult` returned (not necessarily filled); confirms `hl:monitoring:metrics` hash is written in fakeredis.
9. Unit tests: OMS wiring (kill switch blocks → FillResult.filled=False), size injection via compute_size (ATR=None → size=0 → gate rejects cleanly).

## Files to Create

- `src/agents/hl_agent.py` — `HLTradingAgent` class (see structure below)
- `scripts/run_hl.py` — CLI entry point
- `tests/unit/test_hl_agent.py` — unit tests (AC-4, AC-6, AC-9)
- `tests/integration/test_hl_agent_loop.py` — integration test (AC-8)

## Files to Modify

- `src/monitoring/__init__.py` — no change needed (already re-exports HealthChecker, MetricsEmitter)
- `/Users/davehamelink/.claude/projects/-Users-davehamelink-dev-AI-Trading-Bot/memory/interfaces.md` — append `HLTradingAgent` interface section
- `Docs/DOC-004-Development_Plan.md` — append HL-PR-16 log row after HL-PR-09
- `Docs/DOC-010-Snag_List.md` — add note that HL live loop now exists

## HLTradingAgent Structure

```python
# src/agents/hl_agent.py
import asyncio, logging, time
from domain import Trade, L2Book, Candle, OI, Side
from domain.clock import SystemClock
from venues.hyperliquid.config import HLConfig
from venues.hyperliquid.meta import HLMeta
from venues.hyperliquid.ws_client import HLWebSocketClient
from venues.hyperliquid.normalize import normalize_message
from features.online import OnlineFeatureEngine
from strategy import TrendContinuationStrategy, MeanReversionStrategy, BreakoutStrategy, Signal, publish_signal
from strategy.regimes import RegimeFilter
from risk.hl_limits import HLRiskLimits, RiskDecision
from risk.hl_kill_switch import HLKillSwitch
from risk.hl_circuit_breakers import HLCircuitBreaker
from risk.hl_sizing import compute_size
from execution.oms import OrderManagementSystem
from execution.paper_sim import PaperSim
from monitoring.metrics import MetricsEmitter
from monitoring.health import HealthChecker
from monitoring.latency import LatencyTracker
from redis_layer.operations import RedisOperations
from redis_layer.keys import hl_features, system_data_stale

class HLTradingAgent:
    def __init__(
        self,
        config: HLConfig,
        meta: HLMeta,
        redis_ops: RedisOperations,
        risk_config: dict,
        strategy_config: dict,
        capital_usd: float = 10_000.0,
        paper_mode: bool = True,
    ) -> None:
        # Build all components; fail fast on bad config
        ...

    async def run(self) -> None:
        """Main loop. Runs until cancelled or kill switch."""
        ...

    def _on_message(self, raw_event, snapshot: bool = False) -> None:
        """WS callback: normalize → feature engine → strategy → OMS."""
        ...

    def _on_bar_close(self, symbol: str) -> None:
        """Called after each bar is aggregated. Run strategies, submit signals."""
        ...

    async def _health_loop(self) -> None:
        """Log health status every 60s."""
        ...
```

Key wiring:
- `_on_bar_close` gets features snapshot, calls each strategy's `on_bar(features)`, calls `compute_size(signal, capital_usd, features.get("atr_1m"), risk_config)` to set size, publishes signal to Redis Stream, submits to OMS.
- If OMS circuit breaker trips: call `kill_switch.activate(reason)`.
- `MetricsEmitter.increment("signals_total")` on each signal, `"fills_total"` on fill, `"rejects_total"` on reject.
- `LatencyTracker.record("e2e", ms)` from `_on_message` entry to OMS return.

## scripts/run_hl.py Structure

```python
#!/usr/bin/env python3
"""Entry point for the Hyperliquid trading agent.

Usage:
    python scripts/run_hl.py [--testnet] [--symbols BTC ETH] [--config config/hyperliquid.yaml]
"""
import argparse, asyncio, logging, sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from venues.hyperliquid.config import load_hl_config
from venues.hyperliquid.meta import load_meta
from redis_layer.client import RedisClient
from redis_layer.operations import RedisOperations
from agents.hl_agent import HLTradingAgent
from utils.logging import setup_logging

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--testnet", action="store_true", default=True)
    parser.add_argument("--symbols", nargs="+", default=["BTC", "ETH"])
    parser.add_argument("--config", default="config/hyperliquid.yaml")
    args = parser.parse_args()

    setup_logging()
    cfg = load_hl_config(args.config)
    meta = load_meta(cfg.api_url)
    # ... build redis, agent, run asyncio.run(agent.run())
```

## New Interfaces (for memory/interfaces.md)

```
## agents/hl_agent.py  [HL-PR-16/2026-03-10]
HLTradingAgent(config: HLConfig, meta: HLMeta, redis_ops: RedisOperations,
               risk_config: dict, strategy_config: dict,
               capital_usd: float = 10_000.0, paper_mode: bool = True)
  .run() → None (async)
    # Main loop: starts WS collector, spawns health_loop, dispatches bar-close events
    # Handles CancelledError + KeyboardInterrupt cleanly; calls collector.stop()
  ._on_message(raw_event, snapshot: bool = False) → None
    # WS callback: normalize → OnlineFeatureEngine.on_event() → _on_bar_close if Candle(M1)
  ._on_bar_close(symbol: str) → None
    # Get features snapshot; run strategies; compute_size; publish_signal; OMS.submit()
    # circuit_breaker trip → kill_switch.activate(reason)
  ._health_loop() → None (async)
    # HealthChecker.check() every 60s; logs WARNING if ws_connected=False or data_fresh=False
```

## Test Plan

- `tests/unit/test_hl_agent.py`:
  - Mock OMS, strategies, feature engine
  - AC-4: ATR=None → compute_size returns 0.0 → OMS.submit called with size=0.0 → FillResult(filled=False, reject_reason="position_too_large")
  - AC-6: After circuit_breaker.is_tripped()=True, kill_switch.activate() called
  - AC-9: kill_switch.is_active()=True → OMS gate 1 blocks → FillResult(filled=False, reject_reason="kill_switch")

- `tests/integration/test_hl_agent_loop.py`:
  - Use fakeredis; feed 50 L2Book + Candle events through mock WS callback
  - Warm up feature engine (30+ bars) then assert Signal produced
  - Assert `hl:monitoring:metrics` hash has fills_total or rejects_total > 0
  - AC-8: no exceptions raised; collector.stop() called on shutdown

## Do Not Touch

- `src/executor/` — Polymarket executor; HL uses `src/execution/`
- `src/contracts/` — Polymarket contracts; HL uses `src/domain/` + `src/risk/hl_*`
- Any existing Polymarket agents in `src/agents/` except to avoid name collision

## Pre-conditions / Notes

- HL-PR-09 code committed: `HLRiskLimits`, `HLKillSwitch`, `HLCircuitBreaker`, `compute_size` all exist
- HL-PR-10 OMS already wires `HLRiskLimits` + `HLKillSwitch` + `HLCircuitBreaker` in `OrderManagementSystem.__init__` — just need to construct them in `HLTradingAgent`
- `PaperSim()` takes no constructor args (uses defaults)
- `ExecutionRouter.get_adapter()` raises `NotImplementedError` for live mode — keep `paper_mode=True` default
- Strategy instances must be one per symbol (stateful: `RegimeFilter._prev_ema20_15m`)
- `Signal.size` starts as placeholder `1.0` in strategy layer; `_on_bar_close` must override with `compute_size()` result
- Import pattern: `PYTHONPATH=src`; use absolute imports
