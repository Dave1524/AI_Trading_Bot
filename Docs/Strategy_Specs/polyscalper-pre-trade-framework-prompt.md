# PolyScalper: Pre-Trade Framework — Gap Analysis & Feature Planning Prompt

> Paste this into Claude Code with the PolyScalper repo linked.

---

## Context

You are working on **PolyScalper**, a multi-agent AI trading bot with two exchange integrations:
- **Hyperliquid** — perpetuals/spot crypto trading (primary focus)
- **Polymarket** — binary prediction market trading (secondary)

A new trading strategy framework has been identified based on @TraderMorin's Pre-Trade Framework: **9 structured questions every trade must answer before execution**. The goal is to encode this as a first-class decision layer in the Hyperliquid trading pipeline, specifically within and upstream of the Executioner agent.

The 9 questions are:
1. What is the narrative? (macro/news context)
2. What is the bias? (directional lean: bullish/bearish)
3. Where is the key level? (critical support/resistance anchor)
4. What is the setup? (repeatable, backtested pattern)
5. What is the trigger? (precise entry signal)
6. Where is the FTA (First Trouble Area)? (first opposition zone; partial TP or early warning)
7. Where is the stop loss? (thesis invalidation, not arbitrary pips)
8. What are my entry rules? (playbook for execution: size, confirmation, scale-in)
9. What are my exit rules? (predefined targets, partials, invalidation)

---

## /plan-feature Command

Run a full gap analysis before proposing any implementation. Use the following structured approach:

### Step 1 — Codebase Discovery

Map the following across the **Hyperliquid side only** (flag Polymarket parity only if the same code/interface is shared):

```
- Entry points for trade signal generation
- Agent pipeline order (which agents run, in what sequence)
- Where the Executioner agent lives and what inputs it consumes
- Risk management layer: what checks exist pre-execution
- How narrative/sentiment context is currently used (if at all)
- How key levels / support-resistance are identified
- How setup patterns are defined and matched
- How triggers are defined (what constitutes "entry signal"?)
- How FTA / partial TP zones are handled
- How stop loss is calculated (fixed? ATR-based? thesis-based?)
- Whether entry rules are explicit or implicit
- Whether exit rules are explicit or predefined
- Trade journaling: are pre-trade decision fields stored anywhere?
- Frontend: what trade metadata is displayed (is any of the 9 fields surfaced?)
```

### Step 2 — Gap Matrix

For each of the 9 framework questions, output a gap matrix:

| # | Question | Currently Exists? | Where | Gap Description | Hyperliquid Only? | Severity |
|---|----------|------------------|-------|-----------------|-------------------|----------|
| 1 | Narrative | | | | | |
| 2 | Bias | | | | | |
| 3 | Key Level | | | | | |
| 4 | Setup | | | | | |
| 5 | Trigger | | | | | |
| 6 | FTA | | | | | |
| 7 | Stop Loss | | | | | |
| 8 | Entry Rules | | | | | |
| 9 | Exit Rules | | | | | |

Severity scale: `MISSING` / `PARTIAL` / `EXISTS-WEAK` / `EXISTS-SOLID`

### Step 3 — Polymarket Parity Assessment

Answer explicitly:
- Is the pre-trade framework applicable to Polymarket binary markets?
- Are the relevant agents/interfaces shared or separate codebases?
- What is the incremental cost (lines of code, agent changes) to support both vs Hyperliquid only?
- Recommendation: Hyperliquid-only first, or build shared abstraction layer?

### Step 4 — Architecture Proposal

Based on the gap matrix, propose:

1. A `PreTradeValidator` agent or service (where it fits in the pipeline)
2. A `PreTradeContext` data model (the structured object that encodes all 9 answers)
3. Integration points: which existing agents produce inputs to this model
4. Executioner agent changes: what new checks/gates are required before order placement
5. Trade journal schema additions: what new fields to persist per trade
6. Frontend additions: which of the 9 fields to surface in the trade card/journal view

### Step 5 — Implementation Plan

Output a prioritized task list:

```
Phase 1 — Foundation (no behavior change, only data)
  - [ ] Define PreTradeContext schema
  - [ ] Add fields to trade journal model
  - [ ] Wire existing agent outputs into PreTradeContext

Phase 2 — Enforcement (Executioner gating)
  - [ ] Add pre-trade validation gate to Executioner
  - [ ] Implement FTA detection logic
  - [ ] Implement bias + narrative context injection

Phase 3 — Observability
  - [ ] Surface PreTradeContext in frontend trade cards
  - [ ] Add pre-trade checklist view to journal

Phase 4 — Polymarket (if recommended)
  - [ ] Evaluate shared abstraction
  - [ ] Adapt binary-market-specific fields
```

---

## Important Constraints

- **Do not modify any code during /plan-feature** — analysis only
- **Hyperliquid-first** — only recommend Polymarket parity if shared infrastructure makes it essentially free
- Flag any agent that would need significant rework vs. minor extension
- If narrative detection is missing entirely, flag it as a HIGH priority gap — it is the foundation of the framework
- The Executioner agent must remain a pure executor — pre-trade logic belongs upstream

---

## Output Format

Respond with:
1. Codebase map summary (bullet list)
2. Gap matrix (table)
3. Polymarket parity recommendation (1 paragraph with clear YES/NO/PARTIAL)
4. Architecture proposal (component diagram in ASCII or Mermaid)
5. Prioritized implementation plan

After gap analysis is complete, I will use these findings to draft a PR. Do not begin implementation until explicitly asked.
