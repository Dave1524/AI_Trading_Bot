# Fix Brief: Integration Tests Failing — ev_below_buffer

## Symptom
11 integration tests fail with `reason=ev_below_buffer`. All test calls to `executor_agent.run_cycle()` reject the seeded signal before any position is placed, so assertions about positions / trade logs all fail.

## Root Cause
`config/defaults.yaml` line 167 sets:
```yaml
min_edge_buffer_bps: 200.0   # require ~2% edge after costs before trading
```
But integration test fixtures seed signals with EV values well below that threshold:
- `tests/conftest.py` line 79: `ev_after_costs_bps=100.0` (shared TA signal fixture)
- `tests/integration/test_paper_position_cycle.py` line 55: `ev_after_costs_bps=95.0` (local `_seed_ta` helper)

At some point `min_edge_buffer_bps` was raised to 200 (likely in the HL/calibration sprint) but the test fixtures were not updated.

## Affected Files
- `tests/conftest.py` — shared `ta_signal` fixture
- `tests/integration/test_paper_position_cycle.py` — `_seed_ta()` helper
- `tests/integration/test_executor_agent.py` — uses shared conftest fixture
- `tests/integration/test_calibration_cycle.py` — uses shared conftest fixture

## Fix
Raise the seeded `ev_after_costs_bps` values in test fixtures above 200 bps so signals pass the consumption rule. Use **250.0 bps** as the new fixture value (clear headroom above the 200 threshold without being unrealistic).

Do NOT lower `min_edge_buffer_bps` in config — 200 bps is an intentional production setting.

## Verification
`make test` should go from 11 failures → 0 failures (all 1212+ tests pass).
