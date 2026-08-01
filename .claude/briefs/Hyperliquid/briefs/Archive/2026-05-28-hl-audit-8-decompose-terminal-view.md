# Brief: Decompose HyperliquidTerminalView (Audit #8)
**Spec:** Audit-2026-05-19 §5 (frontend architecture — smart-vs-dumb), §6 (frontend coverage gaps) — [issue #8](https://github.com/Dave1524/AI_Trading_Bot/issues/8) **Date:** 2026-05-28

## Acceptance criteria
Copied verbatim from [issue #8](https://github.com/Dave1524/AI_Trading_Bot/issues/8):

- [ ] The view file is ≤ 150 LOC — layout and wiring only, no data fetching or business logic
- [ ] Data fetching and streaming state live in dedicated hooks with their own unit tests
- [ ] Panel components are pure functions of props with no data-fetching side effects
- [ ] `npm run test:ui` passes with tests covering at least the data hooks
- [ ] Visual check on the terminal view before marking done

## Files to modify
- [frontend/views/HyperliquidTerminalView.tsx](frontend/views/HyperliquidTerminalView.tsx) — shrink from 652 → ≤150 LOC. Remove all `useState`, `useEffect`, inline functions (`OrderBookRows`, `useFundingCountdown`, `MetricRow`), handler functions (`handleOrderSubmit`, `handleResetHalt`, `handleCancelOrder`, `handleFlatten`, `refreshSnapshot`, `hydrateSnapshot`), and inline JSX cards. Keep: store subscriptions for view-level wiring (`selectedSymbol`, `selectedTimeframe`, `mobilePanel`, `connection`, `topBar`, `market`, `chartMarkers`, `orderBook`, `recentTrades`, `openOrders`, `eventLog`, `account`, `position`, `signals`, `systemStatus`, `terminalHints`), derived flags (`liveMode`, `halted`, `disableOrders`), hook calls, and JSX layout (top-level `<div>` + grid + mobile visibility helper + panel composition).
- [frontend/stores/hyperliquid.ts](frontend/stores/hyperliquid.ts) — extend `SessionStore` with `symbols: string[]` + `setSymbols(symbols: string[])`. Update `applyHyperliquidSnapshot` to write `snapshot.symbols` into the session store so both bootstrap and stream feed the symbol list through the existing single entry point. Update `resetHyperliquidStores` to reset `symbols: []`.

## Files to create

### Hooks (`frontend/hooks/`)
- `useHLBootstrap.ts` — on mount and on `selectedSymbol` change, call `getHLBootstrap`, `applyHyperliquidSnapshot`, and `useSessionStore.setConnection('connecting' → 'live' | 'error')`. Returns `{ bootstrapping: boolean, refreshSnapshot: () => Promise<void> }`. `refreshSnapshot` re-fetches the bootstrap for the currently selected symbol and re-applies the snapshot — passed down to action hooks so they can invalidate after writes.
- `useHLBootstrap.test.ts` — mock `api/hyperliquid`. Assert: (a) connects → live on success, (b) sets connection='error' on rejection, (c) `bootstrapping` flips false in `finally`, (d) `applyHyperliquidSnapshot` called with the response, (e) `refreshSnapshot()` re-invokes the API.
- `useHLCandles.ts` — on mount and on `selectedSymbol|selectedTimeframe` change, call `getHLCandles`. Returns `{ candles: HLCandle[], candlesLoading: boolean, candlesError: string | null }`. Resets to `[]` and sets `candlesError` on rejection; never throws.
- `useHLCandles.test.ts` — mock `getHLCandles`. Assert: loading transitions, candles populated, error captured on failure, re-fetches on key change.
- `useHLStream.ts` — on mount and on `selectedSymbol` change, call `createHLStream`, register a snapshot handler that calls `applyHyperliquidSnapshot` + `setConnection('live')`, register `onopen`/`onerror` (error → `setConnection('reconnecting')` when previously live, else `'error'`). Cleanup closes the EventSource.
- `useHLStream.test.ts` — mock `createHLStream` with a fake EventSource. Assert: subscription created with the right symbol, snapshot handler applies the snapshot and sets `connection='live'`, error handler escalates `reconnecting`/`error` based on prior state, cleanup closes the source.
- `useFundingCountdown.ts` — pure-extract of the existing inline hook (top-of-hour countdown string `MM:SS`). 1 s interval, no deps.
- `useFundingCountdown.test.ts` — `vi.useFakeTimers()`. Assert: returns formatted string, updates on tick, clears interval on unmount.
- `useOrderTicket.ts` — owns ticket form state and submission. Params: `{ selectedSymbol: string, liveMode: boolean, refreshSnapshot: () => Promise<void> }`. Returns `{ ticketState, setTicketState, ticketStatus, submitOrder, flatten }`. `submitOrder()` calls `createHLOrder` with current ticket fields and `mode: liveMode ? 'live' : 'paper'`, awaits `refreshSnapshot()`, sets `ticketStatus` to filled/pending or rejected. `flatten(side, size)` calls `createHLOrder` (orderType='market', leverage from caller), refreshes, sets status.
- `useOrderTicket.test.ts` — mock `createHLOrder`. Assert: status transitions (idle → pending → filled/rejected), `refreshSnapshot` awaited before final status set, error path captures message, `flatten` issues market order with given side+size.
- `useHaltReset.ts` — owns reset-halt state. Param: `refreshSnapshot`. Returns `{ resetState, resetHalt }`. On `resetHalt()`: idle → pending → ok | error; awaits `refreshSnapshot` on ok.
- `useHaltReset.test.ts` — mock `resetHLHalt`. Assert: state machine, refresh called on ok, error path when `result.ok=false`.
- `useOrderCancel.ts` — owns cancel state. Param: `refreshSnapshot`. Returns `{ cancellingOrderId, cancelOrder }`. Single-flight: if `cancellingOrderId` set, ignore; on `cancelOrder(id)`: set id → call `cancelHLOrder` → refresh → clear id in `finally`.
- `useOrderCancel.test.ts` — mock `cancelHLOrder`. Assert: single-flight guard, id set during call, refreshed after, cleared on error.

### Panel components (`frontend/components/hyperliquid/`)
All props-only; no `useEffect`, no API imports, no store subscriptions. Each accepts `className?: string` where the view applies mobile-visibility classes.

- `TerminalHeader.tsx` — top card (logo, mode/automation/connection badges, symbol `<select>`, 6 `<StatTile>`s for mark/oracle/24h change/volume/OI/funding). Props: `{ topBar, selectedSymbol, symbols, onSymbolChange, liveMode, automationStatus, connection, fundingCountdown }`.
- `TerminalHeader.test.tsx` — assert: renders selected symbol value, fires `onSymbolChange` with chosen value, mode badge label tracks `liveMode`, connection badge variant tracks `connection`.
- `TerminalHints.tsx` — maps `terminalHints` to banner divs with icon + title + message. Replaces inline JSX block at lines 363–387.
- `TerminalHints.test.tsx` — assert: `stale_signal`/`stale_features` render warning tone with `AlertTriangle`; other kinds render info tone with `Info`; empty array renders nothing.
- `MobilePanelNav.tsx` — horizontal scrollable button group. Props: `{ panels: readonly { id, label }[], current, onChange, className }`. Hidden at `lg` breakpoint via `className`.
- `MobilePanelNav.test.tsx` — assert: active button uses `variant="default"`, others `variant="secondary"`, click fires `onChange(id)`.
- `ChartPanel.tsx` — chart card with timeframe pill row, `<TradingViewTerminalChart>`, and 4-tile micro grid. Props: `{ selectedSymbol, selectedTimeframe, onSelectTimeframe, candles, candlesLoading, candlesError, market, chartMarkers, className }`. Contains `timeframeOptions: HLTimeframe[]` constant.
- `ChartPanel.test.tsx` — assert: timeframe button toggles fire `onSelectTimeframe`, active timeframe has `variant="default"`, stat tile values reflect `market` props.
- `OrderTicketPanel.tsx` — order ticket card (buy/sell, market/limit, size/leverage/limit inputs, submit button, status line). Props: `{ ticketState, onTicketChange: (next: TicketState) => void, ticketStatus, liveMode, disabled, onSubmit, className }`. Reads no stores; submit button copy is derived from `ticketStatus.kind`/`liveMode`.
- `OrderTicketPanel.test.tsx` — assert: side/orderType toggles call `onTicketChange` with updated state, limit-price field appears only when `orderType='limit'`, submit calls `onSubmit`, disabled flag disables the submit, status copy reflects `ticketStatus.kind`.
- `EventLogPanel.tsx` — event log card with rows (timestamp, title, status badge variant logic). Props: `{ events: HLEventLogEntry[], className }`.
- `EventLogPanel.test.tsx` — assert: empty list renders no rows, `error` level → danger badge, `success` → success badge, `halted` status overrides level to danger, count badge matches array length.
- `OrderBookPanel.tsx` — order book card containing private `OrderBookRows` helper for bids/asks. Props: `{ orderBook: HLOrderBook | null, className }`. Shows spread tile in the middle; renders empty book copy when `orderBook` is null.
- `OrderBookPanel.test.tsx` — assert: renders bid/ask prices with success/danger color, spread tile shows formatted spread, "No book" badge when `orderBook` is null.
- `SignalsMetricsPanel.tsx` — signals & metrics card with private `MetricRow` helper (icon + label + value). Props: `{ signals: HLSignalSummary | null, systemStatus: HLSystemStatus | null, className }`.
- `SignalsMetricsPanel.test.tsx` — assert: side badge variant matches `signals.side` (`buy`→success, `sell`→danger, else neutral), confidence formatted as percentage, circuit-breaker tile reflects `systemStatus.circuitBreaker.active`.
- `OpenOrdersPanel.tsx` — open orders card. Props: `{ openOrders, cancellingOrderId, onCancel, symbol, className }`. Empty-state copy with `symbol`.
- `OpenOrdersPanel.test.tsx` — assert: empty state when no orders, renders one `<OrderRow>` per order, propagates `cancellingOrderId` to the matching row.
- `AccountStatePanel.tsx` — account state card. Props: `{ account: HLAccountState | null, className }`.
- `AccountStatePanel.test.tsx` — assert: shows `—` placeholders when `account=null`, paper/live capital badge variant flips with `account.paperMode`.

## New interfaces

Hooks:
```
useHLBootstrap(selectedSymbol: string) → { bootstrapping: boolean, refreshSnapshot: () => Promise<void> }
useHLCandles(selectedSymbol: string, selectedTimeframe: HLTimeframe) → { candles: HLCandle[], candlesLoading: boolean, candlesError: string | null }
useHLStream(selectedSymbol: string) → void
useFundingCountdown() → string
useOrderTicket({ selectedSymbol, liveMode, refreshSnapshot }) → { ticketState, setTicketState, ticketStatus, submitOrder, flatten }
useHaltReset(refreshSnapshot: () => Promise<void>) → { resetState: 'idle'|'pending'|'ok'|'error', resetHalt: () => Promise<void> }
useOrderCancel(refreshSnapshot: () => Promise<void>) → { cancellingOrderId: string | null, cancelOrder: (orderId: string) => Promise<void> }
```

Store extension:
```
SessionStore.symbols: string[]
SessionStore.setSymbols(symbols: string[]): void
applyHyperliquidSnapshot(snapshot) → also writes symbols (when present) into useSessionStore
```

Panel signatures: see "Files to create" above — all pure props, no side effects.

Local types (co-located with the hook/panel that owns them):
```
TicketState = { side: 'buy'|'sell', orderType: 'market'|'limit', size: string, leverage: string, limitPrice: string }
TicketStatus = { kind: 'idle'|'pending'|'filled'|'rejected', message: string }
ResetState = 'idle'|'pending'|'ok'|'error'
ConnectionState = 'idle'|'connecting'|'live'|'reconnecting'|'error'  // already declared in stores/hyperliquid.ts — re-export, don't duplicate
```

## Test plan

Drive everything through `npm run test:ui` (vitest, jsdom).

**Hook tests** (mandatory per AC):
- `frontend/hooks/useHLBootstrap.test.ts` — mock `api/hyperliquid`, render with `@testing-library/react` `renderHook`, assert lifecycle and `refreshSnapshot()` behavior.
- `frontend/hooks/useHLCandles.test.ts` — mock `getHLCandles`, assert state transitions on success/failure, refetch on key change.
- `frontend/hooks/useHLStream.test.ts` — mock `createHLStream` returning a fake `EventSource` (`addEventListener`, `onopen`, `onerror`, `close`); assert subscription wiring, snapshot dispatch, error escalation, cleanup.
- `frontend/hooks/useFundingCountdown.test.ts` — fake timers; assert format `MM:SS`, decrements on tick.
- `frontend/hooks/useOrderTicket.test.ts` — mock `createHLOrder`; assert ticketStatus state machine for `submitOrder` and `flatten`; assert refreshSnapshot awaited.
- `frontend/hooks/useHaltReset.test.ts` — mock `resetHLHalt`; assert state machine and refresh on ok.
- `frontend/hooks/useOrderCancel.test.ts` — mock `cancelHLOrder`; assert single-flight guard, refresh on success, id cleared in `finally`.

**Panel tests** (per coding-standards Testing rules — co-located, behavior not styling):
- Each panel listed above gets a co-located `*.test.tsx` exercising the behavior in its description (toggle callbacks, conditional copy, badge variants, empty states). Static styling is not asserted.

**View test** (smoke):
- `frontend/views/HyperliquidTerminalView.test.tsx` — render the view with `vi.mock` stubs for the 7 new hooks; assert that each panel component receives the expected wiring (smoke render, no API calls). This guards against regressions when slimming the view.

**Module mocking pattern** (apply consistently): use `vi.mock('../api/hyperliquid', () => ({ getHLBootstrap: vi.fn(), … }))` at the top of each hook test file; reset between tests in `beforeEach`. Follow the existing `SafetyBanner.test.tsx` style for component tests.

## Do not touch
- `src/` (Python backend) — this is frontend-only.
- Existing already-extracted HL components: `OrderRow`, `PositionCard`, `RecentTradesPane`, `SafetyBanner`, `StatTile`, `TradingViewTerminalChart`, `PrimaryNav`, `formatters` — re-use as-is.
- `frontend/api/hyperliquid.ts` — hooks consume it; do not modify endpoints, request shapes, or `createHLStream` semantics.
- `frontend/schemas/hyperliquid.ts` — Zod schemas are the source of truth; do not edit.
- Other views (`CommandCenter.tsx`, `PolymarketView.tsx`, `App.tsx`) — out of scope; tracked separately by audit items #7 and similar.
- `frontend/stores/hyperliquid.ts` — only the `symbols` extension described above; do not touch other store shapes.
- `frontend/hooks/useFetch.ts` — not the right abstraction here (no polling); do not retrofit the new hooks to use it.

## Pre-conditions / notes
- Current view: `frontend/views/HyperliquidTerminalView.tsx` is **652 LOC** (audit reported 674; difference is from prior small edits). Inline subcomponents: `OrderBookRows` (lines 51–67), `useFundingCountdown` (69–84), `MetricRow` (634–652), plus 6 inline JSX `<Card>` blocks for chart/order-ticket/event-log/order-book/signals/open-orders/account.
- Three `useEffect`s currently: bootstrap (lines 138–164), candles (174–192), SSE stream (194–205). Each maps cleanly to one hook (`useHLBootstrap`, `useHLCandles`, `useHLStream`).
- Four handler functions: `handleOrderSubmit`, `handleResetHalt`, `handleCancelOrder`, `handleFlatten` (lines 211–284). Each maps into `useOrderTicket` (submit + flatten), `useHaltReset` (reset), `useOrderCancel` (cancel).
- `refreshSnapshot` is currently a closure inside the view that re-runs `getHLBootstrap` + `applyHyperliquidSnapshot` + local `setSymbols`. After this PR, `refreshSnapshot` is owned by `useHLBootstrap` and passed into the action hooks. The local `setSymbols` call disappears because `applyHyperliquidSnapshot` writes symbols into the session store.
- **Behavior change to land deliberately**: the current view funnels the bootstrap rejection message into `ticketStatus.message` (lines 152–156). Drop that. Bootstrap errors are surfaced via `setConnection('error')` (already set today) → the existing `<SafetyBanner>` shows a degraded-connection warning, which is the correct channel. The order ticket should not display bootstrap failures.
- Vitest config lives at `vite.config.ts` (repo root) — already wired with `jsdom` + `frontend/test/setup.ts`. Hook tests should use `import { renderHook, act } from '@testing-library/react'`.
- `applyHyperliquidSnapshot` accepts either bootstrap or stream payload (they're structurally compatible at runtime). Preserve this — just extend it to also write `snapshot.symbols` when present.
- Use the existing `useSessionStore.setConnection` everywhere — do not introduce a parallel connection state.
- The `mobileVisibility(panel) → string` helper stays in the view (it's pure layout wiring), used inline on each panel's `className` prop.
- Final view structure should be: hook wiring → derived flags → JSX layout. No `useState`, no `useEffect`, no `useMemo` (the only one — `fundingValue` — moves into `TerminalHeader`).
- Coding-standards reminders that apply here: small functions/files (~7–10 LOC, ≤200 LOC per file); guard clauses + early returns; no `as any` / raw type assertions; co-located tests; test behavior not styling; private/protected helpers prefixed `_` when applicable; commit each hook + its test together as one atomic commit, and each panel + its test as one atomic commit.
