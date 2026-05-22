# ADR-005: Decompose HLTradingAgent into multi-agent pipeline

**Status:** Accepted  
**Date:** 2026-03-20  
**Deciders:** PolyScalper Team

---

## Context

The original `HLTradingAgent` was a monolith: a single class that owned the Hyperliquid WebSocket connection, computed features, ran strategies, applied risk checks, and submitted orders via the OMS. It bypassed the standard agent team, so the existing Polymarket TA, Risk, and Executor agents never observed HL events, and HL itself had no separation between domain logic and transport.

The established pattern for Polymarket — Data Pipeline → TA Agent → Risk Agent → Executor Agent, each communicating over Redis — was already proven, observable, and aligned with [ADR-002](ADR-002-message-driven-agents.md). HL had drifted from that pattern, which created two costs:

- Observability gaps: HL signals, risk decisions, and fills were not visible to the shared monitoring stack.
- Architectural divergence: each new venue would either re-implement its own monolith or require ad-hoc integration with the agent team.

Options considered:

- **Keep the HL monolith.** Lowest short-term effort; preserves the divergence and blocks future venue additions from reusing the agent team.
- **Decompose HL into the standard pipeline.** Higher short-term effort; aligns HL with the Polymarket pattern, makes HL observable through the same channels, and creates a reusable shape for future venues.

---

## Decision

Decompose `HLTradingAgent` into the standard pipeline. The six locked points from the 2026-03-20 design interview:

1. **Decompose `HLTradingAgent`:** HL data flows through Data Pipeline → HL TA Agent → HL Risk Agent → HL Executor Agent, all via Redis.
2. **Separate TA agent instances per venue:** Polymarket TA + HL TA run as distinct agents, selected by `trading.venues` config.
3. **Same agent team, venue-specific edges:** data ingestion, strategy, risk parameters, and execution adapter differ per venue; orchestration is shared.
4. **Single Docker container** hosts the multi-venue setup.
5. **HL priority first.** Simultaneous Poly + HL is the end state.
6. **Separate Redis namespaces stay** — `signal:ta:*` for Polymarket, `hl:signals:*` for HL. No key migration.

---

## Consequences

**Positive:**

- **Observability parity:** HL signals, risk events, executor decisions, and latency samples flow through the standard monitoring stack.
- **Reusable shape:** new venues plug into the same Data Pipeline → TA → Risk → Executor pipeline rather than each shipping its own monolith.
- **Track-boundary rule is enforceable:** HL imports `src/domain/`, Polymarket imports `src/contracts/`, neither imports the other (see [CLAUDE.md](../../CLAUDE.md) Track Boundary Rules).
- **Separation of concerns:** domain logic (strategy, risk) is decoupled from transport (WS, REST, Redis), matching [ADR-002](ADR-002-message-driven-agents.md).

**Negative:**

- **More processes per deployment:** the decomposed stack runs as multiple agents instead of one; supervised by the launcher and `start_hl.sh`.
- **Redis surface grows:** `hl:stream:*`, `hl:signals:*`, `hl:risk_approved:*`, `hl:bar_close:*`, `hl:dedupe:*`, etc. — see CLAUDE.md Redis Key Schema.
- **Cross-track refactors require coordination:** changes touching shared packages (`src/domain/`, `src/redis_layer/`, `src/config/`) must keep both agent sets green.

---

## Implementation reference

- `Docs/Unified-Agents-Roadmap.md` — target unified architecture and phasing
- `Docs/HL-Architecture.md` — HL pipeline detail
- `.claude/briefs/pr-unified-agents-*` — per-phase implementation briefs (archived)
