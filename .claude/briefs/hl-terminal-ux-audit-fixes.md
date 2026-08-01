# Brief: HL Terminal UX audit fixes (2026-05-25 batch)
**Spec:** N/A (sourced from `/ui-ux-auditor` run, 2026-05-25)  **Date:** 2026-05-25

## Acceptance criteria

Nine findings from the 2026-05-25 HL terminal audit (priorities: critical / high / medium) ship in one PR. After this brief is merged:

**Critical**

1. **Position panel renders all six tiles with full value strings at 1440×900**, no clipping. (Today: card is 211 px wide and each `StatTile` is 51 px, so values like `$77,043.00` are clipped or wrap to absurd widths.) Acceptance: at every viewport ≥ 1280 px, every Position tile shows its label + value on one line.
2. **Event Log rows and the safety-banner description never overflow their container** at 1280 px and above. Acceptance: `circuit_breaker_tripped (consecutive_rejects)`, `hl_mean_reversion`, and similar snake_case codes render in a humanised form (e.g. `Mean reversion`, `Circuit breaker tripped`) with the raw code preserved in a `title` tooltip; long descriptions wrap rather than clip.
3. **All six primary nav routes (Hyperliquid, Command Center, Polymarket, Charts, Latency, Agents) are reachable on a 375 px viewport.** Today the nav collapses to 8 px wide with no hamburger and zero routes are clickable. Acceptance: a focusable disclosure button toggles the nav into a panel that lists all six routes; tapping a route navigates and closes the panel.

**High**

4. **Recent Trades pane shows a non-empty visual state.** Acceptance: when `recentTrades.length === 0`, render a dashed-border placeholder (mirroring the existing Open Orders empty-state at L613–616) with copy `No prints for {symbol}.`; during initial SSE hydration (before bootstrap resolves) render three skeleton rows so the pane is never an empty bordered box.
5. **`CardTitle` renders a semantic heading by default.** Acceptance: the HL terminal exposes ≥ 1 `<h1>` (the page title, screen-reader-only is fine) and each panel title is an `<h2>` or `<h3>` so screen-reader heading nav works. The change applies repo-wide (every view that uses `CardTitle`); appearance must not change for sighted users.
6. **Operator can recover from a halted state without leaving the terminal.** Acceptance:
   - When `systemStatus.halted === true`, the safety banner contains a `Reset circuit breaker` action that POSTs to a new backend endpoint, clears the kill switch + CB state in Redis, and refreshes the snapshot. The button shows a pending / success / error state and re-disables itself while in flight.
   - Each `OrderRow` in Open Orders exposes a `Cancel` action that calls the existing `cancelHLOrder(orderId)` client (`frontend/api/hyperliquid.ts`) and refreshes the bootstrap snapshot on success.
   - The Position card header exposes a `Flatten` action that submits a market order opposite the current `position.side` for `position.size` via `createHLOrder` and refreshes the snapshot. Action is hidden when `position == null`.
   - All three actions are disabled in any state where they would no-op (e.g. `Flatten` disabled while `systemStatus.halted`; `Cancel` disabled while another cancel is in flight).

**Medium**

7. **Top stat-tile grid (`Mark`, `Oracle`, `24h Change`, `24h Volume`, `Open Interest`, `Funding`) reflows cleanly at the `sm` and `md` breakpoints.** Acceptance: at 768 px no value wraps mid-token (`+628 / +0.82%` never breaks across two lines), and the funding countdown does not live in the tile label.
8. **`--color-text-faint` meets WCAG 2.1 AA contrast (≥ 4.5:1) against the dark surface.** Acceptance: every text node currently using `text-[var(--color-text-faint)]` (or the equivalent token) passes contrast ≥ 4.5:1 at its rendered size in dark mode. (Today: `#61728F` on `#000` = 4.31:1.) Light-mode token also re-measured; bump if it fails.
9. **The "halted" pill in the Event Log uses the same danger styling as the top-bar `automationStatus` pill.** Acceptance: when an event row's `status === 'halted'`, the Badge renders with the `danger` variant regardless of `event.level`.

**Out of scope (deferred follow-ups, do NOT add silently):** funding-tile per-second layout shift (🟡 low priority), TradingView attribution `aria-hidden`, mobile panel switcher scroll affordance, header subtitle wrap on `<sm`.

---

## Files to modify

- `frontend/views/HyperliquidTerminalView.tsx` — F1: restructure the inner row at L437 so the Position card is not in the same row as the Order Ticket + Event Log (either move it to its own sibling row above, or change the grid track template so the Position track is the wide one); F2: replace inline snake_case interpolation in event rows (L523–533) and safety banner description (L357) with a humanise helper + `title=` tooltip, allow descriptions to wrap (`break-words whitespace-normal`); F4: render skeleton when bootstrap hasn't resolved and empty-state when `recentTrades.length === 0` (mirror L613–616); F5: add `<h1 className="sr-only">Hyperliquid Terminal — {symbol}</h1>` near the top of the view; F6: wire the new `Reset circuit breaker`, `Cancel order`, `Flatten position` actions into the safety banner, OrderRow, and Position card header; F7: split or restyle the top stat-tile row so values fit at `sm`/`md`; move the funding countdown out of the StatTile label (e.g. into a second line below the value).
- `frontend/components/ui/card.tsx` — F5: extend `CardTitle` to render a heading element. Add an `as?: 'h1' | 'h2' | 'h3' | 'h4' | 'p'` prop (default `'h2'`) preserving the existing class string. Touch only this file; do not edit consumer call sites unless their semantics actually change.
- `frontend/App.tsx` — F3: replace the `AppHeader` inline `<nav>` styles with a responsive shell that includes a disclosure button (hamburger) for `< md` viewports. The disclosure must control an `id`-targeted panel via `aria-controls`/`aria-expanded`, trap focus inside while open, and close on route change. Re-use the existing `navItems` array; do not change route paths.
- `frontend/index.css` — F8: bump `--color-text-faint` (dark theme line 14, light theme line 43) to a value that passes ≥ 4.5:1 against `--color-bg` in its respective mode. Verify with the contrast helper used during the audit (`(L1+0.05)/(L2+0.05)`).
- `frontend/api/hyperliquid.ts` — F6: add `resetHLHalt()` client that POSTs `/api/hl/reset-halt` and parses an ack schema; add `flattenHLPosition(symbol, side, size)` only if a thin helper is preferable to inline `createHLOrder` calls (otherwise reuse existing client). `cancelHLOrder` already exists — wire it through.
- `frontend/schemas/hyperliquid.ts` — F6: add `hlResetHaltResponseSchema` (`{ ok: boolean; reason?: string }` or similar).
- `src/dashboard_api/routes/hyperliquid.py` — F6: register `POST /api/hl/reset-halt` that performs the same two-step reset as `scripts/reset_hl_trading_halt.py` (HLKillSwitch.deactivate + HLCircuitBreaker.reset) and returns `{ ok: true }`. Reuse the existing risk-config dict the executor uses; do not duplicate the literal from the script — share via import or a module-level constant.
- `src/dashboard_api/__init__.py` (or the routes registration module) — F6: ensure the new route is mounted under the existing `/api` prefix.

## Files to create

- `frontend/lib/humanizeEnum.ts` — F2: pure function `humanizeEnum(code: string): string` that converts `snake_case` / `SCREAMING_SNAKE` to `Sentence case` (`hl_mean_reversion` → `Mean reversion`; `circuit_breaker_tripped` → `Circuit breaker tripped`). One export per file (per coding standards).
- `frontend/lib/humanizeEnum.test.ts` — F2: parameterised `it.each` covering snake, screaming snake, mixed case, already-humanised input, empty string.
- `frontend/components/hyperliquid/RecentTradesPane.tsx` — F4: extracts the Recent Trades card (header + body + empty + skeleton states) out of the 681-line view so the new states live in a focused, testable component. Single export.
- `frontend/components/hyperliquid/RecentTradesPane.test.tsx` — F4: renders empty state when `trades=[]`, skeleton when `loading`, populated rows otherwise.
- `frontend/components/hyperliquid/SafetyBanner.tsx` — F6: extracts the `safetyBanner` block (currently inline in the view) and hosts the `Reset circuit breaker` action button. Receives `systemStatus`, `connection`, and an `onResetHalt` callback as props (dumb component).
- `frontend/components/hyperliquid/SafetyBanner.test.tsx` — F6: renders nothing when no banner state; renders danger banner + Reset button when `halted`; calls `onResetHalt` when clicked and disables itself while pending.
- `frontend/components/hyperliquid/PositionCard.tsx` — F1, F6: extracts the Position card (today inline in the view) and hosts the `Flatten` action in its header. Receives `position`, `disabled`, `onFlatten` as props.
- `frontend/components/hyperliquid/PositionCard.test.tsx` — F1, F6: empty state when `position == null` (no Flatten button), populated state with all tile values fully visible, Flatten click calls callback with side+size.
- `frontend/components/hyperliquid/OrderRow.tsx` — F6: lift the existing inline `OrderRow` (L661 of the view) into its own file and add a `Cancel` button. One export.
- `frontend/components/hyperliquid/OrderRow.test.tsx` — F6: cancel click calls callback with `order.orderId`, disabled while cancel in flight.
- `frontend/components/hyperliquid/PrimaryNav.tsx` — F3: extracts the responsive nav (the `<nav>` inside `AppHeader` plus the new mobile disclosure) into its own component. Receives `items` as props.
- `frontend/components/hyperliquid/PrimaryNav.test.tsx` — F3: renders inline list at `≥ md`, renders disclosure button + collapsed panel at `< md`, opens/closes on click, closes on route change, focus management.
- `frontend/components/ui/card.test.tsx` — F5: covers the new `as` prop renders `<h2>` by default, accepts override, preserves className.
- `tests/unit/test_dashboard_api_hyperliquid_reset_halt.py` — F6: covers the new `POST /api/hl/reset-halt` endpoint. Mocks Redis; asserts kill switch + CB state cleared; returns `{ok: true}`; idempotent on repeat calls. (Backend tests live in `tests/unit/` parallel tree — see CLAUDE.md.)

## New interfaces

- `humanizeEnum(code: string): string` — pure helper, no IO.
- `CardTitle` now accepts an optional `as?: 'h1' | 'h2' | 'h3' | 'h4' | 'p'` prop (default `'h2'`); existing prop signature otherwise unchanged.
- Frontend API client (`frontend/api/hyperliquid.ts`):
  - `resetHLHalt(): Promise<HLResetHaltResponse>` — POST `/api/hl/reset-halt`.
- Backend route (`src/dashboard_api/routes/hyperliquid.py`):
  - `POST /api/hl/reset-halt → { ok: true, reason?: string }` — clears `hl:kill_switch` and `hl:circuit_breaker:state`. No body required. Returns 200 on success, 500 with `{ok: false, reason}` if Redis ops fail.
- Component prop contracts:
  - `<RecentTradesPane trades={…} loading={boolean} symbol={string} />`
  - `<SafetyBanner systemStatus={…} connection={…} resetState={'idle'|'pending'|'ok'|'error'} onResetHalt={() => void} />`
  - `<PositionCard position={…|null} flattenDisabled={boolean} onFlatten={(side, size) => void} />`
  - `<OrderRow order={HLOpenOrder} cancelling={boolean} onCancel={(orderId) => void} />`
  - `<PrimaryNav items={readonly { to: string; label: string }[]} />`

## Test plan

- **unit (frontend, co-located via Vitest):**
  - `frontend/lib/humanizeEnum.test.ts` — parameterised conversions.
  - `frontend/components/ui/card.test.tsx` — `CardTitle` heading semantics + `as` override.
  - `frontend/components/hyperliquid/RecentTradesPane.test.tsx` — three states (loading, empty, populated).
  - `frontend/components/hyperliquid/SafetyBanner.test.tsx` — banner visibility per `systemStatus`, Reset click + pending lifecycle.
  - `frontend/components/hyperliquid/PositionCard.test.tsx` — empty-state, full-tile rendering, Flatten action.
  - `frontend/components/hyperliquid/OrderRow.test.tsx` — Cancel action wired + disabled while in flight.
  - `frontend/components/hyperliquid/PrimaryNav.test.tsx` — disclosure behaviour, route-change close, focus.
- **unit (backend):**
  - `tests/unit/test_dashboard_api_hyperliquid_reset_halt.py` — happy path, Redis failure → 500 + `{ok: false}`, idempotent re-invocation, route returns the expected shape.
- **integration / manual verification (do not skip):**
  - Run `make lint && make test-unit && npm run test:ui` from repo root before commit.
  - Manual viewport sweep at 1440 × 900, 1280 × 800, 768 × 1024, 375 × 812: re-open `/hyperliquid`, confirm: Position values fully visible at desktop; Event Log codes humanised + no overflow; mobile nav reachable via disclosure; Recent Trades shows skeleton then rows or empty state; halted banner exposes Reset action; clicking Reset clears `hl:kill_switch`.
  - Re-run a contrast spot check on `--color-text-faint` text in both light and dark modes; must measure ≥ 4.5:1.

## Do not touch

- Polymarket views (`frontend/views/PolymarketView.tsx`, `frontend/views/CommandCenter.tsx`, `frontend/views/ChartsView.tsx`, `frontend/views/LatencyView.tsx`, `frontend/views/AgentObservabilityView.tsx`) — `CardTitle` change must be source-compatible; do not refactor those views in this PR.
- Backend agents (`src/agents/`, `src/risk/`, `src/executor/`, `src/venues/`, `src/strategy/`) — the only backend change is registering one new dashboard route. Do not alter executor, risk-agent, or kill-switch logic itself; the new endpoint must reuse `HLKillSwitch` and `HLCircuitBreaker` exactly as `scripts/reset_hl_trading_halt.py` does.
- `scripts/reset_hl_trading_halt.py` — keep it functional and untouched (CLI fallback). Share its `_DEFAULT_RISK_CONFIG` if convenient (lift to a shared constant module), but do not delete or restructure the script.
- TradingView chart component (`frontend/components/hyperliquid/TradingViewTerminalChart.tsx`) — out of scope for this PR.
- Bootstrap / SSE snapshot shape — no schema changes to `hl_bootstrap` / `hl_snapshot`. The new operator endpoint is additive only.
- Tests outside `frontend/**` and `tests/unit/test_dashboard_api_*` — do not migrate existing tests; this PR only adds new ones.

## Pre-conditions / notes

- `cancelHLOrder(orderId)` already exists in `frontend/api/hyperliquid.ts` and is currently unused — wire it; no schema change needed.
- `createHLOrder(payload)` accepts `{ symbol, side, orderType, size, leverage, mode, limitPrice? }`. Flatten uses `orderType: 'market'`, `side` = opposite of `position.side`, `size = position.size`, `leverage = position.leverage ?? 1` (verify the field name on `HLAccountPosition` schema before relying on it; if absent, omit and let the backend default).
- The CLI reset script lives at `scripts/reset_hl_trading_halt.py` and is the source of truth for the reset semantics. The new HTTP endpoint must invoke `HLKillSwitch(ops).deactivate()` then `HLCircuitBreaker(ops, risk_config).reset()` — do not reimplement either.
- `_DEFAULT_RISK_CONFIG` in the script duplicates what executor / risk_agent already use. Prefer importing the shared dict if one exists; otherwise lift a single module-level constant and import it from both the script and the new route (DRY).
- The event-log schema (`frontend/schemas/hyperliquid.ts:137-156`) has both `level` ('error' | 'warning' | 'info' | 'success') and `status` (nullable string). F9 fix is purely a frontend variant-mapping change at the badge render site; do NOT change the backend payload.
- `useTradesStore` (`frontend/stores/hyperliquid.ts`) hydrates `recentTrades`/`openOrders`/`eventLog` from the bootstrap snapshot. After a successful Reset / Cancel / Flatten, re-fetch via `getHLBootstrap(selectedSymbol)` + `applyHyperliquidSnapshot(snapshot)` (same pattern already used by `handleOrderSubmit` at `HyperliquidTerminalView.tsx:252`).
- File-size budget per coding standards: `HyperliquidTerminalView.tsx` is already 681 lines — splitting Position, Recent Trades, Safety Banner, Order Row, and the inline panels out is the right direction. Aim for the view to drop below 400 lines after this PR.
- Avoid `as any` and raw type assertions throughout (per standards). Use Zod schemas for new responses.
- Run via `make test-unit` for backend, `npm run test:ui` for frontend; never invoke vitest/jest/pytest directly.
