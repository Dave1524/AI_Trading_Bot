# ADR-004: LLM off critical path

**Status:** Accepted  
**Date:** 2026-02-14  
**Deciders:** PolyScalper Team

---

## Context

LLMs (via OpenRouter) are used for regime detection (TA), narrative analysis, and post-trade reflection (Meta-Learner). LLM APIs have variable latency (often 1–5+ seconds) and can fail or timeout. The critical path (Data → TA → Risk → Executor) has a 500ms budget. Options:

- **LLM on critical path:** TA or Executor waits for LLM; latency budget blown; one slow call blocks the whole cycle.
- **LLM optional enhancement:** Critical path uses rule-based logic only; LLM runs async and writes to Redis; pipeline reads cached LLM output when available; if LLM fails or is stale, rule-based fallback.

---

## Decision

**LLMs are never on the critical path.** All LLM calls (OpenRouter) run asynchronously. Agents that use LLM:
- Write results to Redis when ready.
- Critical path agents read from Redis; if LLM output is missing or stale, use rule-based fallback (LLM weight 0).
- OpenRouter timeout > 3s: caller receives fallback, does not block.
- OpenRouter unreachable > 5 min: alert; LLM weight 0 until recovered.

---

## Consequences

**Positive:**
- **Latency guarantee:** Critical path stays under 500ms regardless of LLM performance.
- **Reliability:** Trading continues even when OpenRouter is down or slow; rule-based logic always available.
- **Cost control:** LLM daily spend cap; failures don't cascade into trading decisions.
- **Async enrichment:** LLM adds value when available (e.g. narrative, regime) but never blocks execution.

**Negative:**
- LLM signals may be stale (e.g. regime detection from 30s ago); acceptable for enrichment.
- Narrative and some TA reasoning are best-effort; system degrades gracefully without them.
- Implementation must clearly separate sync (critical path) from async (LLM) code paths.
