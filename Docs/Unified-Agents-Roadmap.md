# Unified Agents Roadmap — One Set of Agents, Config to Switch Venue

**Status:** Target state / design. Not implemented.  
**Purpose:** Ensure we don’t build “another whole system.” The TA, Risk, Strategy, and Executor agents exist for a reason; they should be **venue-agnostic** and driven by configuration to trade Polymarket and/or Hyperliquid. This doc captures that target and how to get there.

---

## 1. Why This Matters

- The **agents were developed as the core decision layer**: TA (signals), Risk (sizing/veto), Executor (orders), plus Strategy. They should be the single place where “what to trade” and “how much” are decided.
- Today they are **only connected to the Polymarket data pipeline**. Hyperliquid is a separate process (`run_hl.py`) with its own strategies, OMS, and keys — effectively a second system.
- That was never the intended end state. The intent is: **one set of agents**, with a **simple config switch** to turn on/off trading for Polymarket and/or Hyperliquid. No duplicate “HL TA agent,” “HL Risk agent,” “HL Executor” — one TA, one Risk, one Executor that can consume either (or both) venue data.

---

## 2. Target State (Unified Agents)

| Principle | Target |
|-----------|--------|
| **Single agent set** | One TA agent, one Risk agent, one Executor agent (and one Strategy layer). No parallel “HL-only” agents. |
| **Venue = config** | Config specifies which venue(s) are enabled: e.g. `trading.venues: [polymarket]` or `[hyperliquid]` or `[polymarket, hyperliquid]`. |
| **Data source abstraction** | Agents read “market list,” “signals,” “liquidity/risk state” from a **venue-agnostic abstraction** (e.g. adapters that map Poly keys vs HL keys to the same logical inputs). |
| **Switch on/off** | Turning Polymarket or Hyperliquid on/off is a **configuration change** (and corresponding data pipelines running), not a different codebase or a separate process per venue. |

So: same agents; different data backends and execution adapters behind a clear interface; config decides which venues are active.

---

## 3. Configuration Approach (To Be Reviewed)

A minimal shape to support “switch venue on/off”:

- **Global trading config** (new or under existing `config/defaults.yaml` / schema):
  - `trading.venues`: list of enabled venues, e.g. `["polymarket"]`, `["hyperliquid"]`, or `["polymarket", "hyperliquid"]`.
  - Optional: `trading.venue_default` for “which venue to use when multiple are enabled and a single decision is needed” (if we ever need that).

- **Per-venue config** (already partly there):
  - Polymarket: `data_pipeline.*`, `executor.*` (paper_capital_usd, etc.), `risk.*`, market_ids / slug filters.
  - Hyperliquid: `config/hyperliquid.yaml` (or equivalent under main config): symbols, testnet, endpoints, risk/sizing params.

- **Runtime behavior:**
  - Data pipelines: Polymarket pipeline runs when `polymarket` is in `trading.venues`; HL ingestion (WS → Redis) runs when `hyperliquid` is in `trading.venues`. Both can run in the same process or separate (e.g. HL in same process as agents, or one “ingestion” process that writes to Redis for both).
  - TA: Consumes “market list” and “price/order book data” from **each enabled venue** via adapters (Poly: existing keys; HL: `hl:stream:*` / features). Writes signals to a **venue-qualified** key or a unified structure (e.g. `signal:ta:{venue}:{id_or_symbol}` or one schema with `venue` field).
  - Risk: Reads signals and trade log per venue (or unified with `venue`), applies same risk logic; writes venue-qualified or unified risk state (e.g. `risk:portfolio` per venue or one hash with venue in the key).
  - Executor: Reads risk state and signals; for each venue enabled, uses the **execution adapter** for that venue (Polymarket CLOB vs HL order client). One executor process, multiple adapters.

Config review should lock: where `trading.venues` lives (schema), how per-venue params are overridden (env vs file), and how we avoid breaking existing Poly-only or HL-only deployments.

---

## 4. What “Unified” Implies (Design Choices)

- **Key namespace:** Either (a) one unified namespace with a `venue` (or source) field in values, or (b) keep `signal:ta:*` vs `hl:signals:*` but have agents **read from both** and tag each decision with venue. The latter is less refactor up front; the former is cleaner long term. Decision: TBD in implementation phase.
- **Contracts / events:** Poly uses `contracts` (StrategySignal, LiquiditySnapshot, etc.); HL uses `domain` (Trade, L2Book, Signal). Unified agents will need either a single canonical “internal” signal/order type that both venues map to, or a thin adapter per venue that translates venue-specific structures into what TA/Risk/Executor expect. Recommendation: **canonical internal types** + venue adapters at the edges.
- **One process vs many:** Target is “one place to run the agents” (e.g. one process that runs TA, Risk, Executor) that can subscribe to Poly and/or HL data. Data ingestion can stay separate (Docker data_pipeline for Poly; HL WS in same process or a dedicated HL ingestion service that writes to Redis).

---

## 5. Lessons for Plans and PRs

- **Requirement that was missing:** “Agents are the single decision layer; they MUST be venue-agnostic and driven by config to trade Poly and/or HL.” That should be stated in the product/architecture docs and in any PR that adds a “second” pipeline (e.g. HL) so that the PR either implements the abstraction or explicitly defers it and links to this roadmap.
- **Going forward:** New venue or new data source should extend the **same** TA/Risk/Executor with a new adapter and config flag, not a new set of agents.

---

## 6. Next Steps (When Prioritized)

1. **PR-01 — Config + abstractions (initial PR):** Add `trading.venues` config and venue adapter interfaces (no agent behavior change). See **`Docs/PR-Unified-Agents-01-Config-and-Abstractions.md`**.
2. **HL Phase 4 — Risk + executor extraction (Hyperliquid sprint):** Standalone `HLRiskAgent` / `HLExecutorAgent`, `hl:risk_approved:*`, `HLRiskSource` / `HLExecutionAdapter`, and `run_hl.py --fully-decomposed`. See **`Docs/PR-Unified-Agents-04-HL-Risk-Executor-Extraction.md`**.
3. **Config review:** Decide exact schema for `trading.venues` and per-venue overrides; document in DOC-004 or config schema (done in PR-01).
4. **Adapter abstraction:** Define the minimal interface “TA needs from a venue” (market list, price/book, maybe candles) and “Executor needs” (place order, cancel, positions). Implement Poly adapter (wrap existing reads/writes) and HL adapter (read from `hl:stream:*` / `hl:signals:*`; write orders via HL client).
5. **Unify signal path:** Either unify key names (e.g. `signal:ta:{venue}:{id}`) with one schema, or keep separate keys but have TA/Risk/Executor iterate both and tag by venue.
6. **Single executor with venue routing:** Executor holds Polymarket adapter + Hyperliquid adapter; for each signal it checks `trading.venues` and routes to the right adapter. Risk state can be per-venue or unified; same idea.
7. **Retire duplicate path:** Once unified path is stable, deprecate the standalone “HL-only” agent (run_hl.py as the only path) in favor of “run agents with `trading.venues: [hyperliquid]` (and optionally polymarket).”

---

**Reference:** `Docs/Trading-Tracks-Reality-Check.md` describes current split. This doc describes the target and how to get there so the agents we built are the ones that trade both venues, with a simple config switch.
