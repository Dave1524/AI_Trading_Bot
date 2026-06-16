# UI/UX Audit Report
## Hyperliquid Terminal — http://138.201.88.30:8000/hyperliquid
### Audited: 2026-06-16 | Viewports: 1440×900, 768×1024, 375×812 | Tool: Playwright MCP (Chromium)

## Overall Score: 75 / 100 (Grade: C)

| Category | Weight | Score | Grade |
|----------|--------|-------|-------|
| Visual Design | 15% | 82 | B |
| Layout & Responsiveness | 15% | 68 | D+ |
| Navigation & IA | 15% | 78 | C+ |
| Accessibility (a11y) | 20% | 66 | D |
| Performance & Loading | 10% | 74 | C |
| Content & Readability | 10% | 80 | B |
| Interaction & Feedback | 15% | 80 | B |
| **Weighted Overall** | | **75** | **C** |

---

## Executive Summary

This is a genuinely strong, professional trading terminal. The visual system is intentional and cohesive — a dark Bloomberg/Kraken-Pro aesthetic with a deliberate two-font pairing (Space Grotesk for labels, JetBrains Mono for numeric data, so tabular figures align), semantic green/red P&L colors, and a fully-built, consistent light mode. Content labeling is excellent: every metric is named, statuses are plain-language ("Paper mode is active", "ready", "No open positions"), and the Entry Readiness panel surfaces live condition checks with value-vs-threshold (`52.94 / 25.00`) — best-in-class real-time feedback. Initial load is fast (FCP 628ms, interactive 372ms) and the console is clean (0 errors/warnings).

What holds it to a **C** is a cluster of concrete, fixable defects concentrated in the highest-weighted category (accessibility, 20%) and in responsiveness. Three issues stand out as systemic: **(1) white text on the primary blue accent measures 3.68:1 — below the WCAG AA 4.5:1 minimum** — and this affects every primary action (Buy/Sell, Market/Limit, Submit Paper Order) plus the active nav and timeframe pills. **(2) 13 of 32 interactive controls (40%) render no visible keyboard focus ring** — the timeframe pills, Buy/Sell, Market/Limit and the symbol selector suppress `outline` with no replacement. **(3) The page scrolls horizontally at both tablet (943px content in a 768px viewport) and mobile (433px in 375px)** because the top header bar doesn't collapse/wrap, and on mobile the chart's trade annotations visually collide with the EMA/Imbalance metric cards.

None of these are architectural — they're CSS/markup fixes. The desktop experience is the primary use case and it is excellent; addressing the accent contrast, focus rings, and the header overflow would lift this comfortably into B territory.

> **Method note:** Contrast was computed in-page (WCAG relative-luminance). Two initial "1.0:1" results on the logo "H" and "AI TRADING BOT" were **false positives** — that text sits on a `radial-gradient(rgba(59,130,246,0.18)…)` overlay the sampler couldn't resolve to a flat color; verified and excluded. Static audit could not measure true LCP/CLS via PerformanceObserver, nor hover/transition micro-states; those are noted as not-verified rather than scored against.

---

## Priority Recommendations

### 🔴 Critical (fix immediately)
1. **Primary-accent contrast fails AA (3.68:1).** White text on the `#3b82f6`-class blue fails the 4.5:1 normal-text minimum on Buy/Sell, Market/Limit, Submit Paper Order, the active nav pill ("Hyperliquid") and the active timeframe pill ("5m"). **Fix:** darken the *filled-button* background one–two steps (e.g. blue-600 `#2563eb` → blue-700 `#1d4ed8`, which gives ≈5.9:1 with white) — keep the lighter blue for borders/hover only. WCAG 1.4.3.
2. **No visible keyboard focus indicator on 40% of controls.** 13/32 controls (`<select>` symbol, 1m/5m/15m/1h, Buy/Sell, Market/Limit) set `outline: none` with only a transparent box-shadow. Keyboard users can't see focus. **Fix:** add a single global `:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }` and stop suppressing it on custom buttons. WCAG 2.4.7.
3. **Horizontal scroll at tablet & mobile.** The top header row (brand + 6 nav links + clock + RUNNING badge) doesn't wrap/collapse: content is 943px at 768px (+175) and 433px at 375px (+58). **Fix:** move nav into the hamburger below ~1024px and allow the header to wrap or hide the clock/secondary chrome at narrow widths.

### 🟡 Important (fix soon)
4. **Mobile layout collision.** The chart's absolutely-positioned trade annotations (`SHORT: 0.0002 @ 66299.00`, stop labels) overlap the EMA 20 / Imbalance metric cards at 375px. **Fix:** let the annotation list flow in normal document order below a fixed-height chart, or add bottom clearance + z-index separation at the mobile breakpoint.
5. **Candles endpoint re-fetches the full 2000-bar payload (~199KB) every ~5s.** Measured 7.9MB over ~3 minutes from `/api/hl/market/BTC/candles` alone — pure polling of the entire history. For an all-day-open terminal this is significant bandwidth/server/battery cost. **Fix:** fetch the 2000 bars once on mount, then update incrementally (latest-bar endpoint or websocket feeding the existing `hl:closed_candles` data).
6. **Dark-mode muted text below AA.** Clock `08:45:00` rgb(142,160,191) = 2.65:1; header subtitle "Hyperliquid Terminal + Legacy Ops" rgb(113,133,164)@10px = 3.75:1. **Fix:** lighten muted-foreground tokens to ≥4.5:1 on the dark panel (≈`#cbd5e1`). (Light mode already passes at 5.5–6.0:1.)
7. **Generic page title.** `<title>` is "dashboard". **Fix:** set it dynamically, e.g. "Hyperliquid Terminal — BTC · AI Trading Bot" (helps tabs, bookmarks, screen-reader page identity).

### 🟢 Nice-to-have (polish)
8. **Touch-target sizing.** Every visible interactive target is <44×44px at tablet/mobile (17/17 and 12/12). Bump min-height to ~44px (or ≥24px with spacing per WCAG 2.5.8) on touch breakpoints.
9. **Nested-scroll discoverability.** The right rail hides 707px in an internal scroll container — Strategy Leaderboard and Daily Analysis sit below the fold with no scroll affordance. Add a fade/indicator, make panels collapsible, or surface them in the desktop tab system.
10. **Landmark semantics.** The top bar and bottom status bar are `<div>`s. Wrap them in `<header>` and `<footer>` so assistive tech exposes banner/contentinfo regions (currently 0 of each).
11. **Tiny type.** 10px is used on 48 elements. Genre-appropriate density, but consider a 11–12px floor for labels to ease readability.

---

## Category Breakdown

### 1. Visual Design — 82 / 100 (B)
**Strengths:** Cohesive professional dark terminal; intentional dual-font system (Space Grotesk ×99 / JetBrains Mono ×54) with monospace reserved for numerics; consistent accent + semantic P&L colors; subtle radial-gradient panel depth; complete, polished light mode.
**Weaknesses:** Aggressive 10–14px type scale (10px ×48) strains readability; muted slate text fails contrast in dark mode; mobile annotation/card overlap.

### 2. Layout & Responsiveness — 68 / 100 (D+)
**Strengths:** Excellent single-screen desktop terminal (docH 965 ≈ one viewport at 1440×900); genuine responsive transforms — right rail collapses to Chart/Position/Activity tabs at tablet, nav → hamburger at mobile.
**Weaknesses:** Horizontal scroll at 768 (+175px) and 375 (+58px) from an uncollapsed header; mobile annotation overlap; all tap targets <44px at touch widths; 707px of content trapped in a nested scroll.

### 3. Navigation & IA — 78 / 100 (C+)
**Strengths:** Clear primary nav with `<nav aria-label="Primary">`, visible active/pressed states, mobile hamburger; logical top-to-bottom IA (market → chart/readiness → ticket → leaderboard → analysis → positions); good sub-nav (Positions/Events/Decisions, regime filters).
**Weaknesses:** Generic `<title>"dashboard"`; no `<header>`/`<footer>` landmarks; below-fold panels in nested scroll lack a wayfinding cue.

### 4. Accessibility — 66 / 100 (D)
**Strengths:** Clean heading order (h1→h2×5, no skips); `lang="en"`, `<main>`, 12 aria-labeled regions; **all 26 buttons / 3 inputs labeled** (icon-only theme toggle has "Switch to light mode"); real table semantics + sortable column buttons + `[pressed]` toggle states; no positive tabindex, no div-onclick; 0 console errors; light-mode contrast strong (5.5–6.0:1).
**Weaknesses:** Primary-accent text 3.68:1 (AA fail) across core actions; dark-mode muted text 2.65–3.75:1; 13/32 controls with no visible focus ring (2.4.7); missing banner/contentinfo landmarks.

### 5. Performance & Loading — 74 / 100 (C)
**Strengths:** Fast first load — domInteractive 372ms, DCL/load 520ms, FP 504ms, FCP 628ms; purged CSS (1.1KB); single 645KB JS bundle; clean console.
**Weaknesses:** Continuous polling of 6 endpoints; the candles endpoint re-pulls the full 2000-bar history (~199KB) every ~5s (7.9MB/3min) instead of incremental updates; no code-splitting (acceptable at this size).

### 6. Content & Readability — 80 / 100 (B)
**Strengths:** Every metric clearly labeled (Mark, Oracle, Funding, Regime, Confidence, Signal age…); monospace numerics aid scanning; plain-language statuses; strong information scent (condition value vs threshold shown inline).
**Weaknesses:** 10px micro-text; raw engine identifiers exposed without tooltip/glossary (`hl_trend_continuation`, `edge_below_cost`, `no_trade_zone_long_extended`); muted-label contrast (overlaps a11y).

### 7. Interaction & Feedback — 80 / 100 (B)
**Strengths:** Rich, live state model — pressed toggles, Buy/Sell selection, Paper/Active/Realtime badges, live clock/price/signal-age, sortable columns, regime filters; order ticket gives explicit status; Entry Readiness shows live ✓/✗ condition checks — excellent system-status visibility (Nielsen #1).
**Weaknesses:** Missing keyboard focus feedback on 40% of controls; mobile overlap degrades clarity; loading/skeleton states and hover micro-interactions not verifiable via static audit.

---

## Evidence (measured)
- **Heading order:** H1 "Hyperliquid Terminal — BTC" → H2 ×5 (Chart Context, Entry Readiness, Order Ticket, Strategy Leaderboard, Daily Analysis). No skips.
- **Landmarks:** nav 1, main 1, header 0, footer 0, aria-labeled regions 12.
- **Interactive:** 26 buttons, 7 links, 3 inputs — 0 unlabeled. Focus ring present on 19/32, absent on 13/32.
- **Contrast fails (dark):** primary-accent white 3.68:1 (Buy/Sell/Market/Submit/active pills); clock 2.65:1; subtitle 3.75:1. (Logo "H"/brand 1.0–1.15 = gradient false-positives, excluded.)
- **Contrast (light):** Mark 6.02, Regime/Confidence 5.52, Chart Context 6.02 — all pass.
- **Responsive:** 768 → scrollW 943 (overflow +175); 375 → scrollW 433 (overflow +58), nav→hamburger, annotation/card overlap; tap targets <44px (17/17 tablet, 12/12 mobile).
- **Performance:** interactive 372ms, load 520ms, FCP 628ms; 6 polled endpoints; candles 40×~199KB = 7.9MB/~3min; bot/status ~every 2s (38KB total).
- **Type system:** Space Grotesk + JetBrains Mono; sizes 10px(48) / 12px(51) / 14px(35) dominant.

## Screenshots
- `screenshots/desktop-hyperliquid.png` — 1440×900 dark (primary)
- `screenshots/desktop-lightmode.png` — 1440×900 light
- `screenshots/tablet-hyperliquid.png` — 768×1024 (right rail → tabs)
- `screenshots/mobile-hyperliquid.png` — 375×812 (hamburger; annotation/card overlap visible)
