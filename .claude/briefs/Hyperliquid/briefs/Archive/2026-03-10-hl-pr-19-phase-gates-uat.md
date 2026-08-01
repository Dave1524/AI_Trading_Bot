# Brief: HL-PR-19 HL Phase Gates + UAT Runbook
**Spec:** N/A  **Date:** 2026-03-10

## Acceptance Criteria

1. `Docs/DOC-004-Development_Plan.md` §3 contains an "HL Phase Gates" section with gate checklists for HL Phase 1 (data), Phase 2 (backtest), Phase 3 (paper), and Phase 4 (live).
2. Each gate has: check description, test command, and a pass/fail field.
3. `Docs/UAT/DOC-020-HL-Paper-UAT.md` contains a HL paper trading UAT runbook with ≥8 scenarios covering: WS connection, data ingestion, feature computation, strategy signals, OMS paper fills, risk gate rejections, kill switch, monitoring metrics.
4. `Docs/UAT/DOC-021-HL-Paper-UAT-Log.md` is created as an empty log template (same format as Polymarket `DOC-016-Phase3-UAT-Log.md`).
5. No code changes — docs only.

## Files to Create

- `Docs/UAT/DOC-020-HL-Paper-UAT.md` — HL paper trading UAT runbook
- `Docs/UAT/DOC-021-HL-Paper-UAT-Log.md` — UAT log template

## Files to Modify

- `Docs/DOC-004-Development_Plan.md` — add §3.HL "HL Phase Gates" section after existing Phase 6 gates

## HL Phase Gate Content (for DOC-004 §3)

### HL Phase 1 — Data Collection + Schema + Replay

**Gate:** Raw JSONL.gz data collectable from testnet WS; replay is deterministic.

| # | Check | Test Command | Pass? |
|---|-------|-------------|-------|
| 1 | Domain event schemas serialise/deserialise correctly | `make test-hl -k domain` | — |
| 2 | WS connects to testnet; receives trades + l2Book | `pytest tests/unit/test_hl_ws_client.py` | — |
| 3 | RawWriter writes JSONL.gz + manifest; SHA-256 matches | `pytest tests/unit/test_hl_raw_writer.py` | — |
| 4 | ReplayRunner replays 3 runs identically (golden test) | `pytest tests/unit/test_hl_replay.py -k determinism` | — |
| 5 | SystemClock EMA offset within ±500ms of testnet exchange | `pytest tests/unit/test_hl_clock.py` | — |

### HL Phase 2 — Backtest Harness

**Gate:** Backtest runs with fees/funding; walk-forward reports Sharpe ≠ NaN.

| # | Check | Test Command | Pass? |
|---|-------|-------------|-------|
| 1 | BacktestSimulator runs 500 events without exception | `pytest tests/unit/test_hl_simulator.py` | — |
| 2 | BacktestMetrics Sharpe/Sortino computed (not NaN) | `pytest tests/unit/test_hl_simulator.py -k metrics` | — |
| 3 | WalkForwardRunner enforces embargo; no future leakage | `pytest tests/unit/test_hl_simulator.py -k walkforward` | — |
| 4 | RunStore persists run config + metrics | `pytest tests/unit/test_hl_run_store.py` | — |
| 5 | All 3 strategies produce at least 1 signal in 1000-bar replay | `pytest tests/unit/test_hl_strategies.py -k signal_count` | — |

### HL Phase 3 — Paper Trading

**Gate:** End-to-end paper loop runs; fills logged; risk gates reject correctly.

| # | Check | Test Command | Pass? |
|---|-------|-------------|-------|
| 1 | OMS submit with valid L2 → PaperFillResult.filled=True (partial ok) | `pytest tests/integration/test_hl_paper_runner.py` | — |
| 2 | Daily loss cap breach → OMS rejects with reason="daily_loss_cap" | `pytest tests/unit/test_hl_risk.py -k daily_loss` | — |
| 3 | Kill switch active → all submissions rejected | `pytest tests/unit/test_hl_risk.py -k kill_switch` | — |
| 4 | Circuit breaker trips on 5 consecutive rejects → kill switch activated | `pytest tests/unit/test_hl_risk.py -k circuit_breaker` | — |
| 5 | HLTradingAgent paper loop processes 100 events; hl:monitoring:metrics written | `pytest tests/integration/test_hl_agent_loop.py` | — |
| 6 | HealthChecker reports ws_connected=True after start | `pytest tests/unit/test_hl_agent.py -k health` | — |

### HL Phase 4 — Live Deployment (Testnet)

**Gate:** Exchange client signs and submits IOC order to testnet; nonce is unique.

| # | Check | Test Command | Pass? |
|---|-------|-------------|-------|
| 1 | HLExchangeClient instantiates with testnet=True; mainnet guard works | `pytest tests/unit/test_hl_exchange_client.py -k testnet_guard` | — |
| 2 | NonceAllocator issues unique nonces; survives restart (Redis counter > time) | `pytest tests/unit/test_hl_nonce.py` | — |
| 3 | RetryOrchestrator retries RetryableError; halts on RiskStopError | `pytest tests/unit/test_hl_retry.py` | — |
| 4 | AlertManager fires on circuit breaker trip; webhook fail-safe | `pytest tests/unit/test_hl_monitoring_alerts.py` | — |

## DOC-020 UAT Runbook Content

```
# DOC-020 HL Paper Trading UAT Runbook
**Date:** [run date]  **Tester:** [name]  **Version:** HEAD

## Scope
Paper trading UAT for Hyperliquid sprint. Tests WS connectivity, data pipeline,
feature computation, strategy signals, OMS paper fills, risk gate rejections,
kill switch, and monitoring.

## Prerequisites
- fakeredis installed; `make test-hl` passes
- Python 3.10+ virtual env active

## Scenarios

### HL-UAT-01: Domain Event Round-Trip
**Command:** `pytest tests/unit/test_hl_domain_events.py -v`
**AC:** All 7 event types serialise → deserialise with identical field values.
**Expected:** PASS — 14+ tests green.

### HL-UAT-02: WS Client Connect + Subscribe (Mock)
**Command:** `pytest tests/unit/test_hl_ws_client.py -v`
**AC:** Mock WS receives trades subscription; ping/pong; reconnect on disconnect.
**Expected:** PASS — all async tests green.

### HL-UAT-03: Feature Engine Bar Aggregation
**Command:** `pytest tests/unit/test_hl_features.py -v`
**AC:** After 30 1m Candle events, ATR + EMA + VWAP are non-None; 5m bar emitted after 5 bars.
**Expected:** PASS — 15+ tests green.

### HL-UAT-04: Baseline Strategy Signals
**Command:** `pytest tests/unit/test_hl_strategies.py -v`
**AC:** TrendContinuationStrategy returns Signal when trend regime confirmed; None during warmup.
        MeanReversionStrategy returns Signal on VWAP deviation in range regime.
        BreakoutStrategy returns Signal on ATR compression + imbalance break.
**Expected:** PASS — all strategy tests green.

### HL-UAT-05: OMS Paper Fill (Full Gate Chain)
**Command:** `pytest tests/integration/test_hl_paper_runner.py -v`
**AC:** Valid signal + L2 snapshot → FillResult with filled=True or partial fill.
        Daily loss cap breach → FillResult(filled=False, reject_reason="daily_loss_cap").
        Kill switch active → FillResult(filled=False, reject_reason="kill_switch").
**Expected:** PASS — 10 integration tests green.

### HL-UAT-06: Risk Hard Gates
**Command:** `pytest tests/unit/test_hl_risk.py -v`
**AC:** All three risk modules return RiskDecision(approved=False) on limit breach.
        All methods are fail-safe (no exceptions from bad inputs).
**Expected:** PASS

### HL-UAT-07: Circuit Breaker Trip + Kill Switch Activation
**Command:** `pytest tests/unit/test_hl_risk.py -k circuit_breaker -v`
**AC:** 5 consecutive record_reject() calls → is_tripped()=True.
        After cooldown_sec passes → is_tripped()=False (auto-reset).
**Expected:** PASS

### HL-UAT-08: Full HL Test Suite
**Command:** `make test-hl`
**AC:** All HL unit and integration tests pass; no regressions in Polymarket tests.
**Expected:** PASS — all `tests/unit/test_hl_*.py` green; `make test` green.
```

## Test Plan

None — docs-only PR. After applying, run `make test-hl` to confirm no regressions from doc edits.

## Do Not Touch

- Any source files in `src/`
- Polymarket UAT docs (`DOC-011`, `DOC-012`, `DOC-015`, `DOC-016`)

## Pre-conditions / Notes

- HL Phase 3 gate (AC-5, AC-6) requires HL-PR-16 to be implemented first. Mark those gate rows as "pending HL-PR-16" until agent is built.
- HL Phase 4 gates require HL-PR-17 and HL-PR-18.
- UAT scenarios HL-UAT-01 through HL-UAT-08 can all be run with `make test-hl` — no live infrastructure needed.
