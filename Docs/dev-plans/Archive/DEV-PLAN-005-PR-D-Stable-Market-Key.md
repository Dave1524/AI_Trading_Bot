# Development Plan: PR D — Data Identity: Stable Market Key for Dashboard Aggregation

**PR:** PR D — Data Identity: Stable Market Key for Dashboard Aggregation  
**Specs:** SPEC-008, SPEC-000 (Redis trade log schema)  
**Status:** Ready to implement  
**Date:** 2026-02-26

---

## 1. Overview

Fix the dashboard “Performance by Market” panel so it aggregates trades by a stable, human-readable market identity instead of rotating condition IDs, aligning with SPEC-008.

**Goal:** Define and use a stable market identifier (e.g. `market_slug` or asset+window+direction) consistently in trade logs, dashboard API, and frontend aggregation.

**ADR:** Use Polymarket market slug (or derived stable string) as the primary key for dashboard aggregation instead of condition IDs. Slug remains stable across rolling contracts and is already present in metadata; trade log writer must persist slug; readers use slug for aggregation.

---

## 2. Scope

### In Scope
- Identify or introduce stable market identifier used consistently in:
  - Trade logs (`trade:log:{trade_id}` / `src/storage/trade_repo.py`)
  - Dashboard API (`src/dashboard_api/routes/trade_log.py` or similar)
  - Frontend aggregation (`frontend/views/PolymarketView.tsx`)
- Extend trade log contract with `market_slug` (or `market_key`)
- Migration-friendly: consumers tolerate missing `market_slug` (fallback to `market_id`)

### Out of Scope
- Changing shape of other dashboard views (health, positions, learner)
- Renaming Polymarket markets or changing on-chain IDs
- Executor logic beyond reading/writing the same trade log fields

---

## 3. Prerequisites (Available)

| Component | Status | Location |
|-----------|--------|----------|
| TradeLog contract | ✅ Exists | `src/contracts/trade_log.py` (no market_slug yet) |
| Trade log writer | ✅ Exists | `src/executor/trade_log_writer.py` |
| Trade repo / API | ✅ Exists | `src/storage/trade_repo.py`, `src/dashboard_api/routes/trade_log.py` |
| Frontend Polymarket view | ✅ Exists | `frontend/views/PolymarketView.tsx` |

---

## 4. Implementation Tasks

### Task 4.1: Identify Where Trade Logs Are Written and Read

**Actions:**
- Open `src/executor/trade_log_writer.py` and `src/storage/trade_repo.py`
- Confirm which fields are written to `trade:log:{trade_id}` (align with SPEC-000)
- Identify where market metadata (including slug) is available in the decision cycle

**Effort:** 0.25 days

---

### Task 4.2: Extend Trade Log Contract with Stable Key

**Actions:**
- Add `market_slug: str | None = None` (or `market_key`) to `src/contracts/trade_log.py`
- Update `to_redis_hash()` / `from_redis_hash()` to include `market_slug`; treat as optional for old entries
- In trade log writer: ensure executor passes slug from market metadata (retrieved earlier in cycle)
- Ensure existing logs remain readable (missing `market_slug` → fallback in readers)

**Effort:** 0.5 days

---

### Task 4.3: Update Dashboard API

**Actions:**
- In `src/dashboard_api/routes/trade_log.py` (or equivalent): ensure API returns `market_slug` for each trade record, falling back to `market_id` when absent

**Effort:** 0.25 days

---

### Task 4.4: Fix Frontend Aggregation

**Actions:**
- Open `frontend/views/PolymarketView.tsx`
- Replace current perf-by-market key (condition ID) with:
  - `market_slug` when present
  - Fallback to `market_id` or short string when not
- Ensure UI shows human-readable name/slug

**Effort:** 0.5 days

---

### Task 4.5: Add Frontend Unit Test

**File:** `frontend/views/__tests__/PolymarketView.test.tsx` (or equivalent)

**Actions:**
- Mock `/api/trade-log` response with multiple trades across different slugs
- Assert perf-by-market sections aggregate correctly and do not show “0 trades” when trades exist

**Effort:** 0.5 days

---

### Task 4.6: Unit and API Tests (Backend)

**Actions:**
- New or extended tests for trade log contract (e.g. `tests/unit/test_trade_log_contract.py` or `test_storage_trade_repo.py`) checking serialization of `market_slug`
- Extend dashboard API tests to confirm `market_slug` presence in response

**Effort:** 0.5 days

---

## 5. Acceptance Criteria (Invariants)

| AC | Description |
|----|-------------|
| AC-01 | A new trade log entry must include `market_slug` (or equivalent stable key) when available |
| AC-02 | Dashboard “Performance by Market” groups trades by stable key |
| AC-03 | Dashboard displays non-zero counts when trades exist in logs |
| AC-04 | Existing trade log entries without `market_slug` are still displayed (using fallback key) without errors |

---

## 6. Tests (Mandatory)

| Type | Location |
|------|----------|
| Unit (contract) | Trade log contract tests — serialization of `market_slug` |
| API | Dashboard API tests — `market_slug` presence in response |
| Frontend | `frontend/views/__tests__/PolymarketView.test.tsx` — aggregation by slug |

---

## 7. Migration Considerations

- Trade logs in Redis; ephemeral in early development → no heavy migration
- Consumers must tolerate missing `market_slug` (use fallback)
- New trades populate the new field over time

---

## 8. Risks & Rollback

| Risk | Detection | Rollback |
|------|-----------|----------|
| Misaligned slug mapping → aggregation merges different markets | Visual inspection; tests with multiple synthetic markets | Revert trade log schema and frontend aggregation to prior behavior; plan more conservative key later |

---

## 9. Timeline & Effort

| Task | Effort | Dependencies |
|------|--------|--------------|
| 4.1 Identify write/read paths | 0.25 days | - |
| 4.2 Extend contract + writer | 0.5 days | 4.1 |
| 4.3 Dashboard API | 0.25 days | 4.2 |
| 4.4 Frontend aggregation | 0.5 days | 4.3 |
| 4.5 Frontend unit test | 0.5 days | 4.4 |
| 4.6 Backend unit/API tests | 0.5 days | 4.2 |

**Total Effort:** ~2.5 days

---

## 10. Success Criteria

- New trade log entries include `market_slug` when executor has metadata
- Performance by Market groups by slug and shows correct counts
- Old entries without slug still display with fallback
- All new/updated tests pass

---

## 11. Next Steps After Completion

- Update `Docs/DOC-004-Development_Plan.md` §5
- Update `Docs/DOC-009-Lessons_Learned.md` if applicable
- Proceed to PR E or PR F as prioritized

---

**Ready to implement.** ✅
