# Brief — HL Terminal Phase 4 (Shell Assembly: comps → live terminal)

> **Gate of:** `fable-hl-terminal-redesign.md` §7. Phase 1 IA (`fable-hl-terminal-phase1-ia.md`),
> Phase 2 Figma comps (`fable-hl-terminal-phase2-state.json`, file `AI_Trading_BotV2` /
> `RuwlHM52uFY7T2lRklPopz`), and Phase 3 wiring (Slices A/B/C — all SHIPPED on master) are done.
> This is the **final** phase: rebuild the terminal *shell* so the whole screen matches the
> approved comps. **Frontend-first; a few small additive backend reads (§4).**
>
> **Model:** Fable (or Opus) — this is UI/layout judgment + dense React assembly. Mechanical
> dumb-component builds + token plumbing + test scaffolding may go to **Sonnet** sub-agents.
>
> **How to use:** fresh session. `read` this brief + the IA doc + the phase-2 state ledger.
> Pull each comp's spec from Figma with `get_design_context` / `get_screenshot` using the node
> IDs in §2 as you build that region. TDD where there's logic; visual regions verify by
> screenshot against the comp. **STOP at the milestone gates marked GATE.**

---

## 0. Why this phase exists (read first)

Phase 3 delivered the **organs** — the executor publishes the full managed position record
(Slice A), exits/decisions have a typed vocabulary and flow to the event log (Slice B), and
manual actions are engine-real intents with acks (Slice C). What it did **not** do is rebuild
the **body**: the terminal is still the legacy 13-panel 3-column grid with the new
PositionCommandCenter dropped into it, rendered in whatever theme the global app toggle is set
to (hence the cream screenshot — the comps are dark).

The original locked scope (2026-06-10) was **"full terminal redesign, position-first — rework
all 13 panels."** This phase closes that: assemble the Phase-2 comps (S1 In-Position, S2 Flat,
S3 Halted) into the live `HyperliquidTerminalView` — dark tokens, system ribbon, chart-dominant
layout, the **Positions · Events · Decisions** bottom dock, and the footer status bar — driven
by the auto flat↔in-position state machine the IA specifies.

**Almost everything it renders already exists in the snapshot.** This is presentation and
layout, not new capability. The handful of genuinely-missing data points are small additive
backend reads, scoped in §4 with fallbacks so the frontend is never blocked.

---

## 1. Verified ground truth (trust these — don't re-discover)

### What's already live (post Slices A/B/C, on master `120591d`)
- **Position record** (`HLPositionState`, Pydantic `hl_account_models.py:19` + Zod
  `hyperliquid.ts:101`): side/size/entry/mark/uPnL$/% PLUS the Slice-A managed fields —
  `stopPx, targetPx, rDistance, lifecycle, openedAtMs, peakMarkPx, tradeId, atrAtEntry, maeR,
  mfeR, regimeAtEntry, timeStopSec, setupId, confidence` and derived
  `initialRiskUsd, rMultiple, stopDistancePct/R, targetDistancePct/R, trailActive, liqPx(null)`.
  Flows through BOTH `/hl/bootstrap` and `/hl/stream` via `terminal.build_snapshot`.
- **Event log** (`HLEventLogEntry`, `kind ∈ signal|entry|exit|protect|reject|suppress|order|system`,
  `reasonCode`): `event_log()` emits entry + exit + **partial-exit** (`pexit-…`, `exit.manual`)
  rows. The typed registry is `src/domain/decision_vocabulary.py` (`EventKind/ReasonCode/REASONS`,
  Zod mirror in `hyperliquid.ts`). **Today it emits exits but NOT rejects/suppress** (vocabulary
  Slices 2/3 were never shipped) — see §4 Decisions-tab note.
- **Manual intents** (Slice C): `useManualIntents(symbol, refreshSnapshot)` →
  `{handlers:{close, closePartial, stopBreakeven, adjustStop, adjustTarget}, toast, pending,
  dismissToast}`. Dumb comps `ClosePctSelector`, `ActionRow`, `ToastAck` exist and are wired into
  `PositionCommandCenter`. The fake-book close path is deleted.
- **Existing assembled pieces** (Slice A) to **keep and reuse**: `PositionHero`, `PriceLadder` +
  `LadderRung` + `positionLadder.ts`, `PositionRiskFrame`, `EngineStateChip`, `StatTile`,
  `formatters.ts`.

### The current shell (what this phase replaces)
- `frontend/views/HyperliquidTerminalView.tsx` — 13-panel 3-column grid (TerminalHeader,
  SafetyBanner, TerminalHints, MobilePanelNav, PositionCommandCenter, ChartPanel,
  OrderTicketPanel, EventLogPanel, OrderBookPanel, RecentTradesPane, SignalsMetricsPanel,
  OpenOrdersPanel, AccountStatePanel). This file is the primary rewrite target.
- The terminal is one route inside a **shared app shell** (`frontend/App.tsx`): a cross-route nav
  + a global **dark/light theme toggle** persisted to `localStorage['polyscalper-theme']`
  (`data-theme` on `<html>`). The comps are **dark-only**. **Gate decision D1 (§6).**
- Tokens already match the comps: `frontend/index.css` `:root` carries the exact dark palette the
  IA §7 lists (`--color-bg #08111e`, surface/panel/border, accent `#3b82f6`, success/danger/etc.).
  The comps were built binding to these names. **So there is no token migration — the variables
  exist; this phase consumes them.** The only tint gotcha that bit Figma (solid-paint-can't-carry-
  opacity) does NOT apply in CSS — use `color-mix()` / rgba as the existing components already do.

### Stores + hooks (the data is already in the client)
- Split Zustand stores in `frontend/stores/hyperliquid.ts`: `useSessionStore` (symbol, timeframe,
  connection, mobilePanel, lastSyncAt), `useMarketStore` (topBar, market, chartMarkers),
  `useOrderBookStore`, `useTradesStore` (recentTrades, openOrders, eventLog), `useAccountStore`
  (account, position), `useSignalStore` (signals, systemStatus, terminalHints). `applyHLSnapshot`
  fans a snapshot into all six. The whole comp set reads from these — no new fetching.
- `useHLBootstrap` / `useHLStream` / `useHLCandles` / `useHaltReset` / `useOrderCancel` /
  `useOrderTicket` / `useManualIntents` — all in place.

---

## 2. The comps — Figma source of truth (pull specs by node as you build)

File `AI_Trading_BotV2` key `RuwlHM52uFY7T2lRklPopz`. Use `get_design_context` for layout/spacing
and `get_screenshot` for visual verification. **Screens** (page `🖥 Screens — HL Terminal` `12:5`):

| Screen | Node | Renders |
|---|---|---|
| S1 · In-Position | `58:2` | header → ribbon → chart+Command Center → dock → footer, with a live position |
| S2 · Flat | `72:110` | same frame, right rail = Entry Readiness + Ticket; dock Positions(0)/Decisions |
| S3 · Halted | `78:145` | halted overlay re-skin (ribbon + disabled actions) on top of a state |
| S4 · States | `82:233` | loading / error / empty references |

**Terminal modules** (page `📟 Components / Terminal` `12:4`) — map to React. Build to the comp,
reuse the existing component where one already exists:

| Figma comp | Node | React target |
|---|---|---|
| SystemRibbon | `35:16` | **NEW** `SystemRibbon.tsx` (replaces SafetyBanner; +paused +CB-rejects) |
| TickerStat | `34:2` | header stat cells (rework TerminalHeader to the comp) |
| PriceLadder / LadderRung | `37:3` / `36:28` (+variants `36:3/8/13/18/23`) | **REUSE** `PriceLadder.tsx`/`LadderRung.tsx` — restyle to comp |
| EngineStateChip | `38:35` | **REUSE** `EngineStateChip.tsx` — restyle |
| PositionPill | `38:56` | **NEW** footer + dock position pill |
| ClosePctSelector | `39:23` | **REUSE** (Slice C) — restyle to comp |
| ActionRow | `39:52` | **REUSE** (Slice C) — restyle to comp |
| DockTab | `40:41` | **NEW** `DockTab.tsx` (reuse `ui/pill-tabs` if it matches) |
| PositionsRow | `40:42` | **NEW** `PositionsRow.tsx` (dock Positions table row) |
| EventRow | `48:60` | rework `EventLogPanel` row to the comp |
| DecisionRow | `49:53` | **NEW** `DecisionRow.tsx` (dock Decisions row) |
| ToastAck | `50:47` | **REUSE** (Slice C) — restyle |
| Panel / PanelHeader / KeyValue / Badge / Button / Input / StatusDot / StatTile | `31:5 / 31:2 / 32:11 / 25:14 / 26:42 / 29:8 / 28:10 / 30:18` | map to existing `ui/*` + `StatTile`; restyle only if the comp diverges |

The state ledger (`fable-hl-terminal-phase2-state.json`) has the full node map + text-style /
effect-style IDs + the build gotchas. Component dimensions/spacing: read from the comp, don't guess.

---

## 3. Target IA — what the shell assembles (from IA §2/§5)

13 panels → **5 always-visible regions + 1 tabbed dock**. Auto flat↔in-position; halted is an
overlay, not a third layout.

```
┌ HEADER  symbol ▾ · mark · oracle · 24h · vol · funding · PAPER ───────────────┐
├ RIBBON  (only when not nominal) kill switch / CB / stale / session-paused [Reset]┤
├──────────────────────────────────┬────────────────────────────────────────────┤
│ CHART (dominant)                 │  RIGHT RAIL                                  │
│  candles + entry/stop/target     │   in-position → Position Command Center      │
│  price-lines + fill/exit markers │   flat        → Entry Readiness + Ticket     │
├──────────────────────────────────┴────────────────────────────────────────────┤
│ DOCK  ▸Positions · Events · Decisions   (Ticket·Book·Tape secondary)           │
├ FOOTER ● online · equity · day PnL / cap · heat R/maxR · spread · position pills┤
```

- **Header** (rework `TerminalHeader` to TickerStat comp): symbol switcher, mark/oracle, 24h,
  volume, funding countdown, connection, PAPER badge. Cut `TerminalHints` (IA: all three hints
  were IA-gap compensation; the dock + footer pills replace them).
- **Ribbon** (`SystemRibbon`, replaces `SafetyBanner`): renders only when not nominal. Surfaces
  kill switch, circuit breaker (incl. consecutive-rejects), stale feed, AND `hl:executor:paused`
  (session-drawdown pause, currently invisible — §4). Keeps the Reset-halt action.
- **Chart** (`ChartPanel` — keep, it's already the anchor): in both states. In-position gains
  entry/stop/target price-lines via lightweight-charts `createPriceLine` (the stop line moves live
  as BE/trail advances — same model as the ladder, two renderings). Fill/exit markers already flow
  from `chartMarkers`.
- **Right rail** — the state switch:
  - **in-position** → `PositionCommandCenter` (already built, Slice A+C) restyled to the S1 comp.
  - **flat** → **NEW** `EntryReadinessCard`: regime · ADX · ATR% · last signal (setup/side/conf/
    age) · risk-ready / **last-reject reason** (§4) — then the manual `OrderTicketPanel` below it.
- **Dock** (**NEW** `TerminalDock.tsx` + `DockTab`): Positions · Events · Decisions always; Ticket
  /Book/Tape as secondary tabs (demote `OrderBookPanel`/`RecentTradesPane`/`OrderTicketPanel`).
  - **Positions** (`PositionsRow`): all symbols (BTC+ETH), columns SYM·SIDE·SIZE·ENTRY·MARK·uPnL(R)
    ·STOP→·TP→·STATE·AGE; row click switches symbol; `⋯` opens per-symbol actions.
  - **Events** (rework `EventLogPanel` → `EventRow`): chronological, all symbols, the typed kind
    chips already shipped (entry/exit/partial). In-position adds a per-trade **Trade Timeline**
    filter (filled → stop verified → BE locked → trail advanced → exit) off the same event stream.
  - **Decisions** (`DecisionRow`): the *why* — engine exits with reason (HAVE), and rejects/
    suppress/pre-trade-blocks (PARTIAL — §4).
- **Footer** (**NEW** `FooterStatusBar.tsx`, replaces `AccountStatePanel`): connection dot ·
  equity · day realized PnL vs loss cap · portfolio heat in R vs max · spread/imbalance chip ·
  open-position pills (`PositionPill`; click = switch symbol).
- **Mobile** (`MobilePanelNav` rework): groups → Chart / Position / Activity.

### State machine (IA §1)
- Trigger: `useAccountStore().position` present for the selected symbol → in-position; else flat.
- Transition automatic on the SSE snapshot (1.5 s), animated, no user toggle. A close flips back to
  flat and surfaces the realized result (the Slice-B exit event + a `ToastAck`-style result).
- **Halted overlay**: `systemStatus.halted` (kill switch / CB / stale / paused) re-skins the frame
  (ribbon visible + actions disabled) over whichever state is active. Per Slice C, **manage actions
  stay enabled while halted** (the executor gate enforces risk-reducing-only) — so on the halted
  overlay, disable *entry* (ticket/Submit) but keep close/partial/tighten live. Don't regress that.

---

## 4. Data availability — frontend-only vs. small additive backend

Build the shell against what's in the snapshot today; these are the only gaps, each with a
fallback so the frontend is never blocked. Treat the backend touches as **optional sub-tasks** —
ship the shell first, fill them as follow-ups if you'd rather keep this phase pure-frontend.

| Need | Status | Action |
|---|---|---|
| Position ladder / hero / engine state / actions | **HAVE** (Slice A+C) | pure frontend |
| Events tab (entry/exit/partial chips) | **HAVE** (Slice B) | pure frontend |
| Footer equity / day realized PnL | **PARTIAL** — `HLAccountState.realizedPnlUsd` field exists but `snapshot_views.account()` hardcodes equity `10_000` / realized `0` | tiny builder change: read `hl:executor:realized_pnl` (already published by the executor). Fallback: show equity from the account model, realized "—". |
| Footer portfolio heat in R | **DERIVABLE** | compute client-side from the positions list (`Σ open-R` from `rMultiple`/`rDistance`) vs a `maxPortfolioHeatR` constant; or add a snapshot field later. No backend needed for v1. |
| Footer spread / imbalance chip | **HAVE** — `HLSystemStatus.spreadBps` exists; imbalance derivable from `orderBook` store | pure frontend |
| Flat-state "last risk-reject reason" | **REDIS, not in snapshot** — `hl:risk:feedback:{symbol}` (hash `{reason, confidence, ts_ms}`, TTL 300 s) | small additive: project it into `HLSignalSummary` (Pydantic+Zod lockstep) in `terminal.build_snapshot`. Fallback: Entry Readiness omits the reject line for v1, flag it. |
| Decisions tab: rejects / suppress / pre-trade-blocks | **NOT SHIPPED** — vocabulary Slices 2/3 never built; only exits emit today | v1 Decisions tab shows **engine exits only** (already typed). Adding reject/suppress projection (from `hl:risk:feedback` + `churn_suppressed`/no-trade-zone logs) is a **follow-up vocabulary slice** — out of scope here; render the tab with what's available and a "more reasons coming" empty-state, OR drop the tab to a stub. **Gate decision D2 (§6).** |
| `hl:executor:paused` on the ribbon | **REDIS, not in snapshot** | small additive: surface `paused` in `HLSystemStatus`. Fallback: ribbon covers kill/CB/stale (already in status), paused added when wired. |

Net: the **shell is fully buildable frontend-only**; footer realized-PnL, flat-state last-reject,
and ribbon-paused are three small additive snapshot reads that improve fidelity. Do them as a
single backend sub-task (M0 below) or defer with the fallbacks.

---

## 5. Work plan — milestones (each ends green; GATE = stop for Dave)

> Build in this order so each milestone is independently verifiable against a comp screenshot.
> TDD for anything with logic (state machine, dock tab routing, footer derivations, ladder/pill
> formatting); pure-presentation regions verify by screenshot + a render/behavior test.

### M0 (optional, backend) — snapshot fidelity reads
Three additive, lockstep (Pydantic + Zod) reads, each with a `tests/unit/` projection test:
`account()` reads `hl:executor:realized_pnl` for equity/day-PnL; `HLSystemStatus.paused` from
`hl:executor:paused`; `HLSignalSummary.lastReject{reason,confidence,tsMs}` from
`hl:risk:feedback:{symbol}`. All optional/nullable so legacy snapshots validate. *Skip or defer
with §4 fallbacks if keeping this phase frontend-only.*

### M1 — theme lock + shell skeleton  **GATE**
- Resolve D1 (§6): force the terminal route to dark, OR make the comps theme-aware. Apply.
- Rebuild `HyperliquidTerminalView` to the 5-region + dock skeleton (empty regions, real grid).
  Extract the layout so regions are composable; keep the file within the SRP ceiling by delegating
  each region to its own component.
- Screenshot vs S1/S2 frame geometry. **STOP** — confirm the skeleton + theme match before filling.

### M2 — header + ribbon + footer (the frame)
- Rework `TerminalHeader` to the TickerStat comp; cut `TerminalHints`.
- `SystemRibbon` (replaces `SafetyBanner`): nominal→hidden; surfaces kill/CB/stale(+paused if M0);
  keeps Reset-halt (`useHaltReset`). Co-located test: renders only when not nominal; Reset wired.
- `FooterStatusBar` + `PositionPill`: connection · equity · day PnL/cap · heat R/maxR · spread ·
  pills (click→`setSelectedSymbol`). Tests: heat derivation, pnl-vs-cap tone, pill click.

### M3 — right rail state machine
- Flat↔in-position switch off `useAccountStore().position`, animated, halted-overlay aware.
- `EntryReadinessCard` (flat): regime/ADX/ATR · last signal · risk-ready/last-reject (M0 or omit).
- In-position rail = restyled `PositionCommandCenter` (already built). Verify manage-while-halted
  stays enabled (don't regress Slice C). Tests: state switch by store; halted disables entry only.

### M4 — bottom dock
- `TerminalDock` + `DockTab` (reuse `ui/pill-tabs` if it matches the comp): Positions · Events ·
  Decisions (+ secondary Ticket/Book/Tape demoted here).
- `PositionsRow` (all symbols, STOP→/TP→/STATE/AGE, row→switch symbol, `⋯`→actions).
- Events: rework `EventLogPanel` row to `EventRow`; add the per-trade Trade Timeline filter.
- Decisions: `DecisionRow` rendering exits today (+ rejects if M0/D2). Tests: tab routing, row
  formatting, Positions row click switches symbol, Timeline filter.

### M5 — chart price-lines + polish + audit  **GATE**
- `ChartPanel` in-position: entry/stop/target `createPriceLine` (stop line tracks live BE/trail).
- Mobile `MobilePanelNav` → Chart/Position/Activity.
- Motion/empty/loading/error states vs S3/S4 comps.
- Run `ui-ux-auditor` against the running terminal; fix findings. **STOP** — Dave reviews the
  full screen against the comps.

---

## 6. Open decisions for the gate (Dave) — resolve at M1

1. **D1 — Theme.** The comps are dark-only; the app has a global dark/light toggle. Recommend:
   **the HL terminal route forces dark** (it's a trading terminal; the comps assume it), leaving
   the toggle for the other routes — simplest, matches the comps exactly. Alternative: make every
   new terminal component theme-aware (light tokens already exist in `index.css`) — more work, and
   the comps were never designed/verified in light. **Recommend force-dark for this route.**
2. **D2 — Decisions tab scope.** Rejects/suppress/pre-trade-blocks need a vocabulary slice that was
   never built (§4). Recommend: ship the Decisions tab showing **engine exits only** now, with an
   honest empty-state, and treat reject/suppress projection as a **separate follow-up** (it's the
   IA's "Slice 2/3" decision vocabulary, not shell work). Alternative: pull it into M0 as a fourth
   backend read. **Recommend exits-only now, reject-projection as a follow-up brief.**
3. **D3 — M0 in or out.** Do the three snapshot reads in this phase (higher fidelity footer/ribbon/
   readiness) or defer with the §4 fallbacks to keep Phase 4 pure-frontend? **Recommend in** — they
   are tiny, additive, and the footer realized-PnL especially is load-bearing for "day PnL vs cap."

---

## 7. Constraints (hard — same as every HL slice)

- **HL track only.** No `src/contracts/` imports. Any backend touch uses `domain`/`venues.hyperliquid`,
  `Side.LONG/SHORT`, `exchange_ts` int ms, `HLRiskLimits(dict)`. Snapshot fields stay Pydantic+Zod
  **lockstep**, schema-first (Zod → `z.infer`), all new fields optional/nullable.
- **Safety unchanged.** This is presentation — do not alter the intent/risk/executor path. Preserve
  Slice C's "manage actions enabled while halted; entry disabled while halted." Manual actions remain
  requests through the engine; paper only; failure → HALT.
- **Code standards.** SRP files (~150–200 line ceiling — the new `HyperliquidTerminalView` MUST
  delegate regions to components, not balloon), smart/dumb split (smart containers read stores; dumb
  regions take props), reuse `frontend/components/ui/` + `StatTile` + the Slice-A/C components, icon
  libraries not inline SVG, no emojis. Don't hardcode colors — consume the `index.css` CSS variables
  the comps were built against (`color-mix()`/rgba for tints).
- **Tests.** Frontend co-located, `npm run test:ui`; `tsc -b`; `make lint`. Backend (M0) in
  `tests/unit/` named `test_hl_*.py`, `make test-hl` then `make test-unit` (registry/lockstep guards
  live outside the `-k test_hl` filter). Test behavior, not static styles.

## 8. Definition of done

`npm run test:ui` + `tsc -b` + (if M0) `make test-unit` green; `ui-ux-auditor` findings addressed.
With the running paper stack: the terminal renders dark, matches the S1/S2/S3 comps; flat↔in-position
switches automatically on fills/closes; the bottom dock shows Positions (both symbols, switchable) ·
Events (typed entry/exit/partial chips) · Decisions; the footer shows live equity/day-PnL/heat/pills;
the ribbon surfaces halts; chart carries entry/stop/target price-lines that track the live stop; and
every Slice-C action still works (close/partial/stop→BE/adjust, acked, manage-while-halted intact).
This is the LAST phase of the redesign → at the end update `Docs/DOC-009` + `DOC-010`, refresh
`memory/interfaces.md` with any new snapshot fields/components, and archive this brief.

---

## 9. Reference index (load as needed)

- IA + gate resolutions + token values: `.claude/briefs/fable-hl-terminal-phase1-ia.md`
- Figma node map + build gotchas: `.claude/briefs/fable-hl-terminal-phase2-state.json`
  (file `AI_Trading_BotV2` / `RuwlHM52uFY7T2lRklPopz`; screens S1 `58:2`, S2 `72:110`, S3 `78:145`)
- Phase 3 wiring (shipped) + DoD: `.claude/briefs/archive/fable-hl-terminal-phase3-wiring.md`
- Shipped interfaces (Slices A/B/C): `memory/interfaces.md` (search "Terminal Slice")
- Current shell: `frontend/views/HyperliquidTerminalView.tsx`; stores `frontend/stores/hyperliquid.ts`;
  tokens `frontend/index.css`; app shell + theme toggle `frontend/App.tsx`
