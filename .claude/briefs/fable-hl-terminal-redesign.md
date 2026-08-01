# Brief — HL Trading Terminal Redesign (Position-First)

> **Model:** run this as **Fable**. You're invoked here specifically for your UI/design strength — bring it. Design like the best perps terminals; engineer to this repo's standards.
>
> **How to use:** Start a fresh session, `read .claude/briefs/fable-hl-terminal-redesign.md`, then work the three phases **in order**. **STOP at each gate** and wait for the operator (Dave) to approve before moving on. Do not skip ahead.

---

## 1. The problem (in the operator's words)

> "I cannot manage positions properly, and there are simply too many pieces of information that are not actionable."

Decoded: the Hyperliquid terminal is a firehose. When a position is live, the operator can't *see* his risk (stop / target / R-multiple / liquidation) or *act* on it (scale out, move stop to breakeven, adjust exits). Every pixel must earn its place by answering **"what do I do right now?"**

The mission is a terminal that adapts: **flat** → focus on entry readiness; **in-position** → focus on managing the trade.

---

## 2. Orientation — verified ground truth (read these to start; don't re-discover the gap)

These facts are confirmed. Read the files to internalise them; trust the gap analysis.

**Current terminal** — `frontend/views/HyperliquidTerminalView.tsx`
- 13 panels in a 3-column grid: TerminalHeader, SafetyBanner, TerminalHints, MobilePanelNav, **PositionCard**, ChartPanel, OrderTicketPanel, EventLogPanel, OrderBookPanel, RecentTradesPane, SignalsMetricsPanel, OpenOrdersPanel, AccountStatePanel.
- The noise the operator means: full event log, raw order-book depth, signals metrics, account state — all shown at full weight even when irrelevant to managing a live position.

**The dead centrepiece** — `frontend/components/hyperliquid/PositionCard.tsx`
- 6 read-only `StatTile`s (Size, Entry, Mark, Unrealized, PnL%, Margin) + a single **Close** button (full-close, opposite side). The Close button is **mis-wired** — fix it as part of Phase 3.

**The data gap** — `HLPositionState` (`src/dashboard_api/models/hl_account_models.py` + `frontend/schemas/hyperliquid.ts`)
- Has: symbol, side, size, entryPrice, markPrice, unrealizedPnlUsd, unrealizedPnlPct, marginUsedUsd, leverage, lastUpdated, source.
- **Missing everything that makes a position manageable:** stop price, take-profit target(s), R-multiple, initial risk (1R), liquidation price, trailing-stop level, time-in-trade / opened-at, and the setup/confidence/regime that opened it.

**Those values already exist — they're just never surfaced.** The SPEC-009 exit engine computes them:
- `src/exits/chandelier.py` (trailing stop), `src/exits/target_planner.py` (targets)
- `src/agents/hl_executor_agent.py`, `src/agents/hl_risk_agent.py`, `src/risk/loss_limits.py` (stop / R / loss limits)
- Live position state in Redis: `hl:executor:positions`.

**Actions wired today** — `src/dashboard_api/routes/hyperliquid.py` + `services/hl/manual_orders.py`
- Place paper order, cancel paper order, full close, reset halt. **No partial close / scale-out, no move-to-breakeven, no adjust stop/target.**

**Snapshot path** — bootstrap `GET /hl/bootstrap` + SSE `GET /hl/stream`; builders in `src/dashboard_api/services/hl/{terminal,positions,snapshot_views}.py`. New fields must flow through **both** bootstrap and the stream.

**Design system (reuse it, don't reinvent)** — `frontend/components/ui/` (shadcn-style: badge, button, card, input, panel-header, pill-tabs, section-label), `frontend/components/hyperliquid/StatTile.tsx`, Zustand stores in `frontend/stores/hyperliquid`, theme tokens in `frontend/index.css`.

---

## 3. Hard constraints (non-negotiable — violating these fails the work)

- **Track boundaries:** this is **Hyperliquid** code. HL must **NOT** import from `src/contracts/`. HL uses `src/domain/` event types + `venues.hyperliquid.*`. (`CLAUDE.md` → Track Boundary Rules.)
- **Safety, no exceptions:** never bypass risk checks or circuit breakers. Manual position actions are **PAPER only** (live manual orders are disabled). Any failure → **HALT**. Manual actions route **through** the risk/executor path — never mutate position state directly behind the engine's back.
- **Contract pitfalls:** `Side.LONG` / `Side.SHORT` (no BUY/SELL); `exchange_ts` is `int` milliseconds; `HLRiskLimits(config: dict)` takes a dict; `compute_size()` returning `0.0` during ATR warmup is expected. (`CLAUDE.md` → Contract Pitfalls.)
- **Tests:** `make test-hl` (never raw `pytest` — Makefile sets PYTHONPATH). Backend tests live in `tests/unit/`; frontend tests are co-located, run via `npm run test:ui`. **TDD: red → green → refactor.** `make lint` for fast checks.
- **Code standards:** small SRP files (~150-200 line ceiling), smart/dumb component split, reuse UI primitives, icon libraries not inline SVG, no emojis, schema-first types (Zod → `z.infer`). (jbuitenhuis `shared` plugin standards apply.)

---

## 4. Design references & tools

- **Layout gold standard:** Hyperliquid trade screen — https://app.hyperliquid.xyz/trade/ETH (chart-centric, docked position/orders, tight dark density).
- **Operator's fintech references (Mobbin, login-gated — you can't fetch these):**
  - https://mobbin.com/screens/7cef61a7-167f-4abd-ab8a-effc2538da6f
  - https://mobbin.com/screens/c26a5185-2683-4078-9f93-8fc6ddabafb6
  - **In Phase 1, ask Dave to screenshot/describe these** and tell you which patterns drew him to them.
- **Skills to invoke:** `frontend-design` (quality bar — distinctive, non-generic), `figma-use` + `figma-generate-library` + `figma-generate-design` (Phase 2), `ui-ux-auditor` (self-check before each gate).
- Use the Figma MCP for Phase 2. **The design file is ready and confirmed MCP-drivable** (blank, page `0:1`): **https://www.figma.com/design/RuwlHM52uFY7T2lRklPopz/AI_Trading_BotV2?node-id=0-1** . (An earlier `/site/` Sites link could not be driven — ignore it.)

---

## 5. A starting point of view (a seed for Phase 1 — argue with it, don't just accept it)

What an actionable position-management module likely contains. Treat as a hypothesis to refine with Dave, not the final design.

**In-position state — the centrepiece:**
- **Identity row:** symbol · LONG/SHORT · size · leverage · entry · live mark.
- **The number that matters:** live uPnL in **$ and R** (R is the trader's native unit — see the DoopieCash method memory: risk-per-trade %, stop-derived sizing, scale-out TP splits).
- **Risk frame:** 1R (initial risk in $ and price distance) · current stop + distance-to-stop (% and R) · liquidation price + distance · target(s) + distance · trailing-stop level when active.
- **Price ladder** (highest-leverage element): entry / stop / mark / target(s) / liq on one visual scale so you *see* where price sits relative to your exits. This is what most "managing" actually is.
- **Lifecycle:** time-in-trade · setup/regime/confidence at entry · exit-engine state ("trailing active", "breakeven locked", "target 1 hit").
- **Actions:** Close (full) · Close % with scale-out presets (25/50/75 + custom — the TP-split method) · Move stop → breakeven · Adjust stop · Adjust/add target. ≤2 clicks each, paper-safe.

**Flat state:** drop the management UI; surface entry readiness — signal, regime, confidence, the order ticket — and **collapse** the firehose (event log, raw depth, account state) into a secondary rail or tabs.

---

## 6. The open architecture fork you must resolve WITH Dave (Phase 1)

The bot **autonomously manages exits** (stop, trail, targets) via the SPEC-009 engine. Manual operator actions must coexist without racing it. Bring Dave a recommendation among:
- **Override:** a manual action writes a one-shot intent the executor applies atomically (e.g. a `hl:manual_intent:{symbol}` stream consumed alongside `hl:risk_approved`); engine keeps managing otherwise.
- **Pause-automation:** taking manual control flags the symbol so the engine stops auto-managing exits until released ("operator has the wheel").
- **Co-pilot:** manual actions adjust the engine's targets/stop *inputs*, and the engine continues from the new values.

This choice drives both the UX (what the buttons promise) and the backend (how intents are applied). **Do not build Phase 3 until this is settled.**

---

## 7. The engagement — three phases, three gates

### Phase 1 — Align on UI elements   ⟶ GATE: Dave approves before any Figma
Deliverables (as a short markdown doc + a low-fi wireframe, ASCII or a single quick Figma frame):
1. **IA proposal:** what each of the 13 panels becomes — kept / collapsed / cut / merged — for both flat and in-position states.
2. **Element inventory** for the position-management module (every field + every action, mapped to whether the data exists today or needs Phase-3 backend work).
3. **The two states** (flat vs in-position) and how the terminal transitions.
4. **Recommendation on the §6 automation fork.**
5. **Request** the two Mobbin references from Dave.
Ask sharp questions. **STOP for approval.**

### Phase 2 — Build in Figma   ⟶ GATE: Dave approves the comps
- Build into the ready design file (blank, page `0:1`): **https://www.figma.com/design/RuwlHM52uFY7T2lRklPopz/AI_Trading_BotV2?node-id=0-1**
- Build **tokens → components → screens**, section by section, binding to the `index.css` token values (don't hardcode). Mirror real component states (flat, in-position, loading, error).
- Post screenshots at each milestone via the Figma MCP. **STOP for approval.**

### Phase 3 — Full-stack wiring   ⟶ GATE: tests green + Dave review
First, **write your own implementation brief** (to `.claude/briefs/`) and get a nod. Then, TDD throughout:
- **Backend — surface exit state:** extend `HLPositionState` (Pydantic model + Zod schema in lockstep) with stop / target(s) / R-multiple / initial-risk / liquidation / trail / opened-at / setup / confidence / regime, sourced from the exit-engine state. Thread through **both** `/hl/bootstrap` and `/hl/stream`.
- **Backend — actions:** add paper-only endpoints for partial-close, move-to-breakeven, adjust-stop, adjust-target, applied via the §6 path you agreed — **through** risk/executor, no bypass, failure → HALT.
- **Fix the mis-wired Close button.**
- **Frontend:** build the new components (smart/dumb split), wire to stores/hooks, reuse primitives.
- **Verify:** `make test-hl` + `npm run test:ui` green; run `/e2e`; restart `scripts/run_hl.py` if backend changed. **STOP for review.**

---

## 8. Working agreement

- Branch via the worktree workflow in `CLAUDE.md` (commit WIP on master first). Atomic Conventional Commits.
- **Model tiering:** keep design + architecture + the safety-sensitive executor wiring on Fable/Opus; you may delegate mechanical fan-out (schema mirroring, test scaffolding, doc updates) to **Sonnet** sub-agents.
- Read at session start: `Docs/Architecture_Specs/SPEC-009` (exit engine), `Docs/HL-Architecture.md`, `Docs/Trading-Tracks-Reality-Check.md`, `Docs/DOC-010-Snag_List.md`, `Docs/DOC-009-Lessons_Learned.md`. Update DOC-009/DOC-010 at the end.

## 9. Definition of done

With a live paper position, the operator can — in ≤2 clicks each — read entry/stop/target/liq/R off a price ladder, close a chosen %, move the stop to breakeven, and adjust exits, all paper-safe and without fighting the autonomous engine. Flat-state noise is collapsed. The Figma `/design/` file matches the shipped UI. `make test-hl` + `npm run test:ui` + `/e2e` green.
