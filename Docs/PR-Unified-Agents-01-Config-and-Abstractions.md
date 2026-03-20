# Pull Request: Unified Agents — Phase 1 — Config and Venue Abstractions

**Branch:** `feature/unified-agents-01-config-abstractions`  
**Target:** `main`  
**Status:** Draft  
**References:** `Docs/Unified-Agents-Roadmap.md`, DOC-010 #39, `Docs/Trading-Tracks-Reality-Check.md`

---

## Summary

This PR adds the **configuration and abstraction layer** needed so we can move toward one set of agents (TA, Risk, Executor) that trade Polymarket and/or Hyperliquid via a config switch. It does **not** change any existing agent behavior. It introduces:

1. **Trading config:** `trading.venues` (and optional overrides) so we can enable/disable venues in one place.
2. **Venue adapter interfaces:** Minimal interfaces that TA, Risk, and Executor will eventually use to read “market list,” “signals,” “risk state,” and to submit orders in a venue-agnostic way.
3. **Doc and schema updates** so future PRs can implement the adapters and wire agents to them without re-deciding config shape.

No second system: the same agents will later be wired to these adapters; turning Poly or HL on/off will be a config change.

---

## Motivation

- TA, Risk, and Executor were built as the core decision layer but are currently **Polymarket-only**. Hyperliquid is a separate process (`run_hl.py`) and key namespace — effectively a second system.
- Target state: **one set of agents**, config to enable `polymarket` and/or `hyperliquid`. See `Docs/Unified-Agents-Roadmap.md`.
- This PR establishes the **foundation**: config schema and adapter interfaces. Follow-up PRs will implement Poly/HL adapters and wire agents to them so that “switch venue on/off” is a config change, not a different codebase.

---

## What This PR Introduces

### 1. Config: `trading.venues`

- **Location:** `config/defaults.yaml` and config schema (e.g. `src/config/schema.py` or equivalent).
- **Shape:**
  - `trading.venues`: list of enabled venues, e.g. `["polymarket"]`, `["hyperliquid"]`, or `["polymarket", "hyperliquid"]`.
  - Default: `["polymarket"]` so current behavior is unchanged.
- **Override:** Env or override file can set `TRADING_VENUES` (e.g. `polymarket,hyperliquid`) if desired.
- **Usage in this PR:** Schema only; no agent code reads this yet. Follow-up PRs will gate pipeline and agent behavior on `trading.venues`.

### 2. Venue Adapter Interfaces (Abstract / Protocol)

Thin interfaces that define what “a venue” must provide so TA, Risk, and Executor can stay venue-agnostic. Implementations (Poly adapter, HL adapter) come in later PRs.

**Suggested location:** `src/venues/adapters.py` or `src/adapters/` (to be decided; must not break track boundaries — Poly code does not import `venues.hyperliquid`; HL can use a shared adapter interface).

- **MarketListSource:** `get_active_market_ids() -> list[str]` (or per-venue: list of (venue, id_or_symbol)).
- **SignalSource (read):** `get_signals_for_cycle() -> list[UnifiedSignal]` or equivalent (can be a Protocol that reads from `signal:ta:*` or `hl:signals:*` and returns a canonical type).
- **Liquidity/RiskSource (read):** `get_liquidity_snapshot(market_id_or_symbol)`, `get_risk_state()` — so Risk can read from one abstraction.
- **ExecutionAdapter:** `submit_order(...)`, `cancel_order(...)`, `get_positions()` — so Executor routes to Poly CLOB or HL client by venue.

**Canonical types:** Introduce minimal internal types (e.g. `UnifiedSignal`, `UnifiedRiskState`) that both Poly and HL adapters map *into*. Poly contracts and HL domain types stay as-is; adapters translate at the edge. Exact names and fields are to be refined in this PR or a tight follow-up.

### 3. Schema and Doc Updates

- **Config schema:** Add `TradingConfig` (or a `trading` section) with `venues: list[str]`, validation (allowed values: `polymarket`, `hyperliquid`).
- **DOC-004:** Note that `trading.venues` exists and that agents will use it to decide which venue(s) to run (when wired in later PRs).
- **CLAUDE.md / DOC-010:** No change to track-boundary rules; adapter layer is shared (interfaces + canonical types only); implementations remain Poly vs HL namespaced.

---

## Scope of This PR

| In scope | Out of scope |
|----------|--------------|
| Config schema for `trading.venues` and default `["polymarket"]` | Implementing Poly or HL adapters |
| Defining venue adapter interfaces (Protocols or ABCs) and canonical internal types | Changing TA, Risk, or Executor logic |
| Documenting the intended use of config and adapters (DOC-004, this PR doc) | Unifying Redis key names or migrating existing keys |
| Unit tests for config loading and validation | Running HL pipeline from the same process as Poly agents |
| Optional: skeleton adapter modules that raise `NotImplementedError` | Deprecating `run_hl.py` |

---

## Implementation Checklist (Phase 1)

- [ ] Add `trading` section to config schema with `venues: list[str]`, default `["polymarket"]`.
- [ ] Add `trading.venues` to `config/defaults.yaml` (and env override mapping if applicable).
- [ ] Define Protocol/ABC: `MarketListSource`, signal read interface, risk read interface, `ExecutionAdapter` (minimal methods).
- [ ] Define canonical internal types (e.g. `UnifiedSignal` with `venue`, `id_or_symbol`, `direction`, `confidence`, etc.) in a shared module that does not import Poly contracts or HL domain.
- [ ] Add skeleton modules (e.g. `src/adapters/base.py` and/or `src/venues/adapters.py`) with interfaces only; no Poly/HL implementations in this PR.
- [ ] Update DOC-004: document `trading.venues` and pointer to Unified-Agents-Roadmap.
- [ ] Unit tests: config load with `trading.venues` default and override; validation rejects unknown venue strings.
- [ ] No regressions: existing Poly pipeline and `run_hl.py` behavior unchanged.

---

## Later Phases (Not This PR)

- **Phase 2:** Implement Polymarket adapter(s) implementing the new interfaces (wrap existing reads/writes).
- **Phase 3:** Implement Hyperliquid adapter(s) (read from `hl:stream:*` / `hl:signals:*`; write via HL client).
- **Phase 4:** Wire TA to read market list and write signals via adapters (venue-qualified or unified key scheme).
- **Phase 5:** Wire Risk and Executor to use adapters; Executor routes orders by `trading.venues`.
- **Phase 6:** Run HL ingestion when `hyperliquid` in `trading.venues`; optionally deprecate standalone `run_hl.py` when unified path is stable.

---

## Testing Plan

- [ ] Config: load defaults and assert `trading.venues == ["polymarket"]`.
- [ ] Config: override via env or file and assert `trading.venues` reflects override.
- [ ] Config: invalid venue string (e.g. `"unknown"`) raises validation error.
- [ ] Adapter interfaces: instantiate skeleton adapter (if any) and ensure no import errors; no behavior tests yet (implementations in later PRs).
- [ ] Existing tests: `make test` (or equivalent) passes; no changes to Poly or HL agent behavior.

---

## Risks and Mitigations

| Risk | Mitigation |
|------|------------|
| Config key conflicts with existing keys | Use new `trading` namespace only; no reuse of `data_pipeline` or `executor` for venue list. |
| Adapter location breaks track boundaries | Keep interfaces and canonical types in a shared module that does not import `contracts` or `venues.hyperliquid`; implementations live in Poly vs HL code. |
| Scope creep into agent logic | This PR explicitly excludes any change to TA/Risk/Executor behavior; only config + interfaces + types. |

---

## Definition of Done

- [ ] `trading.venues` is in config schema and defaults to `["polymarket"]`.
- [ ] Venue adapter interfaces (and canonical types) are defined and documented in code.
- [ ] DOC-004 updated with config and roadmap reference.
- [ ] Unit tests for config and validation pass.
- [ ] All existing tests pass; no behavior change to Polymarket or Hyperliquid paths.
- [ ] PR doc (this file) is accurate and linked from Unified-Agents-Roadmap as “Phase 1 PR.”

---

## References

- `Docs/Unified-Agents-Roadmap.md` — target state, config approach, next steps
- `Docs/Trading-Tracks-Reality-Check.md` — current split (Poly vs HL)
- DOC-010 #39 — architectural gap (unified agents)
- DOC-009 — lesson: new venues must extend same agents via adapters + config
