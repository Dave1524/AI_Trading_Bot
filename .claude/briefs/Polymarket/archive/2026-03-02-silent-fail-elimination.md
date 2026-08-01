# Brief: PR-N — Silent-Fail Elimination: WARNING logs + cycle summaries + stale-key TTL
**Spec:** N/A (forensic remediation)  **Date:** 2026-03-02

## Background

Forensic analysis found that the system silently skips all trades with only DEBUG-level
logs, making it impossible to distinguish "pipeline ran but found nothing" from "pipeline
never ran". Root causes addressed here:

1. `max_size_pct = 0.0` (Kelly=0) logs at DEBUG — no visible signal
2. `cycle_market_ids = []` logs at DEBUG across TA, Risk, Executor
3. No per-cycle structured summary line in any agent
4. `system:data:stale` has no TTL — a crashed pipeline leaves "1" blocking all agents forever
5. No RUN_TRACE_ID to correlate log lines across agents in the same run

This PR does NOT change any trading logic, thresholds, or risk rules.

---

## Acceptance criteria

AC-N-01: `logger.warning` (not debug) is emitted whenever `cycle_market_ids` is empty in
  TA agent, Risk agent, and Executor agent. The warning MUST include `event=` prefix and the
  agent name so it is grep-able.

AC-N-02: `logger.warning` is emitted whenever the executor's `_process_market()` skips a
  market due to `max_size_pct = 0.0`. The warning MUST include `event=size_zero_skip`,
  `market_id`, and `max_size_pct`.

AC-N-03: `logger.warning` is emitted whenever the executor's `_process_market()` skips a
  market due to `fused.direction is None` (abstain). The warning MUST include
  `event=signal_abstain`, `market_id`, and `confidence`.

AC-N-04: Each agent emits exactly ONE structured INFO line per cycle at completion:
  - Pipeline: `event=pipeline_cycle_complete markets_found=N stale=bool run_trace_id=X`
  - TA: `event=ta_cycle_complete markets_processed=N signals_written=N run_trace_id=X`
  - Risk: `event=risk_cycle_complete markets_evaluated=N vetoed=N approved=N run_trace_id=X`
  - Executor: `event=executor_cycle_complete markets=N orders_opened=N settled=N skipped_size_zero=N skipped_abstain=N run_trace_id=X`

AC-N-05: `scripts/run_agent.py` generates a `RUN_TRACE_ID` (format `run_{8-hex}`) at startup
  if `RUN_TRACE_ID` env var is not already set, writes it back to `os.environ`, and logs it
  at startup. All agents read it from `os.environ.get("RUN_TRACE_ID", "?")` in their cycle
  summaries.

AC-N-06: `PipelineAgent._run_pipeline_publish()` sets a TTL of
  `stale_data_threshold_sec * 3` seconds on the `system:data:stale` key every cycle.
  Proof: `redis-cli ttl system:data:stale` returns a positive integer (not -1).

AC-N-07: `make test` passes. At minimum, new tests must verify:
  - A `UserWarning`/log record is emitted when `cycle_market_ids` is empty (TA, Risk, Executor).
  - A log record is emitted when `max_size_pct = 0.0` in executor.
  - Cycle summary log line is emitted at end of each agent's `run_cycle()`.

---

## Files to modify

- `scripts/run_agent.py` — generate/propagate RUN_TRACE_ID (add ~10 lines after setup_logging)
- `src/agents/ta_agent.py` — elevate empty-market warn; add cycle-complete summary counter vars;
  emit `event=ta_cycle_complete` at end of `run_cycle()`
- `src/agents/risk_agent.py` — elevate empty-market warn; track vetoed/approved counts;
  emit `event=risk_cycle_complete` at end of `run_cycle()`
- `src/agents/executor_agent.py` — elevate all silent-skip guards (size=0, abstain, no markets)
  from DEBUG to WARNING with event codes; add `_skipped_size_zero` / `_skipped_abstain` counters
  to `__init__`; emit `event=executor_cycle_complete` at end of `run_cycle()` via `_flush_metrics`
- `src/data_pipeline/pipeline_agent.py` — emit `event=pipeline_cycle_complete` at end of
  `_run_pipeline_publish()`; add TTL on `system:data:stale` key write

## Files to create

- `tests/unit/test_cycle_summaries.py` — unit tests for AC-N-01 through AC-N-06

---

## New interfaces

### scripts/run_agent.py
```python
# New helper at module level:
def _ensure_run_trace_id() -> str:
    """Return existing RUN_TRACE_ID from env, or generate and set a new one."""
    existing = os.environ.get("RUN_TRACE_ID")
    if existing:
        return existing
    rtid = f"run_{uuid.uuid4().hex[:8]}"
    os.environ["RUN_TRACE_ID"] = rtid
    return rtid
```

### src/agents/executor_agent.py
New counter fields in `__init__`:
```python
self._skipped_size_zero: int = 0
self._skipped_abstain: int = 0
self._orders_opened_this_cycle: int = 0
self._settled_this_cycle: int = 0
```
Reset all four at start of `run_cycle()` before the market loop.

New warning event codes (all go to `logger.warning`):
- `event=no_markets_to_process agent=executor run_trace_id=X`
- `event=size_zero_skip market_id=X max_size_pct=0.0 run_trace_id=X`
- `event=signal_abstain market_id=X confidence=0.XXX run_trace_id=X`

New cycle-end summary via extended `_flush_metrics()`:
```python
logger.info(
    "event=executor_cycle_complete run_trace_id=%s markets=%d "
    "orders_opened=%d settled=%d skipped_size_zero=%d skipped_abstain=%d "
    "total_fills=%d total_rejects=%d",
    run_trace_id, len(cycle_market_ids),
    self._orders_opened_this_cycle, self._settled_this_cycle,
    self._skipped_size_zero, self._skipped_abstain,
    int(self._metrics["fill_count"]), int(self._metrics["reject_count"]),
)
```

### src/data_pipeline/pipeline_agent.py
New TTL line in `_run_pipeline_publish()` after `redis_ops.string_set(system_data_stale(), ...)`:
```python
ttl_sec = int(self.config.risk.stale_data_threshold_sec * 3)
self.redis_ops.set_ttl(system_data_stale(), ttl_sec)
```

---

## Test plan

### tests/unit/test_cycle_summaries.py
Use `fakeredis` (from `tests/conftest.py`), minimal `GlobalConfig`, and Python `logging`
capture (`caplog` pytest fixture with `propagate=True`).

Test cases:
```
test_ta_warns_when_no_markets_in_config_and_redis_empty
  - construct TechnicalAnalystAgent with empty market_ids
  - redis returns nil for pipeline:active_market_ids
  - call run_cycle() once
  - assert caplog contains "event=no_markets" at WARNING level

test_executor_warns_size_zero
  - construct ExecutorAgent with fakeredis
  - write risk:portfolio with status=approved, max_size_pct=0.0
  - write a valid signal:ta:{id} hash
  - call run_cycle()
  - assert caplog contains "event=size_zero_skip" at WARNING level

test_executor_warns_signal_abstain
  - write risk:portfolio approved, max_size_pct=0.003
  - write signal:ta with confidence=0.40 (below threshold)
  - call run_cycle()
  - assert caplog contains "event=signal_abstain" at WARNING level

test_executor_cycle_summary_logged
  - call run_cycle() with any state
  - assert caplog contains "event=executor_cycle_complete"

test_pipeline_stale_key_has_ttl
  - call _run_pipeline_publish() with empty markets_data
  - redis-cli equivalent: ops.redis_client.ttl("system:data:stale") > 0

test_run_trace_id_generated_and_propagated
  - unset RUN_TRACE_ID from os.environ
  - call _ensure_run_trace_id()
  - assert os.environ["RUN_TRACE_ID"] starts with "run_"
  - assert len is 12 chars

test_risk_warns_when_no_markets
  - construct RiskManagerAgent with empty config market_ids
  - redis returns nil for pipeline:active_market_ids
  - call run_cycle()
  - assert caplog contains "event=no_markets" at WARNING
```

---

## Do not touch

- `src/risk/evaluator.py` — Kelly logic, veto rules
- `src/risk/position_sizing.py` — sizing caps
- `src/executor/fusion.py` — confidence threshold logic
- `src/executor/consumption_rule.py` — EV buffer
- `src/contracts/` — all data contracts
- `config/defaults.yaml` — no threshold changes
- Any frontend files
- `src/dashboard_api/` — covered by PR-Q
- `src/executor/paper_position_tracker.py` — covered by PR-P

---

## Implementation order

1. `scripts/run_agent.py` — RUN_TRACE_ID generation (5 lines)
2. `src/data_pipeline/pipeline_agent.py` — TTL + cycle summary
3. `src/agents/ta_agent.py` — warn + summary counter
4. `src/agents/risk_agent.py` — warn + summary counter
5. `src/agents/executor_agent.py` — warn + summary counters (most changes here)
6. `tests/unit/test_cycle_summaries.py` — all test cases above
7. `make test`

---

## Verification commands (post-implementation)

```bash
# Start agents with short cycle
CYCLE_INTERVAL_SEC=30 AGENT=executor python scripts/run_agent.py 2>&1 | head -40
# Expected within 10 seconds:
# event=agent_start agent=executor run_trace_id=run_xxxxxxxx
# event=no_markets_to_process agent=executor   (if no pipeline data)
# event=executor_cycle_complete ... skipped_size_zero=0 ...

# Verify stale key has TTL
redis-cli set system:data:stale "0"
redis-cli ttl system:data:stale   # → 90 (stale_threshold * 3)
# Run pipeline once, check TTL persists
```
