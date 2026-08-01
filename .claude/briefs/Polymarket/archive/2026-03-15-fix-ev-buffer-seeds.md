# Diagnosis: Integration Tests Failing — ev_below_buffer with min_edge_buffer_bps=200
**Track:** Polymarket  **Date:** 2026-03-15
**Reported symptom:** Integration tests failing — ev_below_buffer with min_edge_buffer_bps=200; fix is to update conftest seeded signals to ev_after_costs_bps=250.0

## Reproduction
```bash
PYTHONPATH=src pytest tests/integration/test_executor_agent.py -xvs
# AssertionError: assert 0 >= 1  (no trade:log:* keys found)
```

## Root Cause

`config/defaults.yaml:167` sets `min_edge_buffer_bps: 200.0`. The `default_config` fixture
loads from this file. Integration test seed helpers all use EV values of 10–100 bps, which
fail the consumption rule (`ev_after_costs_bps > min_edge_buffer_bps` → `100.0 > 200.0 = False`).
Every "happy path" signal is rejected with reason `ev_below_buffer`, so no trade logs are written.

## Data flow trace
```
config/defaults.yaml (min_edge_buffer_bps=200.0)
  → default_config fixture (deepcopy of YAML-loaded config)
  → ExecutorAgent.run_cycle() reads config.playbook.min_edge_buffer_bps = 200.0
  → _process_market() calls passes_consumption_rule(ev=10..100, buffer=200) → False
  → reason = "ev_below_buffer", return early — NO trade log written
  → test asserts len(trade:log:*) >= 1 → FAILS
```

## Affected files
- `tests/conftest.py:79` — `ev_after_costs_bps=100.0` (also `expected_edge_bps=150.0`)
- `tests/integration/test_executor_agent.py:22` — `_seed_ta_signal` default `ev_bps=10.0`
- `tests/integration/test_executor_agent.py:82,163` — explicit `ev_bps=10.0` calls
- `tests/integration/test_paper_position_cycle.py:55` — `ev_after_costs_bps=95.0`
- `tests/integration/test_calibration_cycle.py:49` — `ev_after_costs_bps=90.0`
- `tests/integration/test_dual_write.py:74` — `ev_after_costs_bps=100.0`
- `tests/integration/test_btc_5min_cycle.py:61` — `ev_after_costs_bps=100.0`

Source (not changing): `src/executor/consumption_rule.py:6` — logic is correct.

## Suggested fix

Raise all "happy path" test EV seeds to **250.0 bps** (strictly > 200 bps buffer):

| File | Field | Old | New |
|------|-------|-----|-----|
| `tests/conftest.py:77` | `expected_edge_bps` | 150.0 | 300.0 |
| `tests/conftest.py:79` | `ev_after_costs_bps` | 100.0 | 250.0 |
| `test_executor_agent.py:22` | `_seed_ta_signal` default | ev_bps=10.0 | ev_bps=250.0 |
| `test_executor_agent.py:82` | explicit ev_bps | 10.0 | 250.0 |
| `test_executor_agent.py:163` | explicit ev_bps | 10.0 | 250.0 |
| `test_paper_position_cycle.py:53` | `expected_edge_bps` | 100.0 | 255.0 |
| `test_paper_position_cycle.py:55` | `ev_after_costs_bps` | 95.0 | 250.0 |
| `test_calibration_cycle.py:47` | `expected_edge_bps` | 100.0 | 260.0 |
| `test_calibration_cycle.py:49` | `ev_after_costs_bps` | 90.0 | 250.0 |
| `test_dual_write.py:72` | `expected_edge_bps` | 150.0 | 300.0 |
| `test_dual_write.py:74` | `ev_after_costs_bps` | 100.0 | 250.0 |
| `test_btc_5min_cycle.py:60` | `expected_edge_bps` | 150.0 | 300.0 |
| `test_btc_5min_cycle.py:61` | `ev_after_costs_bps` | 100.0 | 250.0 |

**DO NOT change:**
- `test_executor_agent.py:147` — `ev_bps=2.0` with manually set buffer=5.0 (rejection test)
- `test_executor_rejection_logging.py:106,126,144` — `ev_bps=1.0` (rejection logging tests)
- `test_executor_consumption_rule.py` — pure unit tests with their own hardcoded buffers

## Regression test
No new tests needed — the existing integration tests ARE the regression tests.
After fix: `PYTHONPATH=src pytest tests/integration/ -x` should pass.

## Related concerns
- `tests/e2e/` also has low-EV seeds (50–100 bps) that will fail `make test-slow`.
  Follow-up: update `tests/e2e/test_btc_5min_24h_simulation.py:69`,
  `test_paper_trading.py:44`, `test_paper_trading_canary.py:141`, `test_full_pipeline.py:46`.
