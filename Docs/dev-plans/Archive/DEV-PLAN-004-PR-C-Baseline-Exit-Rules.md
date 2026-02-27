# Development Plan: PR C — Trade Safety: Baseline Exit Rules

**PR:** PR C — Trade Safety: Baseline Exit Rules  
**Specs:** SPEC-004, Signal contract (Strategy PRD §2)  
**Status:** Ready to implement  
**Date:** 2026-02-26

---

## 1. Overview

Ensure baseline TA fallback signals have sane exit rules (time-based and simple invalidations) so trades cannot hang indefinitely or only exit at full horizon in unsafe ways.

**Goal:** Update baseline TA signal construction so every baseline signal has non-zero `time_in_trade_exit_sec` and at least one invalidation condition (e.g. strong price move against position).

**ADR:** Baseline fallback uses a simple, conservative set of invalidations largely mirroring playbook defaults (shorter time-in-trade, basic adverse-move stop). Rationale: avoid trades that only close at full horizon with no invalidation, consistent with SPEC-004 safety guarantees.

---

## 2. Scope

### In Scope
- Update baseline TA signal construction in `src/agents/ta_signal_builder.py`
- Use `InvalidationRules` from `src/contracts/signal.py` to encode time- and condition-based exits
- Add unit tests around baseline signal invalidations

### Out of Scope
- Changing playbook-specific exit rules (which already use 120s, etc.)
- Risk Manager stop-loss and exposure logic
- Executor implementation (other than consuming updated contracts as-is)

---

## 3. Prerequisites (Available)

| Component | Status | Location |
|-----------|--------|----------|
| InvalidationRules contract | ✅ Ready | `src/contracts/signal.py` |
| StrategySignal contract | ✅ Ready | `src/contracts/signal.py` |
| TA signal builder | ✅ Exists | `src/agents/ta_signal_builder.py` |
| Paper position tracker / executor cycle tests | ✅ Ready | `tests/unit/test_paper_position_tracker.py`, `tests/integration/test_paper_position_cycle.py` |

---

## 4. Implementation Tasks

### Task 4.1: Review Contracts and Builder

**Actions:**
- Open `src/contracts/signal.py` and confirm `InvalidationRules` fields: `time_in_trade_exit_sec`, `price_below`, `price_above`, etc.
- Inspect `src/agents/ta_signal_builder.py` for where baseline signals are created (code path noted in snag list).

**Effort:** 0.25 days

---

### Task 4.2: Design Baseline Invalidations

**Decisions:**
- Default `time_in_trade_exit_sec = 120`
- One or two simple invalidation flags (e.g. “strong opposite move” or “break below invalidation level”)
- Ensure defaults fit SPEC-004 expectations and do not conflict with Risk-based exits

**Effort:** 0.25 days

---

### Task 4.3: Implement New Defaults in Signal Builder

**Actions:**
- Update baseline signal creation in `ta_signal_builder.py` to construct `InvalidationRules` with:
  - `time_in_trade_exit_sec = 120`
  - At least one invalidation (e.g. `price_below` / `price_above` or equivalent)
- Leave playbook signal paths untouched.

**Effort:** 0.5 days

---

### Task 4.4: Unit Tests for Baseline Invalidations

**File:** `tests/unit/test_ta_signal_builder_baseline.py` (create or extend)

**Key Tests:**
```python
def test_baseline_signal_has_nonzero_time_in_trade_exit():
    """Baseline signal invalidations.time_in_trade_exit_sec > 0."""

def test_baseline_signal_invalidation_flags_set():
    """Baseline signal has at least one invalidation condition set."""
```

- Use dummy inputs; tests must be independent of runtime market data.

**Effort:** 0.5 days

---

### Task 4.5: Verify End-to-End Behavior

**Actions:**
- Run `make test` with focus on:
  - `tests/unit/test_paper_position_tracker.py`
  - `tests/integration/test_paper_position_cycle.py`
- Confirm trades exit according to updated rules in paper-trade simulation.

**Effort:** 0.25 days

---

## 5. Acceptance Criteria (Invariants)

| AC | Description |
|----|-------------|
| AC-01 | Every baseline signal emitted by `ta_signal_builder` has `invalidations.time_in_trade_exit_sec > 0` |
| AC-02 | In a paper-trade simulation, trades opened by baseline signals cannot remain open beyond the configured exit time without being closed or invalidated |

---

## 6. Tests (Mandatory)

| Type | Location |
|------|----------|
| Unit | `tests/unit/test_ta_signal_builder_baseline.py` |
| Integration | Reuse existing paper position / executor cycle tests; no new integration suite required |

---

## 7. Risks & Rollback

| Risk | Detection | Rollback |
|------|-----------|----------|
| Too aggressive exits → reduced sample size or missed recoveries | Integration tests / simple backtests show dramatically fewer completed trades | Revert `ta_signal_builder` changes while leaving contracts/tests; or dial parameters back while keeping structure |

---

## 8. Timeline & Effort

| Task | Effort | Dependencies |
|------|--------|--------------|
| 4.1 Review contracts and builder | 0.25 days | - |
| 4.2 Design baseline invalidations | 0.25 days | 4.1 |
| 4.3 Implement new defaults | 0.5 days | 4.2 |
| 4.4 Unit tests | 0.5 days | 4.3 |
| 4.5 Verify E2E | 0.25 days | 4.4 |

**Total Effort:** ~1.75 days

---

## 9. Success Criteria

- All new/updated unit tests pass
- Integration tests (paper position cycle) pass
- Every baseline signal has non-zero time-in-trade exit and at least one invalidation
- No regressions in playbook signal behavior

---

## 10. Next Steps After Completion

- Update `Docs/DOC-004-Development_Plan.md` §5 implementation log
- Add entry to `Docs/DOC-009-Lessons_Learned.md` if applicable
- Proceed to PR D (Stable Market Key) or other PRs as prioritized

---

**Ready to implement.** ✅
