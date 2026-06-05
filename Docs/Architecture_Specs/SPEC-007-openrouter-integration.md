# SPEC-007: OpenRouter Integration

> **Status:** Draft
> **Author:** PolyScalper Team
> **Date:** 2026-02-14
> **PRD Reference:** [DOC-002 PolyScalper Architecture PRD](../DOC-002-PolyScalper_Architecture_PRD.md) §4.7 (Feature 7); [DOC-003 Strategy PRD](../DOC-003-PolyScalper_Strategy_PRD.md) §3.3 (LLM Cost Model)

---

## 1. Context & Goal

PolyScalper uses OpenRouter to route LLM calls for regime detection (TA), sentiment (Narrative), and post-trade reflection (Meta-Learner). LLM calls are never on the critical path; they run async and write results to Redis. This spec defines the OpenRouter API wrapper, routing by complexity (e.g. Claude vs Haiku vs local), cost/performance auto-selection aligned with Strategy PRD §3.3 (LLM Cost Model), and fallback behavior (rule-based only if unreachable, exponential backoff, alert if > 5 min). Callers (SPEC-002, SPEC-005, SPEC-006) depend on this integration for all LLM access.

---

## 2. Scope

### In Scope

- OpenRouter API wrapper: authenticate, send chat/completion requests, parse responses.
- Route by complexity: map task type (regime, sentiment, reflection) to model tier (e.g. Claude for complex, Haiku for light, local if configured).
- Cost/performance: auto-select model per task; align with Strategy PRD §3.3; log cost per call and enforce per-feature daily caps `llm_daily_spend_caps` (SPEC-000 default $1.00 per feature: narrative, regime_bias, attribution, filter, default; unknown feature → `default`).
- Fallback: if OpenRouter unreachable (timeout > 3s), use rule-based only; LLM weight 0; exponential backoff; alert if unreachable > 5 min.

### Out of Scope

- TA indicator logic or regime-detection prompts (SPEC-002).
- Narrative sentiment prompts or scraping (SPEC-005).
- Meta-Learner post-trade reflection content (SPEC-006).
- Custody of API keys (keys in env/keystore; no commit).

---

## 3. Functional Requirements

| ID | Requirement | Priority | Notes |
|----|-------------|----------|-------|
| FR-01 | Provide OpenRouter API wrapper: single entry point for chat/completion requests with API key from env | Must | Spec 7.1; 1 week |
| FR-02 | Route by complexity: map task type (e.g. regime_detection, sentiment, reflection) to model (Claude vs Haiku vs local); configurable mapping | Must | Spec 7.1 |
| FR-03 | On timeout > 3s, return fallback result (e.g. empty or rule-based); do not block caller; caller sets LLM weight 0 when fallback | Must | Spec 7.3; per SPEC-000 failure table |
| FR-04 | Exponential backoff on retry; after unreachable > 5 min, emit alert (channel per SPEC-008 or log) | Must | Spec 7.3; 0.5 weeks |
| FR-05 | Log cost per call (input/output tokens or OpenRouter cost field); enforce per-feature daily caps `llm_daily_spend_caps` (default $1.00 per feature; unknown feature → `default`) | Should | Spec 7.2; align Strategy PRD §3.3 |
| FR-06 | Auto-select model per task for cost/performance: e.g. Haiku for simple, Claude for complex; configurable | Should | Spec 7.2; 1 week |

---

## 4. Non-Functional Requirements

| ID | Requirement | Target | Notes |
|----|-------------|--------|-------|
| NFR-01 | LLM call latency (async) | < 2000ms for typical regime/sentiment call | Per SPEC-000 latency budget; never on critical path |
| NFR-02 | Timeout | 3s then fallback; no caller blocking | Per §5 |
| NFR-03 | Security | API key only in env or secure keystore; never in logs or repo | Per SPEC-000 |
| NFR-04 | Cost | Respect per-feature `llm_daily_spend_caps` (unknown feature → `default`); log every call for audit | Strategy PRD §3.3 |

---

## 5. Data Model & Contracts

### Data Model

- No Redis keys are written by this spec; callers (TA, Narrative, Learner) write to their own keys. This spec provides a service interface only.
- Optional: a `system:llm:last_cost` or `system:llm:daily_spend` key could be written for monitoring; if so, format TBD (Open Question).

### API Contracts

- **OpenRouter API:** Standard REST (or SDK) for `/chat/completions` (or equivalent). Request: model, messages, max_tokens, temperature. Response: choices[].message.content, usage (input/output tokens). Use official OpenRouter docs for exact schema.
- **Wrapper interface (internal):** `complete(task_type: str, messages: list, max_tokens: int, temperature: float) -> (content: str | None, cost_usd: float, from_fallback: bool)`. When `from_fallback=True`, content may be None or rule-based placeholder; cost_usd=0.

### Events / Messages

- Alert when OpenRouter unreachable > 5 min: integrate with SPEC-008 alert channel (Email/SMS/push or log).

---

## 6. Edge Cases & Error Handling

| # | Scenario | Expected Behavior |
|---|----------|-------------------|
| 1 | OpenRouter returns 429 (rate limit) | Exponential backoff; retry; count toward daily cap |
| 2 | OpenRouter returns 5xx or timeout > 3s | Return fallback; set LLM weight 0 at caller; backoff; alert if > 5 min |
| 3 | API key missing or invalid | Fail fast at startup or first call; log error; no key in log message |
| 4 | A feature's daily spend reaches its `llm_daily_spend_caps` entry | Reject new calls for that feature or return fallback until next day; log |
| 5 | Model not available (e.g. region) | Fallback to next tier or rule-based; log |

---

## 7. Acceptance Criteria

- **AC-01:** Given valid API key and OpenRouter reachable, when a completion request is made for a given task type, then the response is returned within 2000ms (p95) and cost is logged.
- **AC-02:** Given OpenRouter times out after 3s, when wrapper is called, then the caller receives a fallback result (e.g. empty or rule-based) and is not blocked; caller can set LLM weight 0.
- **AC-03:** Given OpenRouter is unreachable for 5 min, when health check or next call runs, then an alert is emitted (per SPEC-008).
- **AC-04:** Given a feature's daily spend equals its `llm_daily_spend_caps` entry, when a new call for that feature is attempted, then the call is rejected or returns fallback and no additional spend is incurred.
- **AC-05:** Given task type “regime_detection”, when routing is configured for Claude, then the request is sent to the Claude model via OpenRouter (model ID per config).

---

## 8. Test Plan

### Unit Tests

- [ ] Wrapper returns fallback on timeout (mock 3s delay).
- [ ] Daily cap: after N calls exceeding cap, next call returns fallback or rejected.
- [ ] Task type → model mapping returns correct OpenRouter model ID.

### Integration Tests

- [ ] Real OpenRouter call (sandbox or minimal spend): response and usage logged.
- [ ] Exponential backoff: mock 5xx, verify backoff and eventual alert.

### E2E Tests

- [ ] TA (SPEC-002) regime call uses SPEC-007; when OpenRouter down, TA uses rule-based fallback and writes to Redis without blocking.

### Manual / Exploratory

- [ ] Verify OpenRouter model list and pricing for Claude vs Haiku; document in config.

---

## 9. Spec Mapping

| Spec | Relationship | Details |
|------|-------------|---------|
| SPEC-000: Architecture foundation | Depends on | Uses failure behavior (timeout 3s, alert 5 min), `llm_daily_spend_caps`, no keys in logs |
| SPEC-002: Technical analyst agent | Blocks | TA uses OpenRouter for regime detection (async); writes result to Redis |
| SPEC-005: Narrative detection agent | Blocks | Narrative uses OpenRouter for LLM sentiment; async 30–60s loop |
| SPEC-006: Meta-learner and backtester | Blocks | Learner uses OpenRouter for post-trade reflection (LLM summaries); never on critical path |
| SPEC-008: Infrastructure and deployment | Shares data | Alerts (OpenRouter > 5 min down) use SPEC-008 alert channel |

---

## 10. Open Questions

| # | Question | Owner | Status |
|---|----------|-------|--------|
| 1 | Exact OpenRouter model IDs for “Claude” vs “Haiku” and local fallback | Backend / Config | Open |
| 2 | Whether to persist daily spend in Redis (`system:llm:daily_spend`) for multi-process consistency | SPEC-007 / SPEC-000 | Open |
| 3 | Rule-based fallback content per task type (regime, sentiment, reflection) or generic empty | SPEC-002, SPEC-005, SPEC-006 | Open |
