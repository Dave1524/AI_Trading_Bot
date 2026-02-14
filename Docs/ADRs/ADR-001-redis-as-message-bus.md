# ADR-001: Redis as message bus

**Status:** Accepted  
**Date:** 2026-02-14  
**Deciders:** PolyScalper Team

---

## Context

PolyScalper is a multi-agent trading system. Agents need to share state (market data, signals, risk, trade log) and trigger each other without tight coupling. Options considered:

- **In-process direct calls:** Simple but couples agents; one crash affects others; harder to scale or replace components.
- **Message queue (RabbitMQ, Kafka):** Durable, scalable; higher operational complexity; overkill for MVP latency and throughput.
- **Redis (pub/sub + key/value):** Low latency, simple, widely used; single point of failure if not clustered; sufficient for MVP (288 trades/day, < 500ms critical path).

---

## Decision

Use **Redis** as the sole transport for inter-agent communication: pub/sub for events and invocation, key/value for shared state. All agents read from and write to Redis; no direct process-to-process calls.

---

## Consequences

**Positive:**
- Low latency (< 10ms Redis read per SPEC-000).
- Simple deployment (single Redis instance for MVP).
- Clear contract: key schema (SPEC-000) defines who writes what and who reads it.
- Easy to add new agents that consume/produce keys without changing existing code.
- 24/7 autonomy: agents can restart independently; Redis holds state.

**Negative:**
- Redis is a single point of failure; mitigation: persistence, replication, or cluster for production.
- No durability guarantee for pub/sub (fire-and-forget); critical state lives in key/value.
- Operational dependency: if Redis is down, all trading halts (safe state per SPEC-000).
