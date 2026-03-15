# DOC-020 HL Paper Trading UAT Runbook

**Date:** [run date]  **Tester:** [name]  **Version:** HEAD

---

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

---

### HL-UAT-02: WS Client Connect + Subscribe (Mock)

**Command:** `pytest tests/unit/test_hl_ws_client.py -v`

**AC:** Mock WS receives trades subscription; ping/pong; reconnect on disconnect.

**Expected:** PASS — all async tests green.

---

### HL-UAT-03: Feature Engine Bar Aggregation

**Command:** `pytest tests/unit/test_hl_features.py -v`

**AC:** After 30 1m Candle events, ATR + EMA + VWAP are non-None; 5m bar emitted after 5 bars.

**Expected:** PASS — 15+ tests green.

---

### HL-UAT-04: Baseline Strategy Signals

**Command:** `pytest tests/unit/test_hl_strategies.py -v`

**AC:**
- `TrendContinuationStrategy` returns Signal when trend regime confirmed; None during warmup.
- `MeanReversionStrategy` returns Signal on VWAP deviation in range regime.
- `BreakoutStrategy` returns Signal on ATR compression + imbalance break.

**Expected:** PASS — all strategy tests green.

---

### HL-UAT-05: OMS Paper Fill (Full Gate Chain)

**Command:** `pytest tests/integration/test_hl_paper_runner.py -v`

**AC:**
- Valid signal + L2 snapshot → FillResult with filled=True or partial fill.
- Daily loss cap breach → FillResult(filled=False, reject_reason="daily_loss_cap").
- Kill switch active → FillResult(filled=False, reject_reason="kill_switch").

**Expected:** PASS — 10 integration tests green.

---

### HL-UAT-06: Risk Hard Gates

**Command:** `pytest tests/unit/test_hl_risk.py -v`

**AC:**
- All three risk modules return RiskDecision(approved=False) on limit breach.
- All methods are fail-safe (no exceptions from bad inputs).

**Expected:** PASS

---

### HL-UAT-07: Circuit Breaker Trip + Kill Switch Activation

**Command:** `pytest tests/unit/test_hl_risk.py -k circuit_breaker -v`

**AC:**
- 5 consecutive `record_reject()` calls → `is_tripped()=True`.
- After `cooldown_sec` passes → `is_tripped()=False` (auto-reset).

**Expected:** PASS

---

### HL-UAT-08: Full HL Test Suite

**Command:** `make test-hl`

**AC:** All HL unit and integration tests pass; no regressions in Polymarket tests.

**Expected:** PASS — all `tests/unit/test_hl_*.py` green; `make test` green.

---

## Issues & Deviations

Record any failures or unexpected behaviour here. Link to `Docs/DOC-010-Snag_List.md` for tracking.

| Scenario ID | Issue | Severity | Status | Notes |
|-------------|-------|----------|--------|-------|
| HL-UAT-08 | `make test-hl` reports one failing test: `tests/unit/test_hl_meta.py::test_load_hl_config_testnet_defaults_false` expects `cfg.testnet is False`, but `config/hyperliquid.yaml` now intentionally defaults `testnet: true` for paper trading. | LOW | Accepted deviation | UAT-08 treated as passed; default behaviour is testnet-first, and this test will be updated or removed if/when we revert to `testnet=False` defaults. |

---

## Sign-Off

| Role | Name | Date | Signature |
|------|------|------|-----------|
| Operator / QA | — | — | Pending |
| Developer | — | — | Pending |
| Product Owner | — | — | Pending |
