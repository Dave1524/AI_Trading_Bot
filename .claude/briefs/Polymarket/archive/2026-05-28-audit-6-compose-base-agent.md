# Brief: Compose BaseAgent — extract concerns as standalone collaborators (Audit #6)
**Spec:** Audit-2026-05-19 §2 (god-file: `base.py`) — [issue #6](https://github.com/Dave1524/AI_Trading_Bot/issues/6) **Date:** 2026-05-28

## Acceptance criteria
Copied verbatim from [issue #6](https://github.com/Dave1524/AI_Trading_Bot/issues/6):

- [ ] `base.py` contains only lifecycle orchestration — ≤ 100 LOC
- [ ] Each concern (heartbeat, latency guard, safe-state, signal handling) is independently defined and testable
- [ ] Agents opt into only the concerns they actually need
- [ ] No agent carries machinery it does not use
- [ ] All agent tests pass

## Files to modify
- [src/agents/base.py](src/agents/base.py) — shrink from 280 → ≤100 LOC. Keep: `__init__` (name, config, redis_client, redis_ops, status, `_running`, `_shutdown_event`), `status` property, abstract `_initialize` / `_run_loop` / `_cleanup`, `start()` / `stop()` orchestration, `_install_signal_handlers` + `_signal_handler`. **Delete**: `_start_heartbeat` / `_stop_heartbeat` / `_heartbeat_loop` (move to `HeartbeatPublisher`), `_check_redis_health` / `_pause` / `_resume` / `_wait_for_redis` (move to `RedisHealthGuard`), `_check_latency_budget` (move to `LatencyGuard`), `_enter_safe_state` (move to `SafeStateManager`), `_run_loop` default implementation + `_get_cycle_interval_sec` + `_sleep_remaining` (move to `SyncCycleLoop`), `metrics:latency:cycle` write (move to `CycleLatencyRecorder`), `get_current_weights` + `COLD_START_WEIGHTS` (delete — dead code; only callers are `tests/unit/test_base_agent.py`). `run_cycle` is no longer an abstract method on `BaseAgent` — it becomes a contract owned by the sync-loop wiring instead (async agents that override `_run_loop` never had a useful `run_cycle` anyway).
- [src/agents/ta_agent.py](src/agents/ta_agent.py) — in `__init__`, construct `HeartbeatPublisher`, `SafeStateManager`, `RedisHealthGuard`, `LatencyGuard`, `CycleLatencyRecorder`, `SyncCycleLoop` and store them on `self`. Implement `_run_loop` as `self._sync_loop.run()`. Wire `start()` to also call `self._heartbeat.start()` (and `stop()` to call `self._heartbeat.stop()`).
- [src/agents/risk_agent.py](src/agents/risk_agent.py) — same shape as `ta_agent.py`.
- [src/agents/executor_agent.py](src/agents/executor_agent.py) — same shape as `ta_agent.py`. Keep the existing `_get_cycle_interval_sec` override (paper-mode interval) — pass it as the `interval_sec_callable` arg to `SyncCycleLoop`.
- [src/agents/narrative_agent.py](src/agents/narrative_agent.py) — construct only `HeartbeatPublisher` + `SafeStateManager`. Keep the custom `_run_loop` exactly as it is (async 30 s loop, no critical-path latency). Wire `start()` / `stop()` to manage heartbeat lifecycle. Replace any inline `_enter_safe_state(...)` call with `self._safe_state.enter(...)`.
- [src/agents/learner_agent.py](src/agents/learner_agent.py) — construct only `HeartbeatPublisher` + `SafeStateManager`. Keep custom `_run_loop`. Replace `_enter_safe_state` calls with `self._safe_state.enter`. Leave `_get_current_weights` (the agent's own private `LearnerWeights`-typed reader) untouched — it's a different method from the deleted `BaseAgent.get_current_weights`.
- [src/agents/strategist_agent.py](src/agents/strategist_agent.py) — same as `narrative_agent.py` and `learner_agent.py`: heartbeat + safe-state only, custom `_run_loop` preserved.
- [src/agents/hl_data_pipeline.py](src/agents/hl_data_pipeline.py) — construct `HeartbeatPublisher` + `SafeStateManager` + `RedisHealthGuard` + `SyncCycleLoop`. **Do not** wire `LatencyGuard` or `CycleLatencyRecorder` — HL has its own per-stage `LatencyTracker` from `monitoring/latency.py` writing to `hl:latency:{stage}` (this is the "executor-only machinery" the audit calls out — Polymarket cycle latency tracking is meaningless for HL agents). Keep the existing `_get_cycle_interval_sec` override and pass it through.
- [src/agents/hl_ta_agent.py](src/agents/hl_ta_agent.py) — same as `hl_data_pipeline.py`: HB + safe-state + redis-health + sync-loop only. Keep `_get_cycle_interval_sec` override.
- [src/agents/hl_risk_agent.py](src/agents/hl_risk_agent.py) — same as `hl_data_pipeline.py`.
- [src/agents/hl_executor_agent.py](src/agents/hl_executor_agent.py) — same as `hl_data_pipeline.py`.
- [src/agents/hl_agent.py](src/agents/hl_agent.py) — legacy monolith (tracked separately as Audit #14). Mirror the same compose-not-inherit pattern: construct `HeartbeatPublisher` + `SafeStateManager` + `RedisHealthGuard` + `SyncCycleLoop` so its `_run_loop` no longer calls deleted BaseAgent methods. Minimal change — do not rewrite the agent body. Marked for removal by #14 once decomposed stack is prod-verified.
- [tests/unit/test_base_agent.py](tests/unit/test_base_agent.py) — slim down to lifecycle only (~7 tests). Delete: `TestHeartbeat`, `TestLatencyGuard`, `TestSafeState`, `TestColdStartWeights`, `TestRedisHealthCheck`, `test_run_loop_redis_health_fail_pauses_and_resumes`. Keep: `test_initial_status`, `test_start_runs_cycles`, `test_stop_is_idempotent`, `test_init_failure_enters_safe_state` (adjust assertions — see §"Behavior change" below), `test_signal_handler_sets_shutdown`. Update `MockAgent` to implement `_run_loop` (no longer inherits a default).

## Files to create

### Concern modules (`src/agents/concerns/`)
- `src/agents/concerns/__init__.py` — package marker. Re-exports the 6 concern classes for `from agents.concerns import HeartbeatPublisher, …` convenience.
- `src/agents/concerns/heartbeat.py` — `HeartbeatPublisher(agent_name: str, redis_ops: RedisOperations, status_callback: Callable[[], AgentStatus], interval_sec: float, ttl_sec: int)`. Methods: `.start() → None` (spawns daemon thread), `.stop() → None` (joins with 2 s timeout). Internal: `_thread: Thread | None`, `_stop_event: threading.Event`, `_loop()` writes `json.dumps({status, timestamp, agent})` to `system_health(agent_name)` every `interval_sec`. Failure to write → `logger.warning` (best-effort, never raises).
- `src/agents/concerns/safe_state.py` — `SafeStateManager(agent_name: str, redis_ops: RedisOperations, ttl_sec: int)`. Method: `.enter(reason: str) → None` — writes `json.dumps({status: "HALTED", timestamp, agent, reason})` to `system_health(agent_name)` with the given TTL. `logger.critical([{agent}] SAFE STATE entered — reason: {reason})`. Best-effort Redis write (try/except → pass).
- `src/agents/concerns/latency_guard.py` — `LatencyGuard(agent_name: str, budget_ms: int)`. Method: `.check(cycle_start: float) → bool` — returns `True` if `elapsed_ms(cycle_start) <= budget_ms`, else logs `[{agent}] Latency {ms:.1f}ms exceeds budget {budget}ms — abstaining` and returns `False`. Pure compute; no Redis.
- `src/agents/concerns/redis_health.py` — `RedisHealthGuard(agent_name: str, redis_client: RedisClient, base_delay_sec: float, max_delay_sec: float)`. Methods: `.is_healthy() → bool` (calls `redis_client.ping()`), `.wait_until_reconnected(shutdown_event: threading.Event) → bool` (returns `True` on successful reconnect, `False` if shutdown happened first; uses `redis_client.reconnect(base_delay, max_delay)` per iteration). Internally manages no thread — caller invokes from its own loop.
- `src/agents/concerns/cycle_latency.py` — `CycleLatencyRecorder(redis_ops: RedisOperations, agent_name: str, sla_ms: int = 500)`. Method: `.record(cycle_start: float) → None` — appends `int(elapsed_ms(cycle_start))` to `metrics_latency_cycle()` sorted set (score = `time.time()`), trims to 1000 entries; emits `logger.warning([{agent}] event=sla_breach latency_ms={ms})` when over `sla_ms`. Best-effort Redis write (try/except → warning).
- `src/agents/concerns/sync_cycle_loop.py` — `SyncCycleLoop(agent_name: str, shutdown_event: threading.Event, run_cycle: Callable[[], None], interval_sec_callable: Callable[[], float], safe_state: SafeStateManager, redis_health: RedisHealthGuard | None = None, latency_guard: LatencyGuard | None = None, cycle_recorder: CycleLatencyRecorder | None = None, running_callback: Callable[[], bool] | None = None)`. Method: `.run() → None` — the standard cycle loop: `while not shutdown_event.is_set() and (running_callback is None or running_callback())`: (1) if `redis_health` and not `is_healthy()`, set status PAUSED via `_status_callback`, call `wait_until_reconnected(shutdown_event)`, restore RUNNING, continue; (2) if `latency_guard` and not `check(cycle_start)`, sleep remaining and continue; (3) `run_cycle()` (on exception → `safe_state.enter(f"cycle_error: {e}")` and break); (4) if `cycle_recorder`, `record(cycle_start)`; (5) `_sleep_remaining(cycle_start)`. The `_status_callback` for PAUSE/RESUME is supplied via a tuple param `pause_resume_callbacks: tuple[Callable[[], None], Callable[[], None]] | None` so the loop doesn't reach into the agent's status field directly. `_sleep_remaining(cycle_start)` waits on `shutdown_event` for `interval_sec_callable() - elapsed`.

### Concern tests (`tests/unit/`)
- `tests/unit/test_concerns_heartbeat.py` — `HeartbeatPublisher` writes the JSON payload, fires every interval, stops cleanly. Mock `status_callback` to return varying statuses across writes. Mock `redis_ops.string_set` to record calls. Use `time.sleep(0.05)` + short `interval_sec` to drive the loop. Assert: payload structure (`status`, `timestamp`, `agent` keys), key = `system_health(name)`, TTL passed through, `start()` is idempotent (calling twice doesn't spawn two threads), `stop()` joins even if loop is mid-sleep, write failures log a warning but never raise. ~8 tests.
- `tests/unit/test_concerns_safe_state.py` — `SafeStateManager.enter(reason)` writes the HALTED payload with reason; logs `logger.critical`; tolerates Redis failure. ~4 tests including `caplog` assertion on the critical message and a Redis-raises-on-set tolerance test.
- `tests/unit/test_concerns_latency_guard.py` — `check(cycle_start)` returns True under budget, False over budget; over-budget logs warning. `it.each`-equivalent (`pytest.parametrize`) over (elapsed_ms, budget_ms, expected) tuples — 4-5 cases. ~5 tests.
- `tests/unit/test_concerns_redis_health.py` — `is_healthy` reflects `ping()` outcome; `wait_until_reconnected` returns True when reconnect succeeds, False when shutdown event fires first. Use a fake `RedisClient` with controllable `ping`/`reconnect`. ~6 tests.
- `tests/unit/test_concerns_cycle_latency.py` — `record()` appends the elapsed ms to `metrics:latency:cycle`, trims to 1000, logs `sla_breach` warning over SLA, no-ops on Redis failure. Use `fakeredis` via the existing `redis_ops` fixture from `tests/conftest.py`. ~5 tests.
- `tests/unit/test_concerns_sync_cycle_loop.py` — the orchestration: happy-path cycles call `run_cycle` repeatedly; Redis-health fail triggers pause/wait/resume callbacks and skips the cycle; latency-guard fail skips `run_cycle` and `cycle_recorder.record`; `run_cycle` raising → `safe_state.enter` called with `cycle_error: ...` and loop exits; shutdown event mid-sleep exits cleanly; `interval_sec_callable` is invoked each cycle (verifies the executor's paper-mode override path). Use a `CountingCycle` callable to drive bounded iterations. ~8 tests.

## New interfaces

Concern modules (`src/agents/concerns/`):
```
HeartbeatPublisher(agent_name, redis_ops, status_callback, interval_sec, ttl_sec)
  .start() → None
  .stop() → None

SafeStateManager(agent_name, redis_ops, ttl_sec)
  .enter(reason: str) → None

LatencyGuard(agent_name, budget_ms)
  .check(cycle_start: float) → bool

RedisHealthGuard(agent_name, redis_client, base_delay_sec, max_delay_sec)
  .is_healthy() → bool
  .wait_until_reconnected(shutdown_event: threading.Event) → bool

CycleLatencyRecorder(redis_ops, agent_name, sla_ms: int = 500)
  .record(cycle_start: float) → None

SyncCycleLoop(agent_name, shutdown_event, run_cycle, interval_sec_callable, safe_state,
              redis_health=None, latency_guard=None, cycle_recorder=None,
              running_callback=None, pause_resume_callbacks=None)
  .run() → None
```

BaseAgent (slimmed):
```
BaseAgent(name: str, config: GlobalConfig, redis_client: RedisClient)
  .status → AgentStatus
  .start() → None
  .stop() → None
  abstract _initialize() → None
  abstract _run_loop() → None
  abstract _cleanup() → None
  # removed: _check_redis_health, _pause, _resume, _wait_for_redis, _check_latency_budget,
  # _enter_safe_state, _start_heartbeat, _stop_heartbeat, _heartbeat_loop,
  # _get_cycle_interval_sec, _sleep_remaining, get_current_weights, COLD_START_WEIGHTS
```

Each agent subclass gains explicit fields (composition over inheritance):
```
# Polymarket sync (TA, Risk, Executor)
self._heartbeat: HeartbeatPublisher
self._safe_state: SafeStateManager
self._redis_health: RedisHealthGuard
self._latency_guard: LatencyGuard
self._cycle_recorder: CycleLatencyRecorder
self._sync_loop: SyncCycleLoop

# Polymarket async (Narrative, Learner, Strategist)
self._heartbeat: HeartbeatPublisher
self._safe_state: SafeStateManager
# custom _run_loop preserved

# HL sync (HLDataPipeline, HLTAAgent, HLRiskAgent, HLExecutorAgent, plus legacy HLTradingAgent)
self._heartbeat: HeartbeatPublisher
self._safe_state: SafeStateManager
self._redis_health: RedisHealthGuard
self._sync_loop: SyncCycleLoop
# NO latency_guard, NO cycle_recorder — HL has hl:latency:{stage} via monitoring/latency.py
```

## Test plan

Drive everything through `make test-unit` (fast) then `make test` (full + integration) before declaring done.

**New unit tests** (concerns — independently testable per AC):
- `tests/unit/test_concerns_heartbeat.py`
- `tests/unit/test_concerns_safe_state.py`
- `tests/unit/test_concerns_latency_guard.py`
- `tests/unit/test_concerns_redis_health.py`
- `tests/unit/test_concerns_cycle_latency.py`
- `tests/unit/test_concerns_sync_cycle_loop.py`

**Updated unit tests**:
- `tests/unit/test_base_agent.py` — slimmed; lifecycle + signal handler only.

**Behavior-parity gates** (must pass unchanged — these are the contract):
- `tests/integration/test_executor_agent.py` (6 tests covering risk veto / data-stale skip / paper-mode adapter etc.)
- `tests/integration/test_ta_agent.py` (if it exists)
- `tests/integration/test_*_agent*.py` — any agent integration test must pass without modification. This is the "all agent tests pass" AC.
- HL unit tests (`tests/unit/test_hl_*.py`) — none should change.

**Module mocking pattern**: use `tests/conftest.py`'s existing `redis_ops` fixture (fakeredis-backed) for concerns that touch Redis. For `HeartbeatPublisher` thread tests, use very short `interval_sec` (0.01) and assert via mock spy on `redis_ops.string_set`. Never use `time.sleep > 0.2` in concern tests — use the stop event to drive completion.

## Do not touch
- `frontend/` — pure backend refactor.
- `src/dashboard_api/` — no API changes; the `/api/metrics/latency/stats` endpoint still reads `metrics:latency:cycle` and the keys remain wire-compatible (Polymarket sync agents continue to write via `CycleLatencyRecorder`).
- `src/redis_layer/keys.py` — no new keys; reuse existing `system_health`, `metrics_latency_cycle`, `learner_weights_current`. The `learner_weights_current` reference moves out of `base.py` entirely (deleted via `get_current_weights` removal).
- `src/monitoring/latency.py` — HL's per-stage `LatencyTracker` is separate; this PR does not unify the two systems.
- `src/agents/hl_agent.py` body beyond the 4-line `__init__` compose + `_run_loop` rewire — the file is marked for removal by Audit #14.
- `CLAUDE.md` "Cold start weights: TA=1.0, Narrative=0, Learner=0" doctrine — still authoritative even though `BaseAgent.COLD_START_WEIGHTS` is removed (the constant was unused dead code; the rule lives in CLAUDE.md and is enforced by `learner_agent.py`'s own private `_get_current_weights`).

## Pre-conditions / notes
- **Confirmed dead code**: `BaseAgent.get_current_weights()` and `COLD_START_WEIGHTS` are referenced only by `tests/unit/test_base_agent.py` — zero production callers. Verified via `grep -rnE "get_current_weights|COLD_START_WEIGHTS" src/ tests/`. The `learner_agent.py` reference is its own private `_get_current_weights` (different signature, returns `LearnerWeights`, not `dict[str, float]`).
- **All 10 BaseAgent subclasses**: `TechnicalAnalystAgent`, `RiskManagerAgent`, `ExecutorAgent`, `NarrativeDetectionAgent`, `MetaLearnerAgent`, `StrategistAgent`, `HLDataPipelineAgent`, `HLTAAgent`, `HLRiskAgent`, `HLExecutorAgent`, plus the legacy `HLTradingAgent` (`src/agents/hl_agent.py`, retire-pending #14).
- **`_run_loop` override pattern**: `NarrativeDetectionAgent` (line 180), `MetaLearnerAgent` (line 294), `StrategistAgent` (line 124) all override `_run_loop` entirely today. After the refactor, they continue to own their loops — they just call `self._heartbeat.start()` / `.stop()` from their `start()` / `stop()` overrides and use `self._safe_state.enter(...)` on failure.
- **`_get_cycle_interval_sec` override pattern**: `ExecutorAgent`, `HLDataPipelineAgent`, `HLTAAgent`, `HLRiskAgent`, `HLExecutorAgent` all override this for paper-mode / HL-specific intervals. After the refactor, the override stays on the agent class as a method, and the agent passes `self._get_cycle_interval_sec` as the `interval_sec_callable` arg to `SyncCycleLoop`.
- **Behavior change to land deliberately — init-failure heartbeat write**: the current `BaseAgent.start()` calls `_enter_safe_state(f"init_failure: {e}")` if `_initialize` raises, which writes a HALTED heartbeat to `system:health:{agent}`. In the refactor, `BaseAgent.start()` only sets `_status = HALTED` (in-process) — the Redis write is the agent's choice. Each sync agent's `_initialize` should wrap its body in `try/except` and call `self._safe_state.enter("init_failure: ...")` to preserve the wire shape. Document this in `Docs/DOC-009-Lessons_Learned.md` during `/finish`. Test parity: `test_init_failure_enters_safe_state` in `test_base_agent.py` is updated to assert on in-process status only; a new test in `test_concerns_safe_state.py` covers the Redis write path with an explicit `.enter()` call.
- **Behavior change to land deliberately — HL agents no longer write `metrics:latency:cycle`**: today, every BaseAgent subclass writes to `metrics:latency:cycle` after each cycle via the inherited `_run_loop`. HL agents pollute this Polymarket-only sorted set with HL cycle latencies, conflating the two tracks in the Polymarket dashboard's `/api/metrics/latency/stats`. After the refactor, HL agents stop writing there (since `CycleLatencyRecorder` is not wired). HL latency is observable via `hl:latency:{stage}` (already shipped by HL-PR-14) and `/api/hl/metrics/latency/summary`. Net: the Polymarket dashboard's cycle-latency P95 will drop (HL noise removed); HL dashboard unchanged. Flag this in DOC-009 and confirm no integration test asserts on the conflated values.
- **`_running` vs `_shutdown_event`**: both currently exist; `_run_loop` reads `self._running and not self._shutdown_event.is_set()`. Keep both for backwards compat — the async-loop subclasses (`Narrative`, `Learner`, `Strategist`) read `self._running` from their custom loops. The `SyncCycleLoop` accepts `running_callback=lambda: self._running` so the same gate works.
- **Heartbeat lifecycle**: previously implicit (started in `BaseAgent.start` after `_initialize`). After refactor: each subclass's `start()` calls `super().start()` and then `self._heartbeat.start()` (or the heartbeat starts as part of `_initialize`). For symmetry and to keep `start()` callers simple, the recommended pattern is: subclass `__init__` constructs the heartbeat, subclass `_initialize` ends with `self._heartbeat.start()` (or BaseAgent.start calls a hook). The brief picks: **subclasses start/stop heartbeat from their own `start()`/`stop()` overrides** — explicit opt-in. The 7 sync agents all need 4 lines: `def start(self): super().start(); self._heartbeat.start()` and `def stop(self): self._heartbeat.stop(); super().stop()` — small price for "no agent carries machinery it does not use" being literally true.
- **PYTHONPATH**: tests run via `make test-unit` / `make test` which set `PYTHONPATH=src` — concerns import as `from agents.concerns.heartbeat import HeartbeatPublisher`. The `agents.concerns` package needs an `__init__.py` (per Python's import system) — its content is the re-export of the 6 classes.
- **Coding standards reminders** (from `~/.claude` shared plugin): SOLID with SRP/DIP emphasis; one concept per file (each concern in its own file); single level of abstraction per function; constructor parameter properties (`self._x = x` in `__init__`); private/protected fields prefixed `_`; co-located concerns/tests is acceptable here BUT the project's repo-specific override puts backend tests in `tests/unit/` parallel tree (CLAUDE.md "Backend tests live in `tests/unit/` parallel tree — intentional, do not migrate") — so concern tests live in `tests/unit/test_concerns_*.py`, not next to the concern source.
- **Atomic commits**: per the universal standards, ideally each concern + its test lands in its own commit (6 concern commits), then a single commit migrates all 10 agents + base.py. For this brief, one final commit is acceptable since the dependency graph (concerns → agents → base.py) makes mid-stack commits non-runnable. Bundle all changes into the `/finish` commit; document this in the commit message.
