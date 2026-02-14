# SPEC-005: Narrative Detection Agent

> **Status:** Draft
> **Author:** PolyScalper Team
> **Date:** 2026-02-14
> **PRD Reference:** [DOC-002 PolyScalper Architecture PRD](../DOC-002-PolyScalper_Architecture_PRD.md) §4.5 (Feature 5)

---

## 1. Context & Goal

The Narrative Detection agent provides optional enrichment for the trading pipeline via social/sentiment signals. It is **optional for MVP**: interface and agent contract are defined; validate separately whether social signals add edge at 1–5 min. Components: semantic search (X/Reddit) keywords and velocity scoring; LLM sentiment via OpenRouter in an async 30–60s loop; write directional bias to Redis. Fusion weight for narrative **starts at 0** until validated; Executor can ignore or weight narrative in signal fusion. This keeps the critical path unchanged and allows shipping without active scraping (interface ready).

---

## 2. Scope

### In Scope

- Semantic search (X/Reddit) keywords and velocity scoring; interface ready; active scraping can be deferred for MVP.
- LLM sentiment via OpenRouter (SPEC-007); async 30–60s loop; write bias to Redis.
- Directional bias written to shared state (`signal:narrative:{market_id}` per SPEC-000); fusion weight starts at 0 until validated.

### Out of Scope

- Critical path logic; Narrative is async only.
- TA indicators or risk (SPEC-002, SPEC-003).
- Execution (SPEC-004).
- Backtesting narrative edge (SPEC-006 may use narrative in replay later).

---

## 3. Functional Requirements

| ID | Requirement | Priority | Notes |
|----|-------------|----------|-------|
| FR-01 | Provide interface for semantic search (X/Reddit): keywords, velocity scoring; ship without active scraping if needed for MVP | Should | Spec 5.1; 2 weeks; optional MVP |
| FR-02 | LLM sentiment via OpenRouter (SPEC-007); async loop every 30–60s; write directional bias to Redis | Should | Spec 5.2; 1.5 weeks |
| FR-03 | Write to Redis key `signal:narrative:{market_id}` (Hash); Executor reads; fusion weight for narrative starts at 0 until validated | Must | Spec 5.3; 0.5 weeks; weight 0 = no impact until proven |
| FR-04 | Do not block critical path; never run in sync pipeline | Must | Per SPEC-000; narrative analysis < 5000ms async |
| FR-05 | If OpenRouter timeout/fallback, write neutral bias or weight 0; do not fail agent | Must | Per SPEC-007 / SPEC-000 |

---

## 4. Non-Functional Requirements

| ID | Requirement | Target | Notes |
|----|-------------|--------|-------|
| NFR-01 | Narrative analysis latency | < 5000ms async; skip or weight 0 if over | Per SPEC-000 §3.2 |
| NFR-02 | Loop interval | 30–60s; configurable | Do not overload OpenRouter |
| NFR-03 | No impact on critical path | Narrative never in Data → TA → Risk → Executor sync path | Must |

---

## 5. Data Model & Contracts

### Data Model

- **Reads:** Optional: social feed or keywords (interface); OpenRouter via SPEC-007.
- **Writes:** `signal:narrative:{market_id}` (Hash). Fields: e.g. bias (YES/NO/neutral), confidence, timestamp, source (llm | semantic).
- **Heartbeat:** `system:health:narrative` per SPEC-000.

### API Contracts

- No HTTP API; Narrative runs on a timer or event (async). Output: Redis only.

### Events / Messages

- No requirement to publish events; Executor may poll `signal:narrative:*` or read when fusing signals. Weight 0 means Executor can ignore until validation.

---

## 6. Edge Cases & Error Handling

| # | Scenario | Expected Behavior |
|---|----------|-------------------|
| 1 | OpenRouter timeout/fallback | Write neutral bias or omit; weight 0 at Executor |
| 2 | Social feed unavailable (MVP: no active scraping) | Write nothing or placeholder; weight 0 | 
| 3 | Redis write failure | Per SPEC-000: agent may retry; do not crash |
| 4 | No market_id context | Skip or write global bias key if defined |

---

## 7. Acceptance Criteria

- **AC-01:** Given OpenRouter is available, when Narrative runs async loop, then it writes `signal:narrative:{market_id}` (or global key) within 5000ms and does not block the critical path.
- **AC-02:** Given fusion weight for narrative is 0 (default), when Executor fuses signals, then narrative does not affect the decision (abstain or trade based on TA/Risk/Learner only).
- **AC-03:** Given OpenRouter returns fallback, when Narrative runs, then it writes neutral or no update and does not set LLM weight in Executor.
- **AC-04:** Given interface for semantic search is implemented, when active scraping is disabled for MVP, then the system runs without narrative enrichment and no errors.

---

## 8. Test Plan

### Unit Tests

- [ ] Output schema for `signal:narrative:{market_id}` matches expected fields (bias, confidence, timestamp).
- [ ] When OpenRouter mock returns fallback, Narrative writes neutral or skips.

### Integration Tests

- [ ] Narrative async loop runs every 30–60s; writes to Redis; Executor mock can read; weight 0 means no impact on fusion.
- [ ] Critical path latency unchanged when Narrative is running (no sync dependency).

### E2E Tests

- [ ] Optional: with narrative weight > 0, validate that fusion uses narrative; with weight 0, behavior same as without Narrative agent.

### Manual / Exploratory

- [ ] Validate whether social signals add edge at 1–5 min (post-MVP).

---

## 9. Spec Mapping

| Spec | Relationship | Details |
|------|-------------|---------|
| SPEC-000: Architecture foundation | Depends on | Redis key `signal:narrative:{market_id}`, async-only, failure behavior |
| SPEC-001: Data acquisition pipeline | Depends on | Optional: pipeline or separate feed for social data; interface only for MVP |
| SPEC-004: Trader/executor agent | Blocks | Executor reads narrative for fusion when weight > 0; default weight 0 |
| SPEC-007: OpenRouter integration | Depends on | LLM sentiment via SPEC-007; async only |

---

## 10. Open Questions

| # | Question | Owner | Status |
|---|----------|-------|--------|
| 1 | Exact fields for `signal:narrative:{market_id}` (bias, confidence, source) | SPEC-004 / SPEC-005 | Open |
| 2 | When to set narrative weight > 0 (manual config vs. validation gate) | Product / SPEC-006 | Open |
| 3 | Semantic search data source (X vs Reddit vs both) and rate limits | Data / Legal | Open |
