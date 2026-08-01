# Brief: Frontend primitives migration — extract PanelHeader, SectionLabel, StatTile, pnlColor()
**Spec:** GitHub Issue #7 (Audit 2026-05-19, severity major, sprint 3)  **Date:** 2026-05-25

## Acceptance criteria
_From GitHub Issue #7 — verbatim_

- [ ] No duplicated style blocks — repeated visual patterns are extracted and shared
- [ ] PnL colouring comes from a single source used everywhere
- [ ] Time formatting uses the existing utility in all call sites
- [ ] The two near-identical performance tabs share a common component
- [ ] All affected views use the existing component library for interactive elements and layout cards
- [ ] One layout shell replaces the two that differ only by a height value
- [ ] `npm run test:ui` passes; visual check on all affected views before marking done

## Pre-conditions / notes

- `components/ui/` already exports `Card`, `CardHeader`, `CardTitle`, `CardContent`, `Button`, `Badge`, `Input` (Tailwind + CSS variables, no inline styles). HL terminal uses these; the views in scope do not.
- `components/hyperliquid/StatTile.tsx` already exists with tones `'neutral' | 'success' | 'danger' | 'accent'`. It's used by `PositionCard`. The CommandCenter / PolymarketView / LatencyView "Quick Stats" grids are hand-rolled duplicates.
- `components/hyperliquid/PositionCard.tsx` defines two private helpers `formatSignedUsd(value)` and `formatSignedPct(value)` (file-local). These are exactly the formatter the affected views are inlining for P&L. Extract them to a shared module.
- `lib/displayTimezone.ts` already exposes `formatDisplayTimeFromMs(ms)`. **All affected sites have timestamps in seconds**, so they all multiply by 1000 inline. Add a sibling `formatDisplayTimeFromSec(s)` to avoid the multiplication footgun.
- `components/hyperliquid/formatters.ts` re-exports `formatTime = formatDisplayTimeFromMs`. Add a `formatTimeFromSec` shortcut there too for view-level imports.
- The "two layout shells" are `HyperliquidLayout` (line 170) and `DashboardShell` (line 194) in `frontend/App.tsx`. Identical structure; the only diff is `main` style: `Hyperliquid` uses `{ minHeight: 'calc(100vh - 62px)' }`, `Dashboard` adds `height: 'calc(100vh - 62px)'`. Merge into one `<AppShell fixedHeight?: boolean>`.
- The "two near-identical performance tabs" are `components/PerformanceByMarketTab.tsx` and `components/SetupPerformanceTab.tsx`. ~95% identical; differ only by (a) data fetcher (`API.tradeLogMarkets` vs `API.tradeLogSetups`), (b) row key column (`market_slug` vs `setup_id`), (c) loading copy. Both have the same SortKey-driven table.
- CSS variables (`--color-success`, `--color-danger`, `--color-text-muted`, etc.) already exist in `frontend/index.css` for both dark + light themes. New primitives must use them, not hex literals — hex literals were the reason the affected views look out of place in light mode.
- No existing test targets the affected views directly (`grep -l 'CommandCenter\|PolymarketView\|LatencyView\|ChartsView' tests` / co-located: none). Existing tests in `components/hyperliquid/*.test.tsx` and `components/ui/card.test.tsx` cover only the primitives. Migration won't break tests; it should add new ones for the new primitives + helpers.

## Files to create

### Helpers (in `frontend/lib/`)
- `pnlTone.ts` — `pnlTone(value: number | null | undefined): 'success' | 'danger' | 'neutral'` (StatTile tone literal). Returns `'neutral'` for nullish/NaN, `'success'` for ≥0, `'danger'` for <0. Co-locate `pnlTone.test.ts`.
- `signedFormatters.ts` — `formatSignedUsd(value: number): string` and `formatSignedPct(value: number, digits=2): string`. Behaviour identical to the file-local helpers in PositionCard.tsx (move them here, re-import from PositionCard). Co-locate `signedFormatters.test.ts`.

### Primitives (in `frontend/components/ui/`)
- `panel-header.tsx` — `<PanelHeader title="..." right={<...>} subtitle?="..." />` renders the `flex items-center justify-between border-b px-4 py-3` bar with a `<SectionLabel>` on the left and optional right slot. Wraps `CardHeader` semantics for views that don't (yet) use `<Card>` as the outer container. Co-locate `panel-header.test.tsx`.
- `section-label.tsx` — `<SectionLabel>Master Control</SectionLabel>` renders the `text-[11px] font-semibold uppercase tracking-[0.22em] text-[var(--color-text-faint)]` span. Mirrors `CardTitle` so the two can be used interchangeably. Co-locate `section-label.test.tsx`.
- `pill-tabs.tsx` — `<PillTabs<T> value={current} onChange={set} options={[{value:'1m',label:'1m'},...]} />` renders the small uppercase pill-style toggle group used in CommandCenter (timeframe + trade-tab), ChartsView (asset + timeframe), PolymarketView (BTC/ETH/SOL filter), LatencyView (poly/hl tabs). Generic over `T extends string`. Co-locate `pill-tabs.test.tsx`.

### Generic performance tab (in `frontend/components/`)
- `PerformanceTab.tsx` — `<PerformanceTab<Row> columns={...} fetcher={...} rowKey={(r)=>r.id} loadingLabel="..." />` renders the sortable table currently duplicated in `PerformanceByMarketTab` and `SetupPerformanceTab`. `Row` constrained to objects with numeric fields `trade_count`, `win_rate`, `total_pnl_usdc`, `avg_pnl_usdc`. Columns are `{ key: keyof Row; label: string; align: 'left'|'right'; format?: (v) => ReactNode; tone?: (row) => Tone }`. Co-locate `PerformanceTab.test.tsx`.

### App shell (in `frontend/components/`)
- `AppShell.tsx` — `<AppShell fixedHeight?: boolean>...</AppShell>` replaces `HyperliquidLayout` + `DashboardShell` in App.tsx. Renders `<AppHeader>` + `<main>` + `<GlobalOverlays>` (move `AppHeader` and `GlobalOverlays` into this file). `fixedHeight=true` adds the dashboard's `height: 'calc(100vh - 62px)'`. Co-locate `AppShell.test.tsx`.

## Files to modify

### Helpers
- `frontend/lib/displayTimezone.ts` — add `formatDisplayTimeFromSec(timestampSec: number | null | undefined): string` (multiplies by 1000, delegates). Extend existing test file accordingly.
- `frontend/components/hyperliquid/formatters.ts` — add `formatTimeFromSec` re-export.
- `frontend/components/hyperliquid/PositionCard.tsx` — remove the file-local `formatSignedUsd` / `formatSignedPct`; import from `lib/signedFormatters`. No behaviour change. Existing `PositionCard.test.tsx` must still pass.

### Views (migrate inline styles → primitives)
- `frontend/App.tsx` — replace `HyperliquidLayout` + `DashboardShell` (lines 170–216) with `<AppShell fixedHeight>...</AppShell>`. Move `AppHeader`, `GlobalOverlays` into `components/AppShell.tsx`. Migrate the `currentTime` derivation to `formatDisplayTimeFromMs(Date.now())`.
- `frontend/views/CommandCenter.tsx` — each section currently uses `<div style={{background:'#0d1117'...}}>` + handwritten header + inline content. Replace with `<Card>` + `<PanelHeader title="..." right={...}/>` (or `<CardHeader><CardTitle>...</CardTitle>...</CardHeader>`) + content. Replace Quick Stats grid (lines 157–169) with a `grid-cols-2` of `<StatTile>`. Replace trade-tab buttons (lines 295–319) with `<PillTabs>`. Replace timeframe buttons (lines 250–266) with `<PillTabs>`. Replace inline P&L colouring (lines 159, 160, 363, 373, 432, 446) with `pnlTone(value)` + `<StatTile tone>` or appropriate CSS-variable className. Replace ad-hoc timestamps (line 343, line 99) with `formatDisplayTimeFromSec` / `formatDisplayTimeFromMs(Date.now())`.
- `frontend/views/PolymarketView.tsx` — wrap markets table and signal panel in `<Card>` + `<PanelHeader>`. Replace filter buttons (lines 90–107) with `<PillTabs>`. Replace stat boxes (lines 209–221) with `<StatTile>` grid. Replace inline P&L colouring (lines 164, 279) with `pnlTone()`. Replace the inline `toLocaleTimeString` on line 252 with `formatDisplayTimeFromSec`. Replace the paper-mode pill (line 67) with `<Badge variant="warning">PAPER</Badge>`.
- `frontend/views/LatencyView.tsx` — wrap "Critical Path Summary Card" grid (lines 153–166) and "Stage Breakdown" / "Recent Events" panels in `<Card>` + `<PanelHeader>`. Replace summary tiles with `<StatTile>`. Replace tab buttons (lines 132–135) with `<PillTabs>` (tabStyle helper deleted). Keep `slaColor` / `hlBudgetColor` as-is (they're domain-specific SLA logic, not generic pnl colouring).
- `frontend/views/ChartsView.tsx` — wrap chart panel in `<Card>` + `<PanelHeader>` with `right={<PillTabs/>}`. Replace asset (lines 27–43) and timeframe (lines 45–61) buttons with `<PillTabs>`.
- `frontend/components/TradeDetailModal.tsx` — replace outer modal container with `<Card>`-styled element. Replace `<Section>` private component with `<SectionLabel>` + a content div. Replace inline P&L colouring (lines 33, 112) with `pnlTone()` + `<Badge variant>`. Replace `direction.includes('YES')` colour ternaries (lines 100–102) with `<Badge variant={direction.includes('YES') ? 'success' : 'danger'}>`. Replace inline timestamps (lines 28–29) with `formatDisplayTimeFromSec`.

### Tabs (consolidate)
- `frontend/components/PerformanceByMarketTab.tsx` — rewrite as thin wrapper: `<PerformanceTab columns={MARKET_COLUMNS} fetcher={API.tradeLogMarkets} rowKey={(r)=>r.market_slug} loadingLabel="Loading market data..." />`. ~15 lines.
- `frontend/components/SetupPerformanceTab.tsx` — rewrite as thin wrapper: `<PerformanceTab columns={SETUP_COLUMNS} fetcher={API.tradeLogSetups} rowKey={(r)=>r.setup_id} loadingLabel="Loading setup data..." />`. ~15 lines.

## New interfaces

```ts
// frontend/lib/pnlTone.ts
pnlTone(value: number | null | undefined): 'neutral' | 'success' | 'danger'

// frontend/lib/signedFormatters.ts
formatSignedUsd(value: number): string                          // "+$108.03" | "-$12.00"
formatSignedPct(value: number, digits?: number): string         // "+0.38%"   | "-1.20%"

// frontend/lib/displayTimezone.ts (addition)
formatDisplayTimeFromSec(timestampSec: number | null | undefined): string

// frontend/components/hyperliquid/formatters.ts (addition)
formatTimeFromSec(timestampSec: number | null | undefined): string

// frontend/components/ui/panel-header.tsx
<PanelHeader title={string} right?={ReactNode} subtitle?={string} className?={string} />

// frontend/components/ui/section-label.tsx
<SectionLabel as?={'span'|'div'|'h2'|'h3'} className?={string}>{children}</SectionLabel>

// frontend/components/ui/pill-tabs.tsx
<PillTabs<T extends string>
  value: T
  onChange: (next: T) => void
  options: ReadonlyArray<{ value: T; label: string }>
  size?: 'sm' | 'default'
  className?: string
/>

// frontend/components/PerformanceTab.tsx
type PerformanceColumn<Row> = {
  key: keyof Row
  label: string
  align: 'left' | 'right'
  format?: (row: Row) => ReactNode
  tone?: (row: Row) => 'neutral' | 'success' | 'danger'
}
<PerformanceTab<Row extends Record<string, unknown>>
  columns: ReadonlyArray<PerformanceColumn<Row>>
  fetcher: () => Promise<Row[]>
  rowKey: (row: Row) => string
  loadingLabel: string
  refreshIntervalMs?: number   // default 30000
/>

// frontend/components/AppShell.tsx
<AppShell
  botState: BotState
  currentTime: string
  dockerStatus: string
  paperMode: boolean
  theme: Theme
  showConfirm: boolean
  error: string | null
  onThemeToggle: () => void
  onBotToggle: () => void
  onConfirmStart: () => Promise<void>
  onDismissConfirm: () => void
  onDismissError: () => void
  fixedHeight?: boolean        // default false; true for dashboard routes
>{children}</AppShell>
```

## Test plan

### Unit tests (new files, co-located)
- `frontend/lib/pnlTone.test.ts` — `it.each([[1.5, 'success'], [-0.2, 'danger'], [0, 'success'], [null, 'neutral'], [NaN, 'neutral']])` verifies tone mapping.
- `frontend/lib/signedFormatters.test.ts` — `it.each` covers `formatSignedUsd`: positive shows `+$`, negative shows `-$`, zero shows `+$0.00`; `formatSignedPct`: positive shows `+`, default 2 decimals, custom digits param respected.
- `frontend/lib/displayTimezone.test.ts` (extend if exists, else create) — `formatDisplayTimeFromSec(0)` returns the same as `formatDisplayTimeFromMs(0)`; nullish input returns `—`.
- `frontend/components/ui/panel-header.test.tsx` — renders `title`, renders `right` slot when provided, renders without `right` slot when omitted, applies passed `className`.
- `frontend/components/ui/section-label.test.tsx` — renders as `span` by default; honors `as="h3"`; applies tracking + uppercase classes.
- `frontend/components/ui/pill-tabs.test.tsx` — renders all options; clicking an inactive option calls `onChange` with its `value`; the active option has visible-active styling (verify via `aria-pressed` or a `data-active` attribute); keyboard navigation between options works.
- `frontend/components/PerformanceTab.test.tsx` — given a mock fetcher returning 3 rows, table renders 3 body rows; clicking a column header sorts ascending then descending; loading state shows `loadingLabel`; error state shows error; empty state shows "No trades recorded yet." Use `await waitFor` for the async fetcher.
- `frontend/components/AppShell.test.tsx` — renders `AppHeader` once; renders children inside `<main>`; `fixedHeight=true` applies the height style on `<main>`; renders `error` toast when `error` is set; opens confirm overlay when `showConfirm` is true.

### Existing tests (must still pass without modification)
- `frontend/components/ui/card.test.tsx`
- `frontend/components/hyperliquid/PositionCard.test.tsx` (relies on `formatSignedUsd`/`formatSignedPct` — after the move, behaviour is identical)
- `frontend/components/hyperliquid/StatTile.tsx` consumers
- `frontend/lib/humanizeEnum.test.ts`

### Verification
- `npm run test:ui` passes.
- `npm run lint` (frontend) passes — zero new warnings.
- Manual visual check (`npm run dev` then open `/command`, `/polymarket`, `/charts`, `/latency`, click a trade row → modal): each view renders without console errors; theme toggle still flips dark↔light cleanly on each view (the migration to CSS variables means light mode should now look correct on these pages, which was the symptom of "two visual languages").

## Do not touch

- `frontend/views/HyperliquidTerminalView.tsx` — already uses the right primitives; out of scope.
- `frontend/views/AgentObservabilityView.tsx` — not listed in the audit; out of scope.
- `frontend/components/hyperliquid/*` (other than the formatter extraction in `PositionCard.tsx`) — already migrated; out of scope.
- All Python / backend code — pure frontend refactor.
- The `Sparkline`, `EquityCurve`, `TradingViewChart`, `ExitReasonPieChart`, `WeightHistoryChart`, `CandlestickChart` components — they're consumed by the affected views but their internals are out of scope.
- `slaColor` and `hlBudgetColor` in `LatencyView.tsx` — these are domain-specific SLA traffic-light helpers, not generic pnl colouring. Leave them in place (or extract later, separately).
- The bot-toggle big power button in `CommandCenter.tsx` (lines 125–154) — it's a unique visual element, not a duplicated pattern. Migrate inline hex to CSS variables but don't try to force it into the Button primitive.
- Adding new tests for views that didn't have tests before. Coverage is a guide, not a goal — only test the new primitives and helpers.
