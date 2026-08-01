# Brief: Audit — Remove cross-track import in Polymarket executor_agent.py
**Spec:** N/A (audit issue #3)  **Date:** 2026-05-20

## Acceptance criteria
- `src/agents/executor_agent.py` has zero imports from HL-specific modules (no `agents.hl_*`, no `venues.hyperliquid.*`, no `domain.*` HL types).
- HL execution is driven exclusively by the HL process (`scripts/run_hl.py`) and/or the venue-neutral adapter layer in `src/adapters/`. The Polymarket `ExecutorAgent` does NOT instantiate, hold, or dispatch into `HLExecutorAgent`.
- `make lint` clean.
- `make test` (Polymarket) and `make test-hl` (HL) both pass.
- `make test-unit` passes.
- `grep -nE "hl_executor|HLExecutorAgent|hyperliquid|venues.hyperliquid" src/agents/executor_agent.py` returns empty.

## Confirmed current state (verified, 2026-05-20)
- `src/agents/executor_agent.py:64` imports `from agents.hl_executor_agent import HLExecutorAgent` — direct cross-track import.
- `src/agents/executor_agent.py:106` accepts `hl_executor: HLExecutorAgent | None = None` in `__init__`.
- `src/agents/executor_agent.py:111` stores `self._hl_executor = hl_executor`.
- `src/agents/executor_agent.py:411-412` dispatches `self._hl_executor.run_cycle()` when `hyperliquid` is in `config.trading.venues` and a delegate was passed.
- `src/agents/executor_agent.py:294-296,302-307,370` branch on `hl_venue = "hyperliquid" in venues` — these branches exist solely to coordinate the in-process HL delegate.
- `scripts/run_agent.py:84` constructs `ExecutorAgent(config, redis_client, storage_db=storage_db)` — does NOT pass `hl_executor`. Production wiring already does not use the delegate; the import + field are dead in practice but still violate the boundary.
- `scripts/run_hl.py:194,209,218` already runs `HLExecutorAgent` as an independent thread inside the HL process. The decomposed HL stack (see CLAUDE.md "Hyperliquid Stack Operator Notes") is the canonical path.
- `tests/unit/test_executor_agent_venue_routing.py` is the ONLY file that exercises the `hl_executor=` parameter (lines 15, 24, 37, 59). Two tests will be removed or simplified once the parameter is gone.
- `src/adapters/venue_router.py` (`VenueExecutionRouter.submit(order: UnifiedOrder)`) is the venue-neutral dispatch point. Polymarket already registers itself there (`executor_agent.py:175-177`). Today no HL `ExecutionAdapter` is registered against this router — and none needs to be, because HL runs as its own pipeline. The router stays as-is; we just stop pretending the Poly executor co-drives HL.

## Files to modify
- `src/agents/executor_agent.py`:
  - Remove line 64: `from agents.hl_executor_agent import HLExecutorAgent`.
  - Remove `hl_executor: HLExecutorAgent | None = None` from `__init__` signature.
  - Remove `self._hl_executor = hl_executor` assignment.
  - Remove `hl_venue = "hyperliquid" in venues` local in `run_cycle()` and all branches that read it:
    - The `if not lc_ok and not hl_venue: return` simplifies to `if not lc_ok: return` (line 302-303).
    - Delete the `if not lc_ok and hl_venue: logger.info("...HL may still run")` branch (304-307) — Poly executor no longer co-runs HL.
    - In the risk-veto branch, delete `if not hl_venue: return` (370) — keep the unconditional `return` (risk veto always blocks).
    - Delete the entire bottom block `if hl_venue and self._hl_executor is not None: self._hl_executor.run_cycle()` (411-412).
  - Keep `VenueExecutionRouter` registration for `polymarket` as-is (line 173-177).
- `tests/unit/test_executor_agent_venue_routing.py`:
  - Delete `test_dual_venue_lifecycle_blocked_still_calls_hl_delegate` (no longer applicable — HL is a separate process).
  - Update remaining tests to remove the `hl_executor=...` kwarg from every `ExecutorAgent(...)` call.
  - In `test_polymarket_only_lifecycle_blocked_no_hl`, remove the `hl = MagicMock()` and `hl.run_cycle.assert_not_called()` lines — the test now simply asserts that `run_cycle()` returns without exception when lifecycle is blocked. If that leaves it identical to `test_hl_only_skips_polymarket_risk_path`, delete the redundant test.
  - In `test_hl_only_skips_polymarket_risk_path`: the test's intent ("when only HL is enabled, the Poly executor does nothing") is still valid — keep it as a sanity test that `ExecutorAgent` is a no-op for an HL-only `venues` config.
  - Update the module docstring on line 1 from "ExecutorAgent trading.venues + optional HL delegate — Phase 5" to reflect that the HL delegate path is removed.

## Files to create
None.

## New interfaces
None — pure removal. The `ExecutorAgent.__init__` signature shrinks by one optional parameter; no new method or class is introduced.

## Test plan
- `make lint` — must pass.
- `make test-unit` — must pass. Specifically, `tests/unit/test_executor_agent_venue_routing.py` and any test that imports `ExecutorAgent`.
- `make test` (Polymarket suite) — must pass.
- `make test-hl` — must pass (no changes to HL code expected; this verifies the HL process still works independently).
- Grep check (verifies the boundary): `grep -nE "hl_executor|HLExecutorAgent|hyperliquid|venues.hyperliquid" src/agents/executor_agent.py` returns empty.
- Optional smoke: `python scripts/run_agent.py executor` boots without error; `python scripts/run_hl.py --fully-decomposed` (or via `start_hl.sh`) still runs the HL pipeline end-to-end.

## Do not touch
- `src/agents/hl_executor_agent.py` — unchanged; HL executor still runs from `scripts/run_hl.py`.
- `src/adapters/*` — unchanged. The router is already venue-neutral and ready to host any future HL adapter; this brief does NOT add one.
- `scripts/run_hl.py` — unchanged.
- `scripts/run_agent.py` — already correct (does not pass `hl_executor`), no edits needed.
- Other agents — boundary violation is scoped to this one file.

## Pre-conditions / notes
- Track-boundary rule (CLAUDE.md): "HL code must NOT import from `src/contracts/`" and "Polymarket code must NOT import from `src/venues/`". The same intent forbids Polymarket from importing `agents.hl_*`.
- This is a deletion / simplification — no replacement abstraction required. The audit-issue phrase "HL execution routed through the existing venue-neutral adapter layer" is satisfied by the current architecture (HL has its own process; the `VenueExecutionRouter` is the documented dispatch point should anyone need cross-venue routing later). Do NOT add a new HL `ExecutionAdapter` to satisfy this brief — that would be speculative; the audit issue is about removing the violation, not adding a wrapper.
- Single atomic commit — title: `refactor(executor): drop HLExecutorAgent import + delegate; HL runs in its own process`.
- Reference ADR-005 (decompose HLTradingAgent) in the commit body — the cross-track import is a leftover from the pre-decomposed era.
