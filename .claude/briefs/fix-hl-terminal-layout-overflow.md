# Brief: HL Terminal — viewport overflow + header-ribbon consolidation

**Spec:** N/A (sourced from `/ui-ux-auditor` run + operator report, 2026-06-16) **Date:** 2026-06-16
**Evidence:** `ui-ux-audit/audit-report.md` (this session) + measured layout numbers below.

> **Why this brief exists.** On a 14" MacBook at **100% browser zoom** (real content
> viewport ≈ 800–830 px after Brave chrome), the terminal overflows below the chart and
> clips the right rail; the operator has to drop to **90% zoom** to use it — a daily
> annoyance. Root cause is a rigid `h-screen` + `overflow-hidden` shell that crams a fixed
> row stack into exactly 100vh and clips whatever doesn't fit. The same layout carries a
> near-useless **Day P&L / Session Risk row that is 87% empty horizontally** (~1266 px of
> dead space) and costs ~68 px of the vertical height that is overflowing — and Day P&L is
> already shown in the footer. The header ribbon, meanwhile, has **663 px of unused space**
> between Funding and the status badges. This brief reclaims that space and makes the
> layout robust to any viewport height / zoom.

## Measured state (1512 px wide, the 14" default scaling)

- Shell: `frontend/views/HyperliquidTerminalView.tsx:75` — `flex h-screen flex-col gap-3 overflow-hidden`.
- Right rail (`HyperliquidTerminalView.tsx:122`, `min-h-0 overflow-y-auto`): **with a position open, content needs 941 px but has 491 px → 450 px clipped** into an internal scroll.
- At a 1512×830 viewport the document is **895 px tall → overflows by ~65 px**.
- `PortfolioStatsRibbon` row (Day P&L + Session Risk): 1462 px wide, content ends at x≈216 → **1266 px (87%) empty**, 68 px tall.
- Header ribbon gap between `Funding` (ends x≈585) and the `PAPER/ACTIVE/REALTIME` badges (start x≈1248): **663 px free**; two inline stats need ≈190 px.
- Day P&L is already rendered in `FooterStatusBar` (`HyperliquidTerminalView.tsx:180`, clickable → daily-performance modal).
- Under vertical compression the chart's trade-annotation markers (`time stop / SHORT / stop-out / LONG`) overlap the Spread/VWAP/EMA/Imbalance `StatTile` grid below the chart.

## Acceptance criteria

Each is a testable behavior. Ship in one PR.

1. **Day P&L and the session-health score render as inline stats inside the header ribbon** (`TerminalHeader`), placed after the `Funding` stat and before the badge group, matching the existing `_InlineStat` label+value style. The session score keeps its 3-band tone (safe/moderate/elevated) and shows its band.

2. **The standalone Day-P&L / Session-Risk row is removed** from the view (the `<PortfolioStatsRibbon>` mount at `HyperliquidTerminalView.tsx:89`). The pure scoring logic (`computeSessionRiskScore`, `riskBand`, `SAFE_THRESHOLD`, `MODERATE_THRESHOLD`, and the tone/format helpers) is **preserved and still unit-tested** — relocated, not reimplemented.

3. **No clipped or overlapping content at realistic 14" heights.** At a **1512×800 viewport with an open position**, every right-rail panel is reachable and nothing is hidden behind an `overflow-hidden` shell — the page (or the rail) scrolls gracefully instead of clipping. The operator does not need 90% zoom to read the terminal. The mechanism: the shell must not force all content into a fixed `h-screen` box with hidden overflow.

4. **Chart annotations never overlap the metric tiles.** At any viewport height the chart's trade-annotation labels stay within the chart's bounds; the Spread/VWAP/EMA/Imbalance `StatTile` grid is never covered. The chart area retains a sensible minimum height and its marker overlay is clipped to the chart container.

5. **Day P&L is not shown in three places.** After this change it appears in the header ribbon (glanceable stat) and the footer (clickable → modal, a distinct affordance) — the redundant middle-row copy is gone. Acceptable to keep the footer's clickable Day PNL; not acceptable to keep the removed row.

6. **No regression to the flat (no-position) rail or the mobile layout.** The `lg:hidden` `MobilePanelNav` tab flow and the flat-state rail (EntryReadiness + OrderTicket + Leaderboard + RiskContribution + DailyAnalysis) render as before.

## Files to modify

- `frontend/views/HyperliquidTerminalView.tsx`
  - Remove the `<PortfolioStatsRibbon … />` mount (L89–92) and its import.
  - Change the shell (L75) so it tolerates content taller than the viewport: e.g. `min-h-screen` instead of `h-screen` and drop `overflow-hidden` (let the page scroll), **or** keep `h-screen` but make only the main grid/right-rail the scroll region and remove the shell-level clip. Choose whichever keeps the desktop "one-screen when it fits, scroll when it doesn't" feel without clipping. Verify the bottom dock + footer still pin sensibly.
  - Pass the data the header now needs (`systemStatus` and `netPnlUsd`, or a precomputed `{ score, band, dayPnlUsd }`) into `<TerminalHeader>`.

- `frontend/components/hyperliquid/TerminalHeader.tsx`
  - Add Day P&L + Session Risk as inline stats in `_Stats` (or a second stat group) before the `flex-1` spacer (L47). Reuse `_InlineStat`; extend it to support an optional `sublabel`/band so Session Risk can show its band like the old tile did, or convey band via `tone`.
  - Add the corresponding props to `TerminalHeaderProps`.

- `frontend/components/hyperliquid/PortfolioStatsRibbon.tsx`
  - Keep the pure functions; remove/retire the row component. Prefer extracting the pure logic to its own module (see "Files to create") so the row file isn't left as a dead component (one concept per file).

- `frontend/components/hyperliquid/ChartPanel.tsx` (and/or `TradingViewTerminalChart.tsx`)
  - Give the chart container (`L56`, `min-h-0 flex-1`) a minimum height and ensure the marker/annotation overlay is clipped to the chart bounds so labels cannot render over the `StatTile` grid (L66–83).

## Files to create

- `frontend/components/hyperliquid/sessionRisk.ts` — the pure session-health logic moved out of `PortfolioStatsRibbon.tsx` (`computeSessionRiskScore`, `riskBand`, thresholds, tone/format helpers). One concept per file.
- `frontend/components/hyperliquid/sessionRisk.test.ts` — relocate the existing PortfolioStatsRibbon score/band tests here (keep parameterized `it.each` coverage: halted, paused, reject cap, stale signal, negative P&L, clamping, band thresholds).
- Update `frontend/components/hyperliquid/TerminalHeader.test.tsx` — assert Day P&L + Session Risk render with correct value/tone/band and degrade to `—` on null input.

## Verification

- `npm run test:ui` green (Vitest), including relocated sessionRisk tests + updated TerminalHeader tests.
- Manual / Playwright at **1512×800 with a live position**: no page overflow, right rail fully reachable, no annotation↔tile overlap, no 90%-zoom workaround. Re-shoot `ui-ux-audit/screenshots/` for before/after.
- Confirm flat-state rail and mobile (`<lg`) tabs unaffected.

## Out of scope (separate follow-ups — do NOT add silently)

- White-on-blue **accent contrast** (3.68:1) and **missing focus rings** (13/32 controls) — separate audit findings, separate PR.
- **Candles full-payload re-polling** (~199 KB every ~5 s) — separate perf brief.
- **Chart/rail column rebalance** (currently 7fr/3fr) and a global **padding/gap density pass** — optional polish; this brief only removes the wasteful row and stops the overflow.
- Dark-mode `--color-text-faint` contrast (the 2026-05-25 brief's F8 may be unfinished) — track separately.
