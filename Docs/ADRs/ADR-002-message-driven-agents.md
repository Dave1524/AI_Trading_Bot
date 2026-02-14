# ADR-002: Message-driven agents (no in-process calls)

**Status:** Accepted  
**Date:** 2026-02-14  
**Deciders:** PolyScalper Team

---

## Context

Agents (Data Pipeline, TA, Risk, Executor, Narrative, Meta-Learner) need to coordinate. Options:

- **Monolithic:** All logic in one process; simple but brittle; one bug can halt the whole system.
- **Direct RPC/HTTP:** Agents call each other over HTTP or gRPC; explicit APIs; network latency and failure handling add complexity.
- **Message-driven:** Agents publish/consume via Redis; no direct calls; loose coupling; each agent can run as a separate process or container.

---

## Decision

All agents communicate **only via Redis**. No in-process direct calls between agents. Each agent:
- Reads from Redis keys it depends on.
- Writes to Redis keys it owns.
- May use pub/sub for events (e.g. `signal:ready`); key/value for state.

---

## Consequences

**Positive:**
- **Loose coupling:** Agents can be developed, tested, and deployed independently.
- **24/7 autonomy:** Agents can crash and restart; others continue; Redis holds shared state.
- **Scalability:** Agents can run on different hosts; Redis is the single integration point.
- **Plugin interface:** New agents can be added by defining new keys/contracts without changing existing agents.
- **Testability:** Integration tests use Redis; agents can be mocked by writing to Redis.

**Negative:**
- Eventual consistency: state in Redis may be briefly stale; agents must handle staleness (e.g. `stale_data_threshold`).
- Debugging requires tracing key flow across agents; structured logging and key schema documentation are essential.
- No compile-time enforcement of contracts; schema and specs (SPEC-000) are the source of truth.
