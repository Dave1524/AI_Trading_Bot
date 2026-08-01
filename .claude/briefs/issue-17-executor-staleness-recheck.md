# Brief: Executor mid-cycle data-staleness recheck (issue #17)
**Spec:** N/A (GitHub issue #17 — executable spec is a committed test)  **Date:** 2026-06-01

## Acceptance criteria
_Copied verbatim from issue #17._

**Summary:** `ExecutorAgent.run_cycle` checks data freshness **once** at the top of the cycle. If `system:data_stale` flips `0->1` mid-cycle (a feed gap detected while the per-market loop is still placing orders), the remaining markets keep trading on data already declared stale.
**Severity:** critical (trades on stale data) · **Track:** shared (Polymarket executor; same staleness theme as the HL gate gap).

**Expected (safe) behavior:**
> Once data is declared stale, stop placing NEW trades immediately: re-check `system:data_stale` before each placement (or abort the remaining loop when staleness becomes observable). The market processed after the flip produces no `paper:position:*` / `trade:pending:*`, and an `executor:decisions` `skip_cycle reason=data_stale` event is recorded. (Settlement of already-open positions may still proceed.)

**Executable spec** — `tests/e2e/test_scenario_data_stale_after_freshness_gate.py` (already committed, merged via PR #19):
- `test_premise_two_markets_both_trade_when_fresh` — harness baseline (both markets fire when fresh). MUST stay green.
- `test_intraloop_stale_flip_DOES_NOT_halt_remaining_market` — characterization, green. Locks in CURRENT (unsafe) behavior; its docstring designates the SHOULD test as the new source of truth once the fix lands.
- `TestDataStaleSetAfterFreshnessGate::test_intraloop_stale_flip_SHOULD_halt_remaining_market` — `xfail(strict=True)`. **Fix is complete when this XPASSes.**

## Root cause (verified against current working-tree source 2026-06-01)
- Staleness gate lives ONLY at the top of `run_cycle` → `_data_is_fresh()` (`src/agents/executor_agent.py:376`, `:389-395`). It now delegates to the shared `is_data_fresh()` (in-flight refactor from issue #15 HL fix, commit d5cbf82 — already in working tree).
- `_run_signal_processing_phase` (`executor_agent.py:442-469`) iterates `cycle_market_ids` calling `_process_market` per market with NO staleness recheck.
- `MarketProcessor.process_market` (`src/executor/market_processor.py:134-168`) never reads `system:data_stale`; its only short-circuits are `_market_already_traded` and `_paper_position_open`.
- The spec test models the concurrent pipeline flip by wrapping `MarketContextReader.collect` for `SECOND_MARKET`: on first collect it sets `system:data_stale="1"` THEN delegates. **Therefore the flip becomes observable only AFTER `collect()` returns** — the recheck MUST be placed after `collect()`, never before it.

## Chosen approach
Inject a freshness-check callable into `MarketProcessor` (consistent with its DI design — "collaborators are injected so the agent remains the single source of truth"). Re-check **immediately after `collect()`** inside `process_market`, before any fusion/placement. On stale, the processor returns a halt signal; the agent breaks the per-market loop and records the cycle-level `skip_cycle/data_stale` decision (cycle-level decisions stay in the agent, market-level in the processor).

Placement is **after `collect()`** (not before-submit) deliberately: it is the earliest point staleness is observable for both the test and production, it aborts before wasted fusion/validation/sizing work, and it halts the remaining cycle even when the current market would otherwise have abstained/rejected (a before-submit check would miss the halt on an abstaining market).

## Files to modify
- `src/executor/market_processor.py`
  - `MarketProcessor.__init__`: add keyword-only param `data_fresh_check: Callable[[], bool]`; store as `self._data_fresh_check`. (Constructor is already `def __init__(self, *, ...)` — keyword-only.) Add `DataFreshCheck = Callable[[], bool]` type alias alongside the existing alias block (~line 65-69) for readability.
  - `process_market`: change return type `None -> bool`. Insert staleness gate immediately after `market_ctx = self._context_reader.collect(market_id)` (line 150):
    ```python
    if not self._data_fresh_check():
        self._logger.warning(
            "[Executor] Data went stale mid-cycle — halting before placing %s", market_id
        )
        return False
    ```
    Convert every existing bare `return` to `return True` (the `_market_already_traded`, `_paper_position_open`, `_is_signal_actionable`-False, `_passes_order_validation`-False, `size is None`, and `not result.success` paths), and add a final `return True` after `_mark_market_traded`. Update the docstring: "Returns `False` ONLY when a mid-cycle data-staleness flip is detected (caller must halt the remaining cycle); `True` in all other cases (traded or per-market skip)."
- `src/agents/executor_agent.py`
  - In the `MarketProcessor(...)` construction (`_initialize_core`, line 236-253) add: `data_fresh_check=lambda: is_data_fresh(self.redis_ops),`. (`is_data_fresh` already imported at line 61; the lambda defers `self.redis_ops` read to call time so a rebind is honored.)
  - `_process_market` (line 538-560): change return type to `bool`; `return self._market_processor.process_market(...)`.
  - `_run_signal_processing_phase` loop (line 458-468): break and record the cycle skip when the processor signals halt:
    ```python
    for market_id in cycle_market_ids:
        if not self._process_market(
            cycle_id=cycle_id, market_id=market_id, now_ts=now_ts,
            risk_state=risk_state, weights=weights, min_conf=min_conf,
            min_buffer_bps=min_buffer_bps, max_slip=max_slip,
        ):
            self._record_decision_event(decision="skip_cycle", reason="data_stale")
            break
    self._flush_metrics(now_ts)
    ```
- `tests/e2e/test_scenario_data_stale_after_freshness_gate.py`
  - Remove `@pytest.mark.xfail(reason=..., strict=True)` from `test_intraloop_stale_flip_SHOULD_halt_remaining_market` so it runs as a normal (now-passing) test.
  - Delete the obsolete characterization test `test_intraloop_stale_flip_DOES_NOT_halt_remaining_market` (it asserts pre-fix behavior — m2 trades, no skip event — which the fix inverts; its own docstring nominates the SHOULD test as the replacement source of truth). Remove the now-unused `pytest` import only if nothing else uses it (the xfail marker is the sole user — confirm before removing).
  - Keep `test_premise_two_markets_both_trade_when_fresh` unchanged.
- `tests/unit/test_executor_market_processor.py`
  - Construction helper (`MarketProcessor(...)`, line 174): add `data_fresh_check=lambda: True,`.
  - Add a focused unit test for the new gate (see Test plan).
- `tests/e2e/test_scenario_partial_fill_then_reject_not_full_reject.py`
  - Construction helper (`MarketProcessor(...)`, line 168): add `data_fresh_check=lambda: True,`.

## Files to create
- None. (New unit coverage is added to the existing `tests/unit/test_executor_market_processor.py`.)

## New interfaces
```
MarketProcessor(..., data_fresh_check: Callable[[], bool])   # new keyword-only ctor param
MarketProcessor.process_market(...) -> bool                   # was -> None; False = halt remaining cycle (mid-cycle staleness), True otherwise
ExecutorAgent._process_market(...) -> bool                    # was -> None; propagates processor result
```
No Redis key, config, or `contracts/` changes. `system:data_stale` and `executor:decisions` schemas unchanged.

## Test plan
- **e2e (acceptance gate)** — `tests/e2e/test_scenario_data_stale_after_freshness_gate.py`:
  - `test_intraloop_stale_flip_SHOULD_halt_remaining_market` must PASS (xfail removed): m2 gets no `paper:position`/`trade:pending`, a `skip_cycle/data_stale` event is recorded, m1 (placed pre-flip) stands.
  - `test_premise_two_markets_both_trade_when_fresh` stays green.
  - Lives in `tests/e2e/` → run via `make test-slow` (or `make test-all`).
- **unit** — `tests/unit/test_executor_market_processor.py` (real collaborators + fakeredis, mock the freshness boundary):
  - New test `test_process_market_halts_on_midcycle_stale`: build processor with `data_fresh_check=lambda: False` (or a stateful lambda that flips after the first call), seed a fully actionable signal (reuse `_make_signal` / existing seed helper so the pipeline would otherwise reach `_submit_order`); assert `process_market(...) is False`, no `paper_position`/`trade_pending` written, `metrics["fill_count"]` unchanged, `counters.orders_opened_this_cycle == 0`, and the processor records NO decision (the agent owns the cycle skip).
  - New assertion `test_process_market_returns_true_on_normal_path`: with `data_fresh_check=lambda: True`, the existing happy path returns `True`.
  - Run via `make test-unit`.

## Do not touch
- `src/agents/staleness_gate.py` — reuse `is_data_fresh()` as-is (no signature change).
- The top-of-cycle `_data_is_fresh()` gate — already correct; do not alter.
- HL agents / `src/venues/` / `src/domain/` — issue is Polymarket-track; do not import venue/domain types into Polymarket files.
- `src/contracts/`, Redis key registry, config schema — no changes.
- `PaperSettlementService` / settlement path — settlement of already-open positions may still proceed; out of scope.
- The unrelated in-flight `apply_overrides(...)` edit in `_run_signal_processing_phase` (working-tree, uncommitted) — leave intact; the loop change sits below it.

## Pre-conditions / notes
- **Working tree already modified** (uncommitted): `src/agents/executor_agent.py` (`_data_is_fresh` now delegates to shared `is_data_fresh`; `apply_overrides` added to `_run_signal_processing_phase`), plus `ta_agent.py`, `risk_agent.py`, `learner_agent.py`, and new untracked unit tests. Build the fix ON TOP of this state — do not revert the `is_data_fresh` refactor; reuse it.
- The executable spec test file already exists and is merged (PR #19, commit cda6845). Do not recreate it — only edit it as described.
- MarketProcessor has exactly 3 construction sites: `executor_agent.py:236` (prod) + 2 test helpers (`tests/unit/test_executor_market_processor.py:174`, `tests/e2e/test_scenario_partial_fill_then_reject_not_full_reject.py:168`). All pass kwargs, so adding a keyword-only param requires updating all three.
- The spec test seeds two markets via `pipeline:active_market_ids` (order-preserving) so `m1` is always processed before `m2`; the flip fires on `collect(m2)`. Recheck position after `collect()` is load-bearing for the test to XPASS.
- Fail-safe contract: `is_data_fresh` returns `False` on a Redis read error too, so a read failure mid-loop also halts — consistent with "any failure → HALT".
- Follow-ups for `/finish`: append issue #17 to `Docs/DOC-009-Lessons_Learned.md`; add the `MarketProcessor.process_market -> bool` + `data_fresh_check` signature change to `memory/interfaces.md`; `gh issue close 17` referencing the commit.
