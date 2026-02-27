# Development Plan: PR E — Executor Resilience: Startup Cleanup of Stale Paper Positions

**PR:** PR E — Executor Resilience: Startup Cleanup of Stale Paper Positions  
**Specs:** SPEC-000, SPEC-004 (paper positions, executor keys)  
**Status:** Ready to implement  
**Date:** 2026-02-26

---

## 1. Overview

Ensure executor restarts cannot be blocked by stale paper positions or `executor:last_trade:*` keys left behind after crashes, while preserving correct behavior during normal runs.

**Goal:** Add a cleanup step on executor startup to clear (or age-out) stale paper positions and last-trade keys. Behavior confined to executor and its paper position tracker.

**ADR:** Executor performs a best-effort sweep of paper positions and last-trade keys at startup, deleting entries older than a threshold (e.g. 2 × `time_horizon_sec`). Rationale: prevents stale state from blocking new trades after crashes. Consequence: in rare cases an in-flight paper position might be forgotten on restart (acceptable in early-stage paper mode).

---

## 2. Scope

### In Scope
- Add cleanup step on executor startup to clear or age-out stale paper positions
- Keys: `paper:position:*`, `executor:last_trade:*`
- New invariant: on executor startup, any paper position older than configured age (e.g. 2 × `time_horizon_sec`) is considered stale and removed

### Out of Scope
- Changes to risk logic, TA, or pipeline
- Production live CLOB positions (paper-mode only)
- Redis schema changes

---

## 3. Prerequisites (Available)

| Component | Status | Location |
|-----------|--------|----------|
| Paper position tracker | ✅ Exists | `src/executor/paper_position_tracker.py` |
| Executor agent | ✅ Exists | `src/agents/executor_agent.py` |
| Config (time_horizon_sec or executor section) | ✅ Exists | `config/defaults.yaml`, `src/config/schema.py` |
| Unit tests (paper position) | ✅ Exists | `tests/unit/test_paper_position_tracker.py` |
| Integration (paper cycle) | ✅ Exists | `tests/integration/test_paper_position_cycle.py` |

---

## 4. Implementation Tasks

### Task 4.1: Understand Current Storage

**Actions:**
- Open `src/executor/paper_position_tracker.py` and identify how timestamps are stored for `paper:position:*` and `executor:last_trade:*`
- Review `src/agents/executor_agent.py` startup (`_initialize` or equivalent) to find the right hook point

**Effort:** 0.25 days

---

### Task 4.2: Design and Implement Cleanup API

**Actions:**
- In `paper_position_tracker.py`, add:
  - `clear_stale_positions(now: float, max_age_sec: int) -> int`
  - Scans `paper:position:*` and `executor:last_trade:*`
  - Parses timestamps, deletes entries older than threshold
  - Returns number of keys deleted (for logging)
- Add config for max age (e.g. `2 * config.executor.time_horizon_sec` or dedicated `stale_position_max_age_sec`)

**Effort:** 0.5 days

---

### Task 4.3: Wire Cleanup into Executor Startup

**Actions:**
- In `ExecutorAgent._initialize()` (or equivalent), before starting the main loop:
  - Compute `max_age_sec` from config
  - Call `clear_stale_positions(now, max_age_sec)`
  - Log how many stale entries were removed

**Effort:** 0.25 days

---

### Task 4.4: Unit Tests for Cleanup

**File:** `tests/unit/test_paper_position_tracker.py` or `tests/unit/test_paper_position_cleanup.py`

**Actions:**
- Seed fakeredis with a mix of fresh and old `paper:position:*` and `executor:last_trade:*` keys
- Call `clear_stale_positions` and assert:
  - Only old keys are deleted
  - Fresh keys remain
  - Return value matches deleted count

**Effort:** 0.5 days

---

### Task 4.5: Integration Test (Restart Scenario)

**File:** `tests/integration/test_paper_position_cycle.py`

**Actions:**
- Simulate a cycle that leaves positions open
- Simulate crash by not running close-out
- Restart executor (new instance) and assert it can place new trades (not blocked by stale keys)

**Effort:** 0.5 days

---

## 5. Acceptance Criteria (Invariants)

| AC | Description |
|----|-------------|
| AC-01 | Executor startup always attempts a cleanup sweep |
| AC-02 | After cleanup, no stale `paper:position:*` or `executor:last_trade:*` keys older than the threshold remain |
| AC-03 | Fresh positions (from immediately prior healthy runs) are not deleted in normal restarts |

---

## 6. Tests (Mandatory)

| Type | Location |
|------|----------|
| Unit | `tests/unit/test_paper_position_cleanup.py` or equivalent in `test_paper_position_tracker.py` — correct deletion behavior |
| Integration | Extended `tests/integration/test_paper_position_cycle.py` — restart scenario |

---

## 7. Risks & Rollback

| Risk | Detection | Rollback |
|------|-----------|----------|
| Over-aggressive cleanup deletes positions from a “warm restart” | Integration test and log inspection | Temporarily disable cleanup call in executor startup (feature flag) while keeping helper code |

---

## 8. Timeline & Effort

| Task | Effort | Dependencies |
|------|--------|--------------|
| 4.1 Understand storage | 0.25 days | - |
| 4.2 Cleanup API | 0.5 days | 4.1 |
| 4.3 Wire into startup | 0.25 days | 4.2 |
| 4.4 Unit tests | 0.5 days | 4.2 |
| 4.5 Integration test | 0.5 days | 4.3 |

**Total Effort:** ~2 days

---

## 9. Success Criteria

- Cleanup runs on every executor startup
- Stale keys older than threshold are removed; fresh keys remain
- Integration test passes for restart-after-crash scenario
- All existing tests still pass

---

## 10. Next Steps After Completion

- Update `Docs/DOC-004-Development_Plan.md` §5
- Add to `Docs/DOC-009-Lessons_Learned.md` if applicable
- Proceed to PR F or other PRs as prioritized

---

**Ready to implement.** ✅
