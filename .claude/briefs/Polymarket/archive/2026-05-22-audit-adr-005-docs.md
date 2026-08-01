# Brief: Audit — ADR-005 + CLAUDE.md Redis schema sync
**Spec:** N/A (audit issue #13)  **Date:** 2026-05-20

## Acceptance criteria
- `Docs/ADRs/ADR-005-decompose-hl-trading-agent.md` exists with Status / Date / Context / Decision / Consequences sections (same template as ADR-001…ADR-004).
- `Docs/ADRs/README.md` lists ADR-005 in the table.
- `Docs/DOC-000-PRD-Index.md` line 27 (the ADRs row) updated from "ADR-001 … ADR-004" to "ADR-001 … ADR-005".
- `CLAUDE.md` "Redis Key Schema" section lists every key returned by the helpers in `src/redis_layer/keys.py` (verified against `KEY_REGISTRY`). No keys may appear in `keys.py` and be absent from CLAUDE.md.
- `make lint` clean (docs change only — sanity check).

## Confirmed current state (verified, 2026-05-20)
- `Docs/ADRs/` contains: ADR-001 (redis-as-message-bus), ADR-002 (message-driven-agents), ADR-003 (paper-mode-mandatory-before-live), ADR-004 (llm-off-critical-path). ADR-005 does not exist yet.
- `Docs/ADRs/README.md` table lists only ADR-001…004.
- `Docs/DOC-000-PRD-Index.md` line 27 reads: `| — | [ADRs](ADRs/README.md) | Architecture Decision Records (ADR-001 … ADR-004) |`
- The decomposition decision is captured only in user-scope auto-memory (`project_unified_agents_decisions.md`, dated 2026-03-20) — not in the repo. Per CLAUDE.md: "Persist durable knowledge in the repo (CLAUDE.md, ADRs, specs) rather than in external memory."
- `src/redis_layer/keys.py` `KEY_REGISTRY` is the authoritative list (43 patterns as of this audit). CLAUDE.md's Redis Key Schema section lists ~17. The drift is much larger than "six keys" — fix by full reconciliation, not by adding six.

## Files to create
- `Docs/ADRs/ADR-005-decompose-hl-trading-agent.md` — content outline:
  - **Status:** Accepted
  - **Date:** 2026-03-20 (decision date)
  - **Deciders:** PolyScalper Team
  - **Context:** Original `HLTradingAgent` was a monolith (WS → features → strategies → risk → OMS in one class). It bypassed the agent team, so Polymarket TA/Risk/Executor agents never observed HL events, and HL had no separation between domain logic and transport. The standard agent pipeline (Data Pipeline → TA → Risk → Executor over Redis) was the established pattern for Polymarket; HL drifted from it.
  - **Decision (six locked points — copy verbatim from the 2026-03-20 interview):**
    1. Decompose `HLTradingAgent`: HL data flows through Data Pipeline → HL TA Agent → HL Risk Agent → HL Executor Agent, all via Redis.
    2. Separate TA agent instances per venue (Polymarket TA + HL TA), selected by `trading.venues` config.
    3. Same agent team, venue-specific edges (data ingestion, strategy, risk params, execution adapter differ; orchestration shared).
    4. Single Docker container hosts the multi-venue setup.
    5. HL priority first; simultaneous Poly+HL is the end state.
    6. Separate Redis namespaces stay (`signal:ta:*` for Poly, `hl:signals:*` for HL) — no key migration.
  - **Consequences:**
    - Positive: HL signals visible to standard observability; new venues plug into the same pipeline; no monolithic per-venue agents going forward; track-boundary rule is enforceable.
    - Negative: More processes per deployment; Redis stream/key surface grows; cross-track refactors require coordination across two agent sets.
  - **Implementation reference:** see `Docs/Unified-Agents-Roadmap.md`, `Docs/HL-Architecture.md`, and the `pr-unified-agents-*` brief archive.

## Files to modify
- `Docs/ADRs/README.md` — append a table row for ADR-005:
  `| [ADR-005](ADR-005-decompose-hl-trading-agent.md) | Decompose HLTradingAgent into multi-agent pipeline | Accepted |`
- `Docs/DOC-000-PRD-Index.md` line 27 — change `(ADR-001 … ADR-004)` to `(ADR-001 … ADR-005)`.
- `CLAUDE.md` — replace the "Redis Key Schema" section so every pattern in `KEY_REGISTRY` (in `src/redis_layer/keys.py`) appears under the correct track heading. **Source of truth:** `KEY_REGISTRY` keys in `src/redis_layer/keys.py`. Group as below; each line `pattern — short description` matching the function docstring.

  **Polymarket** (read from keys.py):
  - `pipeline:active_market_ids` — pipeline-published market ID list
  - `market:{id}:odds`, `market:{id}:liquidity`, `market:{id}:resolution`
  - `price:{symbol}:{interval}` (e.g. `price:btc:1m`) — price history (sorted sets)
  - `signal:ta:{market_id}`, `signal:narrative:{market_id}`
  - `risk:portfolio`, `risk:events`
  - `trade:log:{trade_id}`, `trade:pending:{market_id}`
  - `executor:last_trade:{market_id}`, `executor:metrics`, `executor:decisions`
  - `paper:position:{market_id}`
  - `ta:calibration:{market_id}`
  - `learner:weights:current`, `learner:weights:history`, `learner:weights:per_setup:{setup_id}`, `learner:baseline`, `learner:health`
  - `system:regime:current`, `strategist:overrides`, `pipeline:lifecycle`
  - `latency:events`, `metrics:latency:cycle`, `metrics:latency:settlement`

  **Hyperliquid** (read from keys.py):
  - `hl:stream:{symbol}:{event_type}`, `hl:dedupe:{stream}:{symbol}`
  - `hl:features:{symbol}:latest`, `hl:bar_close:{symbol}`
  - `hl:signals:{symbol}`, `hl:risk_approved:{symbol}`
  - `hl:executor:positions`, `hl:executor:realized_pnl`
  - `hl:trade_log:{trade_id}`
  - `hl:kill_switch`, `hl:kill_switch:reason`, `hl:circuit_breaker:state`
  - `hl:latency:{stage}`, `hl:monitoring:metrics`

  **Shared:**
  - `system:health:{agent}` — heartbeats (1s; all agents publish)
  - `system:data_stale` — "0" fresh / "1" halt (data staleness >30s sets "1")

  Verify the final CLAUDE.md list by running this in the implementer's terminal:
  ```
  python -c "from src.redis_layer.keys import KEY_REGISTRY; [print(k) for k in sorted(KEY_REGISTRY)]"
  ```
  Every printed line must appear (with placeholders, e.g. `market:{id}:odds`) under one of the three headings.

## New interfaces
None — docs only.

## Test plan
- `make lint` — must pass.
- Manual: open `Docs/DOC-000-PRD-Index.md` and confirm the ADR row now reads `ADR-001 … ADR-005`.
- Manual: open `Docs/ADRs/README.md` and confirm the new table row renders.
- Manual: diff the CLAUDE.md Redis section against `KEY_REGISTRY` keys (sorted) — must be a superset (CLAUDE.md may include narrative around it).

## Do not touch
- `src/redis_layer/keys.py` — source of truth, leave unchanged.
- Other ADRs — only add ADR-005.
- Other CLAUDE.md sections — only the Redis Key Schema block.
- `memory/*` files — auto-memory is downstream of repo docs, not upstream.

## Pre-conditions / notes
- Docs-only brief — exempt from full SOLID audit per audit issue.
- Audit issue states "six keys are missing"; the actual drift is larger. The acceptance criterion is "CLAUDE.md Redis schema matches keys.py exactly", so reconcile fully — do not interpret "six" as a cap.
- ADR template: copy the structure of `Docs/ADRs/ADR-004-llm-off-critical-path.md` (Status / Date / Deciders / Context / Decision / Consequences with Positive/Negative). Do not invent new sections.
- The decomposition decision predates ADR-005 (effectively retroactive); set Status to Accepted and Date to 2026-03-20.
- Single atomic commit — title: `docs: add ADR-005 decompose HLTradingAgent; sync CLAUDE.md Redis schema with keys.py`.
