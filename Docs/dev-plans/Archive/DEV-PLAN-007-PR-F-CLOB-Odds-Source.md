# Development Plan: PR F — Odds Source of Truth: CLOB Midpoint with Gamma Fallback

**PR:** PR F — Odds Source of Truth: CLOB Midpoint with Gamma Fallback  
**Specs:** SPEC-001, SPEC-000 (Redis odds schema)  
**Status:** Ready to implement  
**Date:** 2026-02-26

---

## 1. Overview

Make the PolyScalper odds source-of-truth match Polymarket’s CLOB order book (midpoint or best bid/ask), with Gamma used only as a fallback, so displayed odds and execution assumptions are consistent.

**Goal:** Introduce a CLOB market-data client for odds; change the data pipeline to populate `market:{id}:odds` from CLOB where possible; keep Gamma API as fallback for odds and primary source for metadata (condition IDs, slugs, resolution info).

**ADR:** Use Polymarket CLOB order book endpoints for odds; Gamma remains metadata and fallback. Rationale: aligns app with Polymarket live UI and future live execution. Consequence: data pipeline depends on CLOB read endpoints; must be robust to failures with Gamma fallback.

---

## 2. Scope

### In Scope
- CLOB market-data client for odds (midpoint or best bid/ask)
- Data pipeline: populate `market:{id}:odds` from CLOB when reachable; Gamma fallback
- Redis contract unchanged: `best_bid`, `best_ask`, `mid`, `timestamp`
- Config: `clob_api_base_url` (and optional env)
- condition_id → token_id mapping from Gamma (e.g. `clobTokenIds`)
- Unit and integration tests; regression check for dashboard markets endpoint

### Out of Scope
- Live order submission (Executor’s CLOB adapter unchanged)
- Historical CLOB recording or replay
- Frontend code changes beyond consuming the same Redis odds hash

---

## 3. Prerequisites (Available)

| Component | Status | Location |
|-----------|--------|----------|
| Data pipeline / PipelineAgent | ✅ Exists | `src/data_pipeline/pipeline_agent.py` |
| Polymarket (Gamma) client | ✅ Exists | `src/data_pipeline/polymarket_client.py` |
| Config schema | ✅ Exists | `src/config/schema.py` |
| Integration tests (pipeline) | ✅ Exists | `tests/integration/test_data_pipeline.py` |
| Dashboard markets route | ✅ Exists | `src/dashboard_api/routes/polymarket_markets.py` |

---

## 4. Implementation Tasks

### Task 4.1: Add CLOB Base URL to Config

**Actions:**
- Update `config/defaults.yaml` → `data_pipeline:` with `clob_api_base_url: "https://clob.polymarket.com"` (or canonical URL)
- Update `src/config/schema.py` → `DataPipelineConfig` to include `clob_api_base_url: str`
- Ensure any relevant `.env` examples show `POLYMARKET_CLOB_API_URL` if documented

**Effort:** 0.25 days

---

### Task 4.2: Implement CLOB Market-Data Client

**File:** `src/data_pipeline/clob_client.py`

**Actions:**
- Functions/methods to get midpoint or best bid/ask for a given `token_id` via CLOB endpoints
- Optionally batch requests if API supports it
- Use `requests` with timeouts and simple retry (similar to existing PolymarketClient)
- Map responses to `best_bid`, `best_ask`, `mid` (and timestamp if available)

**Effort:** 1 day

---

### Task 4.3: Map condition_id → token_id Using Gamma

**Actions:**
- In `src/data_pipeline/polymarket_client.py` or `pipeline_agent.py`: when fetching markets from Gamma, extract token ID fields for the market’s YES outcome (e.g. `clobTokenIds`)
- Store mapping `{condition_id: token_id}` in memory for the cycle
- Optionally write `market:{id}:token_id` to Redis for debugging/inspection

**Effort:** 0.5 days

---

### Task 4.4: Change Pipeline Odds Write Path

**Actions:**
- In `src/data_pipeline/pipeline_agent.py`:
  - After retrieving Gamma markets and building `MarketOddsData` for metadata/liquidity, attempt to fetch odds from CLOB using `token_id`
  - If CLOB call succeeds: update `MarketOddsData`’s `best_bid`, `best_ask`, and `mid` with CLOB values before `_write_market_odds`
  - If CLOB fails or `token_id` missing: keep existing Gamma-based values; log warning
  - Keep Redis schema unchanged

**Effort:** 0.75 days

---

### Task 4.5: Unit Tests for CLOB Client

**File:** `tests/unit/test_clob_market_data_client.py`

**Actions:**
- Mock HTTP responses for CLOB
- Assert correct parsing of best bid/ask and midpoint
- Assert retry logic on transient errors

**Effort:** 0.5 days

---

### Task 4.6: Integration-Style Tests for Pipeline Odds

**File:** Extend `tests/integration/test_data_pipeline.py`

**Scenarios:**
- **Scenario 1:** CLOB returns valid data → Redis `market:{id}:odds` reflects CLOB values
- **Scenario 2:** CLOB fails → Redis `market:{id}:odds` falls back to Gamma

**Effort:** 0.5 days

---

### Task 4.7: Regression — Dashboard Markets Endpoint

**Actions:**
- Ensure `src/dashboard_api/routes/polymarket_markets.py` still produces correct YES/NO prices when reading from Redis (no contract change; same hash fields)

**Effort:** 0.25 days

---

## 5. Acceptance Criteria (Invariants)

| AC | Description |
|----|-------------|
| AC-01 | For a given market ID with valid `token_id`, Redis `market:{id}:odds` is populated using CLOB-derived prices when CLOB is reachable |
| AC-02 | When CLOB is down: `market:{id}:odds` remains populated (Gamma fallback); pipeline continues; log warning about CLOB failure |
| AC-03 | Dashboard and internal consumers do not require code change (contract unchanged) |

---

## 6. Tests (Mandatory)

| Type | Location |
|------|----------|
| Unit | `tests/unit/test_clob_market_data_client.py` |
| Integration | Extended `tests/integration/test_data_pipeline.py` — CLOB + Gamma interaction |
| Regression | Dashboard markets endpoint still correct when reading from Redis |

---

## 7. Risks & Rollback

| Risk | Mitigation | Detection | Rollback |
|------|------------|-----------|----------|
| CLOB API instability halts odds updates | Gamma fallback; robust error handling | Logs showing repeated CLOB failures; data staleness flags | Toggle config flag (or code change) to disable CLOB and use Gamma-only odds; keep client code in place |

---

## 8. Timeline & Effort

| Task | Effort | Dependencies |
|------|--------|--------------|
| 4.1 Config | 0.25 days | - |
| 4.2 CLOB client | 1 day | 4.1 |
| 4.3 condition_id → token_id | 0.5 days | Gamma client |
| 4.4 Pipeline odds path | 0.75 days | 4.2, 4.3 |
| 4.5 CLOB unit tests | 0.5 days | 4.2 |
| 4.6 Pipeline integration tests | 0.5 days | 4.4 |
| 4.7 Regression | 0.25 days | 4.4 |

**Total Effort:** ~3.75 days

---

## 9. Success Criteria

- CLOB client fetches and parses bid/ask/mid correctly; unit tests pass
- Pipeline uses CLOB when available and falls back to Gamma on failure
- Redis `market:{id}:odds` contract unchanged; dashboard and consumers unchanged
- All new and existing tests pass

---

## 10. Next Steps After Completion

- Update `Docs/DOC-004-Development_Plan.md` §5
- Add to `Docs/DOC-009-Lessons_Learned.md` (CLOB URL, token mapping, fallback behavior)
- Proceed to PR G or other work as prioritized

---

**Ready to implement.** ✅
