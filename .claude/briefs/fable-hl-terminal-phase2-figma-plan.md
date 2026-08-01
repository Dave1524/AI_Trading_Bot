# Phase 2 — Figma Build Plan (HL Terminal Redesign)

> Execution contract for building the Phase-1 IA (`fable-hl-terminal-phase1-ia.md`) into the
> Figma file **AI_Trading_BotV2** (page `0:1`, blank — verified 2026-06-10):
> https://www.figma.com/design/RuwlHM52uFY7T2lRklPopz/AI_Trading_BotV2?node-id=0-1
> All values below are read from `frontend/index.css` + `frontend/components/ui/*` +
> `frontend/components/hyperliquid/StatTile.tsx` (verified 2026-06-10). Do NOT re-derive.
>
> RUN_ID: `dsb-hlterm-2026-06-10` · State ledger: `fable-hl-terminal-phase2-state.json` (same dir)

## 0. Status / blocker (2026-06-10)

- **BLOCKED on tooling, not design.** This session's `Figma` MCP server advertises only the 5
  read tools (`get_design_context`, `get_metadata`, `get_screenshot`, `get_variable_defs`,
  `get_figjam`). The write tool **`use_figma`** (and `generate_figma_design`, `whoami`, …)
  lives on the remote server `https://mcp.figma.com/mcp`; `claude mcp list` shows
  `plugin:figma:figma ✓ Connected`, but its tools never registered in-session (apparent
  dedup against the account-level Figma connector, which carries the read-only grant).
- **Unblock (in order):** (1) relaunch the session — the plugin server's full toolset should
  register as `mcp__plugin_figma_figma__*` or expand `mcp__Figma__*`; (2) if still 5 tools,
  re-authenticate the Figma connector (claude.ai → Settings → Connectors → Figma →
  reconnect) accepting the **edit/write** scope, and/or disable the duplicate account-level
  Figma connector so the plugin's server wins.
- Preconditions verified: target file open in Figma desktop, page `0:1` blank, read MCP OK.
- Execution skills to load before building: `figma:figma-use` + `figma:figma-generate-library`
  (+ `figma:figma-generate-design` at the screens milestone).

## 1. Execution rules (from skills — binding)

- Sequential `use_figma` calls only; ≤10 logical ops per call; `return` ALL created IDs.
- Update the state ledger JSON after every call (`{key → nodeId}`); never guess IDs.
- Fonts: verify exact styles via `listAvailableFontsAsync()` first. Expected:
  **Space Grotesk** Regular/Medium/Bold, **JetBrains Mono** Regular/SemiBold/Bold.
  CSS loads SG 400/500/700 + JBM 400/600/700/900 with `font-synthesis: none`, so CSS
  `font-semibold` on sans renders as **SG Bold (700)** — mirror that; mono semibold is a
  real JBM SemiBold (600).
- Variables: explicit scopes always (never ALL_SCOPES); WEB code syntax `var(--color-x)`.
- Milestones: post `get_screenshot` after M1, M2, M3 and per screen in M4. **STOP at the
  comps gate** (after M4) — no Phase-3 work.
- Per Dave's brief, milestone screenshots are post-and-continue; the only STOP is the comps gate.

## 2. M1 — Foundations (variables, text styles, effects, doc sheet)

### Collection `Color` — modes `Dark` (default) / `Light`

| Variable | Dark | Light | Scopes | codeSyntax WEB |
|---|---|---|---|---|
| color/bg | #08111E | #F3EFE8 | FRAME_FILL, SHAPE_FILL | var(--color-bg) |
| color/surface | #101A2A | #FFFAF2 | FRAME_FILL, SHAPE_FILL | var(--color-surface) |
| color/surface-2 | #162337 | #EFE3D0 | FRAME_FILL, SHAPE_FILL | var(--color-surface-2) |
| color/panel | rgba(11,18,31,.82) | rgba(255,250,242,.92) | FRAME_FILL | var(--color-panel) |
| color/border | rgba(132,157,191,.18) | rgba(64,49,33,.14) | STROKE_COLOR | var(--color-border) |
| color/border-strong | rgba(132,157,191,.34) | rgba(64,49,33,.26) | STROKE_COLOR | var(--color-border-strong) |
| color/text | #E8F0FF | #1B2330 | TEXT_FILL | var(--color-text) |
| color/text-muted | #8EA0BF | #5D6775 | TEXT_FILL | var(--color-text-muted) |
| color/text-faint | #7185A4 | #57607A | TEXT_FILL | var(--color-text-faint) |
| color/accent | #3B82F6 | #1D4ED8 | FRAME_FILL, SHAPE_FILL, TEXT_FILL, STROKE_COLOR | var(--color-accent) |
| color/accent-2 | #0EA5A4 | #0F766E | same as accent | var(--color-accent-2) |
| color/success | #00C853 | #0F9D58 | same as accent | var(--color-success) |
| color/danger | #FF5252 | #DC2626 | same as accent | var(--color-danger) |
| color/warning | #F59E0B | #B45309 | same as accent | var(--color-warning) |
| color/live | #FF7849 | #C2410C | same as accent | var(--color-live) |
| status/stopped | #6B7280 | #6B7280 | SHAPE_FILL, TEXT_FILL | var(--status-stopped) |
| status/starting | #F59E0B | #F59E0B | SHAPE_FILL, TEXT_FILL | var(--status-starting) |
| status/running | #10B981 | #10B981 | SHAPE_FILL, TEXT_FILL | var(--status-running) |

No primitive layer — the codebase token set is single-layer semantic; mirror it exactly
(deviation from the skill's primitives+semantic default, justified: code is source of truth).
Alpha'd usages (badge/button tints like `danger/12`) = bind paint color to the variable, set
paint opacity on the node (12% bg / 25% border / 18% hover are the recurring stops).

### Collection `Space` — 1 mode, scope GAP. 2,4,6,8,10,12,16,20,24,32 → `space/2` … `space/32`.
### Collection `Radius` — 1 mode, scope CORNER_RADIUS. `radius/md`=6, `radius/xl`=12, `radius/2xl`=16, `radius/full`=999.

### Text styles

| Style | Font | Size/LH | Tracking | Case | Mirrors |
|---|---|---|---|---|---|
| display/hero-r | JBM Bold | 30/36 | 0 | — | NEW: Command Center hero (uPnL in R) |
| value/lg | JBM SemiBold | 18/24 | 0 | — | StatTile value (`text-lg font-semibold font-mono`) |
| value/md | JBM SemiBold | 14/20 | 0 | — | prices, table emphasis |
| value/sm | JBM Regular | 12/16 | 0 | — | table numerals, tape |
| value/xs | JBM Regular | 10/14 | 0 | — | axis ticks, micro chips |
| label/section | SG Bold | 11/16 | 22% | UPPER | SectionLabel / PanelHeader / CardTitle |
| label/tile | SG Regular | 11/16 | 18% | UPPER | StatTile label |
| label/badge | SG Bold | 10/14 | 16% | UPPER | Badge |
| label/sub | SG Regular | 10/14 | 14% | UPPER | sublabels, header subtitle |
| label/tab | SG Bold | 12/16 | 12% | UPPER | PillTabs default (sm variant = label/badge metrics) |
| body/md | SG Regular | 14/20 | 0 | — | inputs, prose |
| body/md-bold | SG Bold | 14/20 | 0 | — | Button label |
| body/sm | SG Regular | 12/16 | 0 | — | secondary prose |

### Effect styles
- `effect/panel-glass` — INNER_SHADOW (0,1,0) rgba(255,255,255,.03) + BACKGROUND_BLUR 18 (mirrors `.terminal-panel`)
- `effect/overlay-float` — DROP_SHADOW (0,18,32) rgba(0,0,0,.32) (mirrors `.primary-nav__panel`)

### Pages
`📕 Cover` · `🎨 Foundations` · `🧩 Components / Core` · `📟 Components / Terminal` · `🖥 Screens — HL Terminal`
(grouped component pages, not one-per-atom — 20+ pages of atoms is noise at this scale)

Foundations sheet: color swatch grid (both modes), type specimen, spacing/radius bars, effect demo. **Screenshot → milestone M1.**

## 3. M2 — Core components (mirror `frontend/components/ui/*`)

All fills/strokes/radii/gaps bound to variables; text via styles. Variant naming `Prop=Value`.

| Component | Variants/props | Key geometry (from code) |
|---|---|---|
| Badge | Tone= Neutral/Success/Warning/Danger/Accent/Live | pill (radius/full), px 10 / py 4, label/badge; tinted: border tone@25%, bg tone@12%, text tone; neutral: border `color/border`, bg `color/surface-2`, text muted |
| Button | Variant= Primary/Secondary/Ghost/Danger/Live × Size= SM/Default (+ Disabled bool, 50% opacity) | radius/xl; Default h40 px12, SM h36 px10; body/md-bold (SM: 12); Primary: bg accent, border border-strong, white text; Secondary: bg surface-2, border; Ghost: transparent, muted; Danger: tinted (25/12); Live: bg live, white |
| PillTab | State= Active/Inactive × Size= SM/Default | radius/md; Default px12 py4 label/tab, SM px8 py2; active: bg accent@18%, text accent; inactive: text-faint |
| StatusDot | Tone= Running/Warning/Danger/Stopped | 8px ellipse, fill status/* or danger; glow note for Running |
| Input | State= Default/Focus/Disabled | h36, radius/xl, bg surface-2, border (focus: accent ring 2), body/md |
| StatTile | Tone= Neutral/Success/Danger/Accent + showSublabel bool | radius/2xl, border, bg surface@70%, px16 py12; label/tile + value/lg + label/sub |
| PanelHeader | right-slot bool | border-bottom, px16 py12, label/section + optional label/sub |
| Panel | — (base card) | bg color/panel, border, radius/2xl, effect/panel-glass |
| KeyValue | Tone= Default/Success/Danger | inline label/sub muted + value/sm; footer/context strips |

**Screenshot of Components/Core grid → milestone M2.**

## 4. M3 — Terminal modules (new design, the redesign's substance)

| Component | Variants | Notes |
|---|---|---|
| TickerStat | — | header stat: label/sub + value/md |
| SystemRibbon | Severity= Warning/Danger/Info | full-width bar: tinted bg 12%, border 25%, icon + body/sm + right action (Reset). Kill-switch/CB/stale/session-paused content via text |
| LadderRung | Kind= Target/Mark/Entry/Stop/Liq | row: left tick on a vertical rail, price value/md, right distance chip (label/sub). Mark = emphasized (text color, ▸ marker); Stop = danger + ⚡ glyph when trailing; Target = success; Entry = muted; Liq = faint "—" |
| PriceLadder | — | vertical rail (2px, border-strong) + 5 LadderRung instances, proportional spacing |
| EngineStateChip | Kind= Protected/Trailing/BELocked/Halted | Badge-derived w/ icon: Trailing=accent-2 ⚡, Protected=success shield, BELocked=accent lock, Halted=danger |
| ClosePctSelector | — | chips 25/50/75 (PillTab style) + free-% input + [All] danger button + size/$ preview line |
| ActionRow | State= Enabled/Halted | [Stop→BE] [Adjust stop] [Adjust target] secondary buttons; Halted = risk-increasing disabled |
| PositionPill | State= LongProfit/LongLoss/ShortProfit/ShortLoss/Flat | footer pill: side dot + sym + R value/xs; profit=success text, loss=danger, flat=faint "—" |
| DockTab | State= Active/Inactive + count bool | PillTab + count badge |
| PositionsRow | — | table row: SYM SIDE SIZE ENTRY MARK uPnL(R) STOP→ TP→ STATE AGE ⋯ (value/sm; uPnL toned) |
| EventRow | Kind= Entry/Exit/Protect/Reject/System | ts value/xs faint + kind chip + body/sm; per IA §6 decision vocabulary |
| DecisionRow | Verdict= Taken/Rejected/Suppressed | reason-code chip + body/sm (the "why no trade" surface) |
| ToastAck | Kind= Applied/Rejected | overlay-float card: EngineState-style icon + body/sm + reason |
| Candle | Dir= Up/Down | 6px body + 1px wick, success/danger; for chart assembly |

**Screenshot of Components/Terminal grid → milestone M3.**

## 5. M4 — Screens (1440×900, dark mode), then COMPS GATE

Layout constants: header 56 · ribbon 36 (when present) · footer 36 · dock 240 ·
right rail 420 · gutters 16 · chart fills remainder (~948×~460).

**S1 In-Position** (hero comp). Header: `BTC ▾ · mark 104,231 · oracle 104,228 · 24h +1.2% · vol 377M · fund 00:12:31 · ● PAPER`. Chart: ~28 candles + price-lines TP 106,400 (success, dashed) / mark 104,231 (dotted, text) / entry 103,900 (muted, solid) / stop 103,250 (danger, solid, ⚡) with right-edge price tags. Rail = Position Command Center: identity `BTC · LONG · 0.042 · 1× paper` (side accent bar success); hero `+0.45R` display/hero-r success + `(+$13.9 · +0.32%)`; PriceLadder (TP +2.4%·+2.0R / ▸mark / entry / stop −0.9%·−1R ⚡ / liq —); context `1R $31 · MAE −0.2R · MFE +0.6R`; chips `TRAILING · BE locked · Healthy`; `in trade 4m12s · time-stop in 55m`; `setup hl_mean_reversion · conf 0.65 (stub)`; ClosePctSelector + ActionRow. Dock: Positions tab active w/ 1 row (BTC … TRAILING 4m). Footer: `● online · equity $10,212 · day +$87 / cap −$300 · heat 1.0R/4R · 0.4bp · ● BTC +0.45R · ETH —`.

**S2 Flat.** Rail = Entry Readiness: `regime RANGE · ADX 18 · ATR 0.21%`; `last signal: hl_mean_reversion SHORT · conf 0.65 · 38s ago`; `risk: ready · last reject: "daily_loss" 2m ago`; Manual Ticket (paper) with Input/side toggle/Submit. Chart plain. Dock: Decisions tab active (3 DecisionRows: rejected `daily_loss`, suppressed `churn`, taken). Footer pills `BTC — · ETH —`, heat 0R/4R.

**S3 Halted overlay** (S1 variant). SystemRibbon Danger: `KILL SWITCH ACTIVE — daily loss cap · [Reset halt]`; entry/widen actions disabled (50%), close/tighten enabled; rail badge `HALTED`; footer dot danger.

**S4 States sheet** (annotated fragments, ~1440×600): Command Center loading skeleton (placeholder shimmer blocks); ToastAck Applied (`Stop → BE applied @ 103,931`) + Rejected (`partial_close rejected: kill_switch`); SystemRibbon Warning variant (`DATA STALE 34s — entries paused`); empty dock state (`No decisions yet this session`).

**Per-screen screenshot → comps gate. STOP for Dave's approval. No Phase-3 work.**

## 6. Design intents beyond the wireframe (Fable quality bar)

- The R number is the room's loudest object — display/hero-r, side-tinted, subtle glow; equity stays in the footer (Kraken "one hero number" pattern, IA §5b).
- Ladder rungs space proportionally to price distance (clamped 24–88px) so risk geometry is *seen*; ladder and chart price-lines are the same model, two renderings.
- Side encoding is structural: 3px side accent bar on the rail (success LONG / danger SHORT), echoed by the footer pill dot — never color-only on text.
- Density: mono numerals everywhere data lives; sans only for labels/actions; 4/8/12/16 rhythm; hairline borders (`color/border`), never heavy dividers on dark glass.
- Honesty markers from IA: `1× paper`, liq `—`, `conf 0.65 (stub)` dotted-underline.
- Motion notes (annotation layer only): rail flip on fill, stop-line slide on trail advance, ribbon slide-in, pulse on live dot/⚡.

## 7. Open items for the comps gate conversation

- Light-mode comps: tokens carry both modes; comps render Dark only (terminal is dark-first). Flag at gate.
- Mobile (PanelNav → Chart/Position/Activity): out of Phase-2 comp scope per gate-cleared instruction; flag at gate.
- Funding countdown + oracle price in header: shown in comps; backend source TBD in Phase 3 (not in IA's HAVE list — display-only slot).
