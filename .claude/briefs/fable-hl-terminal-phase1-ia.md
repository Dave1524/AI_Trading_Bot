# Phase 1 — HL Terminal IA & Element Alignment

> Deliverable for the Phase 1 gate of `fable-hl-terminal-redesign.md`. Everything below is
> grounded in code read 2026-06-10 (executor/risk agents, SPEC-009, snapshot services,
> current frontend). Status tags: **HAVE** (flows to UI today) · **REDIS** (in Redis, UI
> ignores it) · **MEMORY** (in executor process memory, never published) · **JOIN** (in
> `hl:trade_log:{id}` / pre-trade context, joinable once position carries `trade_id`) ·
> **NEW** (engine capability that does not exist yet).

---

## 0. Design thesis

**The engine trades entries; the operator manages risk.**

The SPEC-009 engine decides when to get in, sizes from the stop, and enforces exits. The
operator's actual job with a live position is exit management: where is my stop, what is my
R, do I scale out, do I lock breakeven. The terminal should therefore have two faces:

- **Flat** → make the *engine's intent* legible: is it ready to trade, what is it seeing,
  why did risk last say no.
- **In-position** → make the *operator's risk* legible and actionable: one price ladder,
  one R-frame, ≤2-click actions that cooperate with the engine.

Every panel below is judged against one question: *does it change what I do right now?*

---

## 1. The two states + transitions

| | **FLAT** | **IN-POSITION** |
|---|---|---|
| Trigger | no entry for selected symbol in `hl:executor:positions` | entry exists for selected symbol |
| Right rail | Entry Readiness + manual ticket | **Position Command Center** |
| Chart | plain candles | candles + entry/stop/target price-lines (lightweight-charts v5 `createPriceLine` — cheap) |
| Firehose (book/tape/log) | collapsed to tabs | collapsed to tabs |

- Transition is **automatic** on the SSE snapshot (1.5 s cadence), animated, no user toggle.
  A fill flips the rail to the Command Center; a close flips it back and surfaces the
  realized result of the trade just closed (toast + trade-timeline entry).
- **HALTED is an overlay, not a third layout**: kill switch / circuit breaker / stale feed /
  session-drawdown pause re-skin the frame (ribbon + disabled actions) on top of whichever
  state is active. Today `hl:executor:paused` (session-drawdown pause, Story 221) is
  **invisible to the UI** — the ribbon must surface it.
- **Multi-symbol** (BTC + ETH today): terminal stays symbol-scoped. Cross-symbol
  visibility comes from two Kraken-style surfaces: **open-position pills in the footer
  status bar** (● BTC LONG +0.45R · ETH —; click = switch symbol) and the **Positions tab
  in the bottom dock** (all symbols, with R/stop/state columns). Together they structurally
  replace the "fills on other symbols" terminal hint, which exists only because positions
  on unselected symbols are currently invisible.

---

## 2. IA proposal — disposition of the 13 panels

| # | Panel | Flat | In-position | Verdict & notes |
|---|-------|------|-------------|-----------------|
| 1 | TerminalHeader | keep | keep | Symbol switcher, price, 24h, funding countdown, connection, PAPER badge. Stays tight. |
| 2 | SafetyBanner | merge | merge | → **System Ribbon** under header. Renders only when not nominal. Adds the missing `hl:executor:paused` state + CB consecutive-rejects. Keeps Reset-halt button. |
| 3 | TerminalHints | **cut** | **cut** | All three hints were compensating for IA gaps: fills-on-other-symbols → footer position pills + Positions tab; stale features/signal → System Ribbon. |
| 4 | MobilePanelNav | keep (rework) | keep (rework) | Regroup to the new IA: Chart / Position / Activity. |
| 5 | PositionCard | **replace** | **replace** | Flat → **Entry Readiness card**; in-position → **Position Command Center** (§3). The 6 StatTiles + mis-wired Close die. |
| 6 | ChartPanel | keep | keep | Visual anchor in both states. In-position gains entry/stop/target/liq price-lines + existing fill markers. Stop line moves live as BE/trail advances — the ladder and the chart are the same model, two renderings. |
| 7 | OrderTicketPanel | **promote** | demote to tab | Flat: it's the primary manual action. In-position: behind a "Ticket" tab — position actions take its slot. Phase 3 must reroute it through the engine (§5, fork bonus) — today manual orders live in a process-local API dict the executor never sees. |
| 8 | EventLogPanel | **→ Events dock tab** | **→ Events dock tab** | Becomes the **Events** tab of the bottom dock (chronological, all symbols), plus a per-trade **Trade Timeline** filter when in-position (filled → stop verified → BE locked → trail advanced → exit). Today's "event log" is synthesized per-snapshot with fake timestamps — Phase 3 replaces it with a real executor-emitted event stream. Sibling **Decisions** tab (new, Dave's "reasons") surfaces *why*: risk rejects with reason, churn-suppressions, pre-trade blocks, engine exits with exit_reason — the HL analog of Polymarket's `executor:decisions` stream. |
| 9 | OrderBookPanel | demote to tab | demote to tab | Raw depth is not actionable at paper 1 s cadence. Keep a one-line **microstructure chip** (spread bps · imbalance) in the account strip — those two numbers are exit-slippage context. |
| 10 | RecentTradesPane | demote to tab | demote to tab | Tape is ambience. |
| 11 | SignalsMetricsPanel | **merge into Entry Readiness** | shrink to context chip | Flat: signal/setup/confidence/regime + **last risk-reject reason from `hl:risk:feedback:{symbol}`** (exists in Redis with TTL 300 s, currently invisible — the single most actionable flat-state datum: *why isn't it trading?*). In-position: one-line chip (regime · last signal). |
| 12 | OpenOrdersPanel | shrink (manual orders) | **merge into Command Center** | In-position it must show the *engine's* working exit orders (stop + TP, with prices) — currently invisible. Today it shows only the fake manual book. |
| 13 | AccountStatePanel | **replace** | **replace** | → single Kraken-style **footer status bar**: connection dot · equity · day realized PnL vs loss cap (read `hl:executor:realized_pnl` — exists, UI ignores it; panel currently hardcodes equity $10k and realized $0) · open portfolio heat in R vs `max_portfolio_heat_R` · spread/imbalance chip · open-position pills. |

Net: 13 panels → 5 always-visible regions (Header, Ribbon*, Chart, right-rail card,
Footer status bar) + 1 tabbed bottom dock (**Positions · Events · Decisions** · Ticket* ·
Book · Tape — Kraken Pro dock pattern; first three per Dave's gate answer). *conditional.

---

## 3. Position Command Center — element inventory

### Identity row
| Element | Source | Status |
|---|---|---|
| symbol · side · size | `hl:executor:positions` | **HAVE** |
| entry · mark | position + REST display price | **HAVE** |
| leverage | hardcoded `1.0` in `snapshot_views.current_position` | **HAVE-ish** — paper is effectively 1×; show "1× paper" honestly, design the slot for live |

### The number that matters
| Element | Source | Status |
|---|---|---|
| uPnL $ / % | computed in view builder | **HAVE** |
| **uPnL in R** | needs `r_distance` (executor `_OpenPosition.r_distance`) | **MEMORY** → publish |
| 1R in $ and price distance | `r_distance × size` | **MEMORY** → publish |

### Price ladder (the centrepiece)
| Rung | Source | Status |
|---|---|---|
| stop (live, incl. BE/trail moves) | `stop_px` **already in** `hl:executor:positions` (published for the heat engine) — view builder ignores it | **REDIS** — surfaceable with a view-builder change only |
| distance-to-stop (% / $ / R) | derived | derived |
| entry / mark | — | **HAVE** |
| target(s) | executor `target_px` (single TP today) | **MEMORY** → publish |
| trailing level + "trailing active" | `stop_px` + lifecycle == TRAILING; `peak_mark_px` for the anchor | **MEMORY** → publish lifecycle + peak |
| liquidation | computed nowhere; perps-guard formula exists (`src/risk/hl_perps_guard.py`) but only as an entry gate | **NEW (derivable)** — meaningless at 1× paper; render the rung as "—" until leverage is modeled |

### Risk / lifecycle frame
| Element | Source | Status |
|---|---|---|
| engine state ("Protected · trailing", "BE locked") | `TradeLifecycle` enum | **MEMORY** → publish (it's already written per-trade to `hl:trade_log`, but the position key is the live source) |
| live MAE / MFE in R | `TradeJournal` samples every cycle | **MEMORY** → publish |
| time-in-trade | `filled_ts` | **MEMORY** → publish |
| time-stop countdown | `time_stop_sec` − time-in-trade | derived once `filled_ts` published — "engine exits this trade in 12 m" is highly actionable |
| setup · confidence at entry | trade log hash | **JOIN** (publish `trade_id` on the position, or denormalize) — note confidence is currently a fixed 0.65 stub (separate open brief); display it honestly |
| regime at entry | only read at *close* for the journal | **NEW** — capture at fill |
| stop basis (atr/structure/hybrid, k) | `StopPlan` inside `pre_trade_context` | **JOIN** — details popover, not headline |

### Actions
| Action | Today | Phase-3 work |
|---|---|---|
| Close 100 % | **mis-wired**: posts to the API's process-local fake order book; `hl:executor:positions` untouched, UI says "Position closed." while the engine still holds it | route as intent → executor `_close_position` (exit_reason `manual_close`); CB-safe (`record_flatten`) |
| Close X % (**% selector**: quick chips 25/50/75 + free % input + size/$ preview) | does not exist anywhere — executor has **no partial-close logic** (`PARTIAL_EXIT` state is never entered; `partial_size_pct` is planned but never executed) | **NEW engine capability** + intent: one generic `partial_close(pct)`. Strategy-specific split plans (e.g. DoopieCash 30/30/40) are later sugar on top of the same primitive — per Dave: scale-out is strategy-dependent, the UI just provides the selector |
| Move stop → breakeven | engine does it automatically at 1R | manual intent = set stop to `entry ± 0.1·ATR` early; pure plan mutation |
| Adjust stop | does not exist | intent; **tighten-only** (recommendation §4) |
| Adjust / clear target | does not exist | intent; clear = trail-only trade |
| Flatten all (panic) | per-symbol flatten exists internally | expose with confirm |
| Reset halt | works | keep |

All actions: ≤2 clicks, paper-only, optimistic-UI with an explicit ack/reject from the
executor (intents are acked — see §4).

---

## 4. The §6 automation fork — recommendation

**Co-pilot semantics on an override-style transport, with a hard ratchet rule.**

Mechanism: `hl:manual_intent:{symbol}` Redis Stream, written by the API, consumed by
`HLExecutorAgent` at the top of its 1 s cycle (before `_manage_active_trades`). The executor
stays the **single writer** of position state — the UI never mutates anything; it requests.
Each intent gets an explicit ack (applied / rejected + reason) the UI can render. This is
the only non-racing path: positions live in executor *process memory*; Redis is a published
view, and the API server is a different process.

Semantics per action class:
- **Closes (full/partial)** — one-shot commands through the existing `_close_position`
  path: journal close, realized PnL, trade-log exit reason, `record_flatten` (never trips
  the breaker).
- **Stop moves (BE / adjust)** — mutate the plan (`pos.stop_loss_px`); the engine *keeps
  managing from the new value*. Because the Chandelier trail already ratchets (only
  tightens), a manual tighter stop is never loosened by the engine — the merge rule is
  simply *effective stop = tightest of (manual, trail, protective)*.
- **Target changes** — mutate `pos.target_px`; engine enforces as before.

Stop-adjust policy (gate-resolved 2026-06-10): **policy is a strategy/engine concern, not
a UI concern** (Dave). The UI submits the intent; a config knob
(`manual_stop_widen_allowed`, default `false` = tighten-only) is enforced at the
risk-validation layer, and the UI just renders the ack/reject reason. Defined semantics for
both settings: tighten-only → effective stop = tightest of (manual, trail); widening
permitted → the trail's ratchet memory resets to the manual level and ratchets from there.
Either way the merge rule is deterministic — no trail/manual race.

Why not the alternatives:
- **Pause-automation** violates the SPEC-009 failure-safe axiom: while "operator has the
  wheel" nothing enforces the stop if he walks away — a naked position by design. It also
  doubles the UX (two regimes of who-owns-what).
- **Pure override** (one-shot only, engine otherwise unchanged) is ambiguous for persistent
  values: the next trail tick recomputes from the peak and silently supersedes a manual
  stop. Co-pilot + ratchet removes the race by construction.

Kill-switch interaction: while halted, only **risk-reducing** intents are accepted (close /
partial / tighten) — consistent with the engine, whose stop-watcher keeps protecting open
positions during a halt while new entries are blocked.

Bonus (recommended in Phase-3 scope): manual *entries* ride the same intent stream, which
kills the process-local `_MANUAL_ORDERS` fake book entirely — everything the terminal shows
becomes engine-real. This is also the root fix for the mis-wired Close.

---

## 5. Low-fi wireframes

### In-position (desktop)

```
┌ BTC ▾ · mark 104,231 · oracle 104,228 · 24h +1.2% · vol 377M · fund 00:12:31 · PAPER ┐
├ ⚠ RIBBON (only when not nominal): kill switch / CB / stale / session-paused  [Reset] ┤
├──────────────────────────────────────────┬───────────────────────────────────────────┤
│ CHART                                    │ POSITION — BTC · LONG · 0.042 · 1×        │
│   ─── TP 106,400 ───────────────         │ hero:  +0.45R   (+$13.9 · +0.32%)         │
│   ─── mark ─────────────────────         │───────────────────────────────────────────│
│   ─── entry 103,900 ────────────         │ LADDER    TP 106,400    +2.4% · +2.0R     │
│   ─── stop 103,250 ⚡trailing ───         │           ▸ mark 104,231                  │
│   (fill markers as today)                │           entry 103,900                   │
│                                          │           stop 103,250   −0.9% · −1R ⚡    │
│                                          │           liq —  (1× paper)               │
│                                          │───────────────────────────────────────────│
│                                          │ 1R $31 · MAE −0.2R · MFE +0.6R            │
│                                          │ engine: TRAILING · BE locked  [Healthy]   │
│                                          │ in trade 4m12s · time-stop in 55m         │
│                                          │ setup hl_mean_reversion · conf 0.65       │
│                                          │───────────────────────────────────────────│
│                                          │ Close: [25%] [50%] [75%] [__%] [All]      │
│                                          │ [Stop→BE] [Adjust stop] [Adjust target]   │
├──────────────────────────────────────────┴───────────────────────────────────────────┤
│ DOCK: ▸Positions · Events · Decisions · Ticket · Book · Tape                          │
│   SYM  SIDE  SIZE   ENTRY    MARK     uPnL(R)  STOP→     TP→      STATE     AGE       │
│   BTC  LONG  0.042  103,900  104,231  +0.45R   103,250⚡  106,400  TRAILING  4m  [⋯]   │
├ ● online · equity $10,212 · day +$87 / cap −$300 · heat 1.0R/4R · 0.4bp · ● BTC +0.45R┤
```

### Flat

```
├──────────────────────────────────────────┬───────────────────────────────────────────┤
│ CHART (plain)                            │ ENTRY READINESS                           │
│                                          │ regime RANGE · ADX 18 · ATR 0.21%         │
│                                          │ last signal: hl_mean_reversion SHORT      │
│                                          │   conf 0.65 · 38s ago                     │
│                                          │ risk: ready · last reject:                │
│                                          │   "daily_loss" 2m ago                     │
│                                          │───────────────────────────────────────────│
│                                          │ MANUAL TICKET (paper)                     │
│                                          │ side/size/lev/type … [Submit]             │
├──────────────────────────────────────────┴───────────────────────────────────────────┤
│ DOCK: Positions(0) · Events · ▸Decisions(why no trade) · Ticket · Book · Tape         │
├ ● online · equity · day PnL/cap · heat 0R/4R · spread · BTC — · ETH — ────────────────┤
```

Layout rationale (gate-resolved 2026-06-10): Dave agreed the right rail belongs to
management (the engine does entries), and asked the dock to show **positions, events and
reasons** — which is the Kraken Pro bottom-dock pattern from his Mobbin references
(Balances · Positions · Open orders · Closed orders · Trades), repurposed for an
engine-driven terminal: **Positions · Events · Decisions**. Working exit orders fold into
the Positions table (STOP→/TP→ columns) and the Command Center.

Mobile: PanelNav groups → Chart / Position / Activity.

---

## 5b. Design language from the Mobbin references (Kraken Pro)

What the four screens encode, mapped to Phase-2 decisions:

- **Bottom tabbed dock** for tables (Balances/Positions/Open orders/Trades + add-tab) →
  our Positions/Events/Decisions dock. Same muscle memory, engine-flavored content.
- **Status chips** ("Healthy" on the Margin card) → engine-state chip in the Command
  Center (Protected/Trailing/BE-locked) and a heat-health chip in the footer.
- **One hero number** per surface (Total value w/ sparkline) → uPnL in **R** is the
  Command Center hero; equity stays in the footer, not competing.
- **Dense header stats strip** (LAST PRICE · INDEX · 24H CHANGE · 24H VOL · FEES) → our
  header: mark · oracle · 24h · volume · funding countdown · PAPER badge.
- **Persistent footer status bar** (Online dot + favorite tickers) → ours adds equity /
  day-PnL-vs-cap / heat / position pills — the always-on account truth.
- **Layout presets** ("Simple / Advanced / Create new layout") → out of scope for v1;
  the flat↔in-position adaptation is our (automatic) equivalent. Noted for later.
- **Toasts** for async acks ("Layout created") → intent ack/reject toasts (manual actions).
- Visual: very dark surface, single accent, monospace-leaning numerals, pill tabs — all
  already present as primitives (`pill-tabs`, theme tokens); Phase 2 binds to
  `index.css` tokens.

---

## 6. Phase-3 backend implications (sizing the wiring, no design surprises later)

1. **Publish, don't re-derive**: extend `_publish_state` to write the full per-position
   record (stop, target, r_distance, lifecycle, filled_ts, peak_mark, trade_id, setup,
   confidence, mae/mfe) — `HLPositionState` (Pydantic + Zod, lockstep) grows the same
   fields; flows through both `/hl/bootstrap` and `/hl/stream` automatically since both use
   `terminal.build_snapshot`.
2. **Intent stream + ack** (§4) + executor consumption + risk validation of intents.
3. **Partial close** is a genuinely new executor capability (size reduction, journal
   semantics for partial exits, `PARTIAL_EXIT` lifecycle finally used).
4. **Decision vocabulary** (gate addition, 2026-06-10 — design supplied by Dave from a
   prior session, verified against code): typed `EventKind`
   (signal/entry/exit/protect/reject/suppress/order/system) + canonical `ReasonCode`
   registry (`domain.code`, level derived from the table, never hand-set), single source
   of truth in `src/domain/` with a Zod mirror. This is the contract the Events tab,
   Decisions tab, and per-trade Timeline all render. Ships in three slices —
   **Slice 1 (exits)** is brief'd and implementable now, independent of this redesign:
   `.claude/briefs/hl-decision-vocabulary-slice1-exits.md` (kills "the log shows no
   exits"; projects trade-log hashes; adds `exit_ts`/`exit_px`). Slice 2 = rejects from
   `hl:risk:feedback`; Slice 3 = suppress/protect via an `hl:executor:decisions` stream
   (mirrors Polymarket's `executor:decisions`) — only the latest reject survives today,
   a stream gives history.
5. **Regime-at-entry capture** at fill; footer reads `hl:executor:realized_pnl`.
6. Kill the process-local manual order book (entries as intents).
7. **Stop-policy knob** `manual_stop_widen_allowed` (default false) enforced in intent
   validation, per the §4 gate resolution.

---

## 7. Gate resolutions (Dave, 2026-06-10)

1. **Mobbin references** = Kraken Pro (home/portfolio ×2, Advanced trade, Simple trade).
   Patterns extracted in §5b and folded into the wireframes.
2. **Stop policy** — "a strategy matter, not a UI matter." Resolved: config knob enforced
   at the engine/risk layer (§4); the UI is policy-free and renders ack/reject.
3. **Scale-out** — "strategy dependent, but should be a selector, like %." Resolved: %
   selector (chips + free input) over one generic `partial_close(pct)` primitive (§3).
4. **Layout** — deviation approved ("I agree this is a different setup"); dock contents
   set to **positions, events and reasons** → Positions · Events · Decisions tabs (§5),
   consistent with the Kraken dock pattern and with the existing Polymarket
   `executor:decisions` design.

Still flagged (no answer needed unless you disagree): liq rung shows "—" until leverage is
modeled; manual entries rerouted through the engine in Phase 3; confidence shown honestly
as the 0.65 stub until that separate fix lands.

**Gate CLEARED 2026-06-10:** Dave approved Phase 2 ("You can implement the new ui
design, let me know once you are ready in figma"). Phase 2 executes in a fresh session:
build tokens → components → screens into the Figma file `AI_Trading_BotV2` (page `0:1`,
https://www.figma.com/design/RuwlHM52uFY7T2lRklPopz/AI_Trading_BotV2?node-id=0-1),
binding to the `frontend/index.css` token values (dark theme: bg #08111e, surface
#101a2a / #162337, panel rgba(11,18,31,.82), border rgba(132,157,191,.18/.34), text
#e8f0ff / muted #8ea0bf / faint #7185a4, accent #3b82f6, accent-2 #0ea5a4, success
#00c853, danger #ff5252, warning #f59e0b, live #ff7849; fonts Space Grotesk /
JetBrains Mono). Screens: in-position, flat, halted-overlay variant (+ loading/error
states). Post screenshots per milestone; STOP at the comps gate.
