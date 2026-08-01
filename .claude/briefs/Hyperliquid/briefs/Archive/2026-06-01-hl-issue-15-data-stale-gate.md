# Brief: HL critical path honors system:data_stale (fail-safe HALT)
**Spec:** N/A (GitHub issue #15 · `[HL]` · severity:critical · track:hl)  **Date:** 2026-06-01

## Acceptance criteria

**Verbatim from issue #15 — Expected (safe) behavior:**
> `run_cycle()` must read `system_data_stale()` before consuming `hl:risk_approved` and abstain when it is `"1"`: no `hl:executor:positions` mutation, no `hl:trade_log:{id}` write, no `fills_total` increment.

**Verbatim from issue #15 — Executable spec:**
> `tests/integration/test_scenario_hl_stale_flip_approved_signal_executed.py`
> - `test_executor_DOES_fill_approved_signal_when_data_stale` — characterization, green on current behavior.
> - `test_executor_SHOULD_abstain_while_data_stale` — `xfail(strict=True)`. **Fix is complete when this XPASSes** (then update the characterization lock-in assertions).

**Parity extension (chosen scope — "all three HL agents", confirmed with user 2026-06-01):**
The issue summary states "None of the three HL agents read the shared `system:data_stale` flag." All three Polymarket critical-path agents already gate on it (`executor_agent.py:389`, `risk_agent.py:170`, `ta_agent.py:156`). Therefore, in addition to the executor:
- `HLRiskAgent.run_cycle()` must abstain (consume no signals, publish no `hl:risk_approved` entry) while `system:data_stale == "1"`.
- `HLTAAgent.run_cycle()` must abstain (evaluate no strategies, publish no `hl:signals` entry) while `system:data_stale == "1"`.
- Fail-safe semantics (matches Polymarket executor `_data_is_fresh`): an explicit `"1"` **or any Redis read error** → abstain ("any failure → HALT"). A missing key or `"0"` → proceed.

**Done = all of:** the strict-xfail `test_executor_SHOULD_abstain_while_data_stale` XPASSes (and its `xfail` marker is removed so the suite stays green), the obsolete characterization test is flipped/removed, the two new parity abstain tests pass, and `make test-hl` + the integration suite are green.

## Files to modify
- `src/agents/hl_executor_agent.py` — add `system_data_stale` to the `from redis_layer.keys import (...)` block; add `from agents.staleness_gate import is_data_fresh`. In `run_cycle()` (currently lines 154-165), insert the gate **after** the kill-switch check and **before** the `for symbol` loop:
  ```python
  if self._kill_switch.is_active():
      return
  if not is_data_fresh(self.redis_ops):
      logger.warning("[hl_executor] Data stale — skipping cycle")
      return
  ```
  Must read `self.redis_ops` (the live attribute) at call time — see Pre-conditions for why a guard captured in `_initialize()` would break the spec.
- `src/agents/hl_risk_agent.py` — add `system_data_stale` to the keys import; add `from agents.staleness_gate import is_data_fresh`. In `run_cycle()` (currently lines 120-131), insert **after** the kill-switch check, **before** the `for unified in self._signal_source.get_signals()` loop:
  ```python
  if not is_data_fresh(self.redis_ops):
      logger.warning("[hl_risk] Data stale — abstaining")
      return
  ```
- `src/agents/hl_ta_agent.py` — change the import from `from redis_layer.keys import hl_features` to also import `system_data_stale`; add `from agents.staleness_gate import is_data_fresh`. In `run_cycle()` (currently lines 120-135), insert as the **first** statement, before the `for symbol` loop:
  ```python
  if not is_data_fresh(self.redis_ops):
      logger.warning("[hl_ta] Data stale — skipping cycle")
      return
  ```
- `tests/integration/test_scenario_hl_stale_flip_approved_signal_executed.py` — (a) remove the entire `@pytest.mark.xfail(strict=True, reason=...)` decorator from `test_executor_SHOULD_abstain_while_data_stale` so it becomes a normal passing test (the safety contract now holds); (b) DELETE `test_executor_DOES_fill_approved_signal_when_data_stale` — its lock-in of the unsafe behavior is now obsolete and fully covered by the de-xfailed SHOULD test; (c) update the module docstring to state the gap is CLOSED (gate added via `agents.staleness_gate.is_data_fresh`, the HL critical path now abstains while `system:data_stale == "1"`).
- `tests/unit/test_hl_risk_agent.py` — add `test_risk_agent_abstains_when_data_stale` (see Test plan). Reuse the file's existing construction helpers/fixtures.
- `tests/unit/test_hl_ta_agent.py` — add `test_ta_agent_abstains_when_data_stale` (see Test plan). Reuse `_redis_client_and_ops()`, `_hl_config()`, `_strategy_config()`, `_sample_features()`, `global_config`.

## Files to create
- `src/agents/staleness_gate.py` — single free function `is_data_fresh(redis_ops)`; the shared fail-safe staleness gate for the three HL critical-path agents. Reads `system_data_stale()` via the passed `redis_ops` at call time (never caches). Fail-safe: read error OR `"1"` → `False`; missing/`"0"` → `True`. ~20 lines, module docstring referencing issue #15.
- `tests/unit/test_staleness_gate.py` — unit tests for the helper (parametrized, mock `RedisOperations`).

## New interfaces
```
is_data_fresh(redis_ops: RedisOperations) -> bool   # src/agents/staleness_gate.py
  # True iff system:data_stale is NOT "1"; False on "1" or any read exception (fail-safe HALT).
```

## Test plan
- **unit — helper:** `tests/unit/test_staleness_gate.py` — mock `RedisOperations`; `it.each`-style cases:
  - `string_get` returns `"1"` → `False`
  - returns `"0"` → `True`
  - returns `None` (key unset) → `True`
  - `string_get` raises `Exception` → `False` (and does not propagate)
- **integration — executor (existing file, edited):** after the production change, `test_executor_SHOULD_abstain_while_data_stale` passes with its `xfail` removed: no `hl:trade_log:*` key, `SYMBOL not in hl:executor:positions`, `fills_total == 0`. The characterization test is removed.
- **unit — risk parity:** `tests/unit/test_hl_risk_agent.py::test_risk_agent_abstains_when_data_stale` — construct `HLRiskAgent`, `_initialize()`; replace `agent._signal_source.get_signals` with a `MagicMock`; `ops.string_set(system_data_stale(), "1")`; `agent.run_cycle()`; assert `agent._signal_source.get_signals.assert_not_called()` AND `ops.stream_len(hl_risk_approved("BTC")) == 0`. (Spying `get_signals` proves the gate short-circuits before consumption, not merely absence of input.)
- **unit — TA parity:** `tests/unit/test_hl_ta_agent.py::test_ta_agent_abstains_when_data_stale` — construct `HLTAAgent`, `_initialize()`; set `agent._strategies["BTC"] = [mock]` where `mock.on_bar.return_value` is a firing `Signal`; seed fresh features `ops.string_set(hl_features("BTC"), json.dumps(_sample_features(1000)))`; `ops.string_set(system_data_stale(), "1")`; `agent.run_cycle()`; assert `mock.on_bar.call_count == 0`, `ops.stream_len(hl_signals("BTC")) == 0`, and `agent._last_processed_ts["BTC"] == 0` (cycle abstained before marking the snapshot processed).
- **Run:** `make test-hl` for the unit + helper tests; run the integration scenario via the make target that includes `tests/integration/` (`make test-all`; confirm during `/implement`). Never raw `pytest` (Makefile sets `PYTHONPATH=src`).

## Do not touch
- `src/agents/executor_agent.py`, `src/agents/risk_agent.py`, `src/agents/ta_agent.py` (Polymarket) — keep their existing inline `system_data_stale` gates. Migrating both tracks onto `is_data_fresh` is a separate DRY follow-up, explicitly out of scope here (don't churn working, tested Polymarket code).
- `src/agents/hl_data_pipeline.py` — this is the **writer** of `system:data_stale` (`:176-178`). It MUST keep running while the flag is `"1"` so it can clear the flag back to `"0"` when data recovers. Do NOT add a staleness gate here.
- `src/risk/hl_kill_switch.py` / `HLCircuitBreaker` — staleness is intentionally **decoupled** from the kill switch (that decoupling is what makes the bug reachable). Do NOT couple them; the new gate is independent of `is_active()`.
- `src/agents/concerns/*` — no changes; the gate is a free function, not a composed concern.
- Redis key schema / `redis_layer/keys.py` — `system_data_stale()` already exists; add nothing.

## Pre-conditions / notes
- **Executable spec is already on master** (merged via PR #19, branch `test/scenario-critical-gaps`). The file exists at `tests/integration/test_scenario_hl_stale_flip_approved_signal_executed.py` and is `@pytest.mark.integration`.
- **Why the gate must read `self.redis_ops` at call time (critical):** the integration test rebinds `executor.redis_ops`, `executor._kill_switch._ops`, `executor._circuit_breaker._ops`, and `executor._metrics._ops` to the seeded `RedisOperations` *after* `_initialize()`. It does NOT rebind any staleness-guard handle. If the gate captured `redis_ops` inside `_initialize()`, it would read a different fakeredis server, never see `system:data_stale == "1"`, and the xfail would not flip. Calling `is_data_fresh(self.redis_ops)` inside `run_cycle()` reads the rebound attribute and works. (The unit tests share one fakeredis server between `ops` and the agent, so they work either way — but the integration test only works with call-time reads.)
- **`strict=True` xfail means the marker MUST be removed in the same change.** Once the gate lands, `test_executor_SHOULD_abstain_while_data_stale` XPASSes; with `strict=True`, an XPASS is reported as a FAILURE. Removing the `xfail` decorator (turning it into a plain passing test) is therefore part of the fix, not a follow-up.
- **Shared key, not an HL-namespaced one:** `HLDataPipelineAgent._check_staleness()` writes the shared `system:data_stale` (`hl_data_pipeline.py:176-178`), the same key the Polymarket pipeline writes and the new gate reads. There is no `hl:data_stale`.
- **No regression risk to existing HL e2e tests:** fakeredis starts empty, so `system_data_stale()` returns `None` → `is_data_fresh` → `True` → agents proceed. Existing tests that never set the flag (e.g. `test_hl_unified_pipeline_e2e.py`) are unaffected. Confirm no existing HL test incidentally sets `system:data_stale="1"` before an expected fill.
- **Pattern source to mirror:** `src/agents/executor_agent.py:389-406` (`_data_is_fresh`), `risk_agent.py:170-183`, `ta_agent.py:156-164` — same fail-safe shape, now factored into one helper for the HL trio.
- Track boundary OK: all touched HL files import only from `domain` / `venues` / `redis_layer` / `risk` / `agents` / `config` / `strategy` — never from `contracts`. The new `agents/staleness_gate.py` imports only `redis_layer` and stdlib.
