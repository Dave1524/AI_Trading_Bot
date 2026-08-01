# Brief: HL Zod schemas — boundary validation for the HL frontend API surface

**Spec:** N/A (audit issue #2 — see [Docs/AUDIT-2026-05-19.md](Docs/AUDIT-2026-05-19.md))
**Date:** 2026-05-22
**Source brief:** [audit-hl-zod-schemas.md](.claude/briefs/audit-hl-zod-schemas.md) — superseded by this PR-ready version (Jesse-aligned, 1-PR scope confirmed).
**Sibling (informational, do not block on):** [audit-hl-routes-decompose-pr1-pydantic-surface.md](.claude/briefs/audit-hl-routes-decompose-pr1-pydantic-surface.md) — backend Pydantic surface. Independent: this brief is written against the **current** wire shape; PR1 preserves that shape, so the schemas remain valid after PR1 lands.

## 1-PR scope verification (Jesse: "Small, atomic commits. One logical unit per commit.")

- **One logical unit:** add boundary validation for the HL API surface in the frontend.
- **Touched surface:** 1 new schema file (~200 LOC), 1 new test file (~150 LOC), 1 refactored API client file (`frontend/api/hyperliquid.ts`, 70 → ~55 LOC), 1 deleted types file (`frontend/types/hyperliquid.ts`, 236 LOC), 5 consumer import-path updates (mechanical).
- **No backend changes.** No UI behavior changes. No new dependencies (Zod is already pinned at `^4.4.3`).
- **Build + test fits one commit:** `npm run build && npm run test:ui && npm run lint` is the green gate.
- **Verdict: fits in one PR.** Conventional title: `feat(frontend): add Zod schemas for HL API; validate at boundary; drop raw casts`.

## Acceptance criteria

- Every HL API response is validated via `safeParse` (through `parseOrThrow` in `frontend/api/client.ts`) before reaching hooks/stores/components. No untyped JSON crosses the boundary.
- Zero raw `as T` casts on JSON in `frontend/api/hyperliquid.ts`. The two existing casts (line 21 `response.json() as Promise<T>`, line 65 `JSON.parse(...) as HLSnapshotResponse`) are gone.
- All HL types in `frontend/types/hyperliquid.ts` are replaced by `z.infer<typeof xSchema>` derivations in `frontend/schemas/hyperliquid.ts`. The legacy `frontend/types/hyperliquid.ts` is **deleted** (single source of truth — Jesse: "Schema-first types"; DIP at the package boundary). Consumers import from `../schemas/hyperliquid`.
- `frontend/schemas/hyperliquid.ts` is the **only** new module under `frontend/schemas/` (Jesse: one file per tightly-bound group — all HL wire shapes are one concept; mirrors the existing `trade.ts`/`signal.ts`/`latency.ts` pattern).
- `frontend/schemas/hyperliquid.test.ts` exists, co-located, and covers every exported schema with at least one valid fixture (round-trip via `parse`) and one invalid fixture (rejected via `safeParse`). Repeated valid/invalid cases use `it.each` (Jesse: parameterize when 3+ cases share shape).
- `HLTerminalHint` is a Zod `discriminatedUnion('kind', [...])` over the three existing variants. Each variant parses on its own; a payload with an unknown `kind` is rejected.
- SSE listener (`createHLStream`) wraps `hlSnapshotResponseSchema.parse(JSON.parse(...))` in a try/catch — schema mismatch logs `console.error` and the listener returns without invoking `onSnapshot`. `EventSource` is not closed on a single bad tick.
- `npm run build` (tsc + vite) passes. `npm run test:ui` passes. `npm run lint` passes.
- Grep gate: `grep -nE "as HL[A-Z][A-Za-z]*Response|as Promise<T>|frontend/types/hyperliquid" frontend/` returns empty.

## Confirmed current state (verified 2026-05-22)

- [frontend/api/hyperliquid.ts](frontend/api/hyperliquid.ts) (70 LOC) — private `request<T>(path, init)` helper with `response.json() as Promise<T>` at line 21. `createHLStream` casts the SSE payload at line 65. All other API modules in `frontend/api/` already route through `apiGet`/`apiPost` from [frontend/api/client.ts](frontend/api/client.ts) — this is the **last untyped wire surface in the app**.
- [frontend/api/client.ts](frontend/api/client.ts) (128 LOC) — already exports `apiGet(endpoint, schema?)` and `apiPost(endpoint, body?, schema?)` with `parseOrThrow` (line 36) that throws `Error("API response shape mismatch at <endpoint>: <zod-error>")`. **Do not modify.** The HL API just needs to consume these.
- [frontend/api/client.test.ts](frontend/api/client.test.ts) (55 LOC) — reference test pattern (vitest, mocked `fetch`, asserts schema-success + shape-mismatch + non-2xx + no-schema cases). Mirror this style.
- [frontend/types/hyperliquid.ts](frontend/types/hyperliquid.ts) (236 LOC) — pure TS types. 22 exported `HL*` types, including the `HLTerminalHint` union (3 variants keyed by `kind: 'fills_on_other_symbols' | 'stale_signal' | 'stale_features'`).
- [frontend/schemas/](frontend/schemas/) — 13 existing schema files; **no `hyperliquid.ts`**. Reference patterns: `trade.ts` (90 LOC — multiple schemas + derived types in one file), `agent-observability.ts` (40 LOC — schema + nested response + derived types).
- Consumers of `../types/hyperliquid` (verified via grep):
  1. [frontend/api/hyperliquid.ts](frontend/api/hyperliquid.ts) — 9 imported types
  2. [frontend/stores/hyperliquid.ts](frontend/stores/hyperliquid.ts) — 13 imported types
  3. [frontend/stores/hyperliquid.test.ts](frontend/stores/hyperliquid.test.ts) — `HLSnapshotResponse`
  4. [frontend/components/hyperliquid/TradingViewTerminalChart.tsx](frontend/components/hyperliquid/TradingViewTerminalChart.tsx) — 3 types
  5. [frontend/components/hyperliquid/TradingViewTerminalChart.test.tsx](frontend/components/hyperliquid/TradingViewTerminalChart.test.tsx) — 2 types
  6. [frontend/views/HyperliquidTerminalView.tsx](frontend/views/HyperliquidTerminalView.tsx) — 4 types
- Test script: `npm run test:ui` runs `vitest run` (from [package.json](package.json); the dashboard is the only npm workspace — there is no separate `frontend/package.json`).
- Zod version: `^4.4.3` (pinned in [package.json](package.json)). Supports `z.discriminatedUnion`, `z.literal`, `.nullable()`, `z.infer`, `safeParse` — all features required by this brief.

## Files to create

### `frontend/schemas/hyperliquid.ts`

One Zod schema per HL wire shape; derived type via `z.infer` co-exported. Conventions:
- camelCase schema names (`hlTopBarStateSchema`); PascalCase derived types (`HLTopBarState`) — matches existing files.
- `.nullable()` for `| null` fields. **Do not use `.optional()`** unless the field can be genuinely absent from the JSON payload (only `terminalHints`, `polyDataStale`, `hlFeedStale`, `limitPrice` qualify).
- `z.literal(...)` union for closed string sets (`HLTimeframe`, `mode`, `automationStatus`, `side`, `orderType`, `status`, `level`, `kind` on hints, `kind` on event-log entries).
- `z.discriminatedUnion('kind', [...])` for `HLTerminalHint`.

Required exports (schema + derived type for each; the derived type name is the existing PascalCase identifier):

```
hlTimeframeSchema             → HLTimeframe
hlCandleSchema                → HLCandle
hlTopBarStateSchema           → HLTopBarState
hlMarketSnapshotSchema        → HLMarketSnapshot
hlOrderBookLevelSchema        → HLOrderBookLevel
hlOrderBookSchema             → HLOrderBook
hlRecentTradeSchema           → HLRecentTrade
hlSignalMetricsSchema         → HLSignalMetrics       (nested in HLSignalSummary)
hlSignalSummarySchema         → HLSignalSummary
hlPositionStateSchema         → HLPositionState
hlOpenOrderSchema             → HLOpenOrder
hlEventLogEntrySchema         → HLEventLogEntry
hlTerminalHintFillsSchema     → HLTerminalHintFills   (kind='fills_on_other_symbols')
hlTerminalHintStaleSignalSchema   → HLTerminalHintStaleSignal   (kind='stale_signal')
hlTerminalHintStaleFeaturesSchema → HLTerminalHintStaleFeatures (kind='stale_features')
hlTerminalHintSchema          → HLTerminalHint        (discriminatedUnion)
hlCircuitBreakerSchema        → HLCircuitBreaker      (nested in HLSystemStatus)
hlSystemMetricsSchema         → HLSystemMetrics       (nested in HLSystemStatus)
hlSystemStatusSchema          → HLSystemStatus
hlChartMarkerSchema           → HLChartMarker
hlAccountStateSchema          → HLAccountState
hlSnapshotResponseSchema      → HLSnapshotResponse
hlBootstrapResponseSchema     → HLBootstrapResponse   (alias: `export const hlBootstrapResponseSchema = hlSnapshotResponseSchema`)
hlCandleResponseSchema        → HLCandleResponse
hlAccountResponseSchema       → HLAccountResponse
hlOpenOrdersResponseSchema    → HLOpenOrdersResponse
hlEventLogResponseSchema      → HLEventLogResponse
hlOrderRequestSchema          → HLOrderRequest
```

LOC budget: ≤ 200. If the file grows past the budget, split off `hlTerminalHintSchema` + its three variants into `frontend/schemas/hyperliquid-hints.ts` (Jesse: "When in doubt, split"). Re-export from `hyperliquid.ts` so the public import surface stays one file.

### `frontend/schemas/hyperliquid.test.ts`

Mirrors [client.test.ts](frontend/api/client.test.ts) style (vitest, `describe`/`it`, no React rendering). Required suites:

- **Per-schema happy/sad** — `it.each` with rows `{ name, schema, validFixture, invalidFixture }` for the atomic schemas (`hlCandleSchema`, `hlOrderBookLevelSchema`, `hlRecentTradeSchema`, `hlChartMarkerSchema`, `hlSignalMetricsSchema`, `hlCircuitBreakerSchema`, `hlSystemMetricsSchema`, `hlPositionStateSchema`, `hlOpenOrderSchema`, `hlEventLogEntrySchema`, `hlOrderRequestSchema`). Each row asserts `schema.parse(validFixture)` round-trips and `schema.safeParse(invalidFixture).success === false`.
- **Response-level** — one `describe` for `hlSnapshotResponseSchema` with a single large `validBootstrapFixture` (covers the deep nesting in one place). Tests: round-trip, drops unknown top-level keys (or rejects — match Zod default of stripping), rejects when a nested required field has wrong type (e.g. `topBar.price` as a string).
- **Discriminated union** — `describe('hlTerminalHintSchema')` with `it.each` over the three variants asserting each parses; a separate `it` for the wrong-`kind` rejection case.
- **SSE-payload sanity** — `it('rejects a snapshot that drops a required nested object')` covering the SSE failure mode (so the listener's try/catch path is exercised behaviorally via the schema, not via mocked `EventSource`).

Fixtures live inline at the top of the file as `const` objects (no separate fixtures module — premature). Use `as const` only on the top-level literal; do **not** sprinkle `as const` inside (Jesse: "`as const` is fine" but minimal).

## Files to modify

### `frontend/api/hyperliquid.ts`

Rewrite from scratch. Final shape (~55 LOC):

```typescript
import { apiGet, apiPost } from './client'
import {
  hlAccountResponseSchema,
  hlBootstrapResponseSchema,
  hlCandleResponseSchema,
  hlEventLogResponseSchema,
  hlOpenOrdersResponseSchema,
  hlOpenOrderSchema,
  hlSnapshotResponseSchema,
} from '../schemas/hyperliquid'
import type {
  HLOrderRequest,
  HLSnapshotResponse,
  HLTimeframe,
} from '../schemas/hyperliquid'

const API_BASE = '/api'

export const getHLBootstrap = (symbol: string) =>
  apiGet(`/hl/bootstrap?${new URLSearchParams({ symbol })}`, hlBootstrapResponseSchema)

export const getHLCandles = (symbol: string, timeframe: HLTimeframe) =>
  apiGet(`/hl/market/${symbol}/candles?${new URLSearchParams({ timeframe })}`, hlCandleResponseSchema)

export const getHLAccount = (symbol: string) =>
  apiGet(`/hl/account?${new URLSearchParams({ symbol })}`, hlAccountResponseSchema)

export const getHLOpenOrders = (symbol: string) =>
  apiGet(`/hl/open-orders?${new URLSearchParams({ symbol })}`, hlOpenOrdersResponseSchema)

export const getHLEventLog = (symbol: string) =>
  apiGet(`/hl/event-log?${new URLSearchParams({ symbol })}`, hlEventLogResponseSchema)

export const createHLOrder = (payload: HLOrderRequest) =>
  apiPost('/hl/orders', payload, hlOpenOrderSchema)

export const cancelHLOrder = (orderId: string) =>
  apiPost(`/hl/orders/${orderId}/cancel`, undefined, hlOpenOrderSchema)

export function createHLStream(
  symbol: string,
  onSnapshot: (snapshot: HLSnapshotResponse) => void,
) {
  const source = new EventSource(`${API_BASE}/hl/stream?${new URLSearchParams({ symbol })}`)
  source.addEventListener('snapshot', (event) => {
    const raw = (event as MessageEvent<string>).data
    try {
      onSnapshot(hlSnapshotResponseSchema.parse(JSON.parse(raw)))
    } catch (error) {
      console.error('HL snapshot schema mismatch — skipping tick', error)
    }
  })
  return source
}
```

Notes on the rewrite:
- Drop the local `request<T>` helper entirely. `apiGet`/`apiPost` already encapsulate fetch + error handling + schema validation.
- Single level of abstraction per function (Jesse): each endpoint is one `apiGet`/`apiPost` call returning a Promise.
- `createHLStream` is the one function that doesn't go through `apiGet` (SSE, not fetch). Try/catch protects the listener.
- `API_BASE` stays only because `EventSource` needs the full URL.
- Imports: types come from `../schemas/hyperliquid` (Zod-derived), schemas come from the same module.

### Consumers (5 mechanical import-path updates)

For each file below, change `from '../types/hyperliquid'` / `from '../../types/hyperliquid'` to `from '../schemas/hyperliquid'` / `from '../../schemas/hyperliquid'`. The types stay assignment-compatible (Zod-inferred shapes match the hand-written types byte-for-byte). No other edits.

- [frontend/stores/hyperliquid.ts](frontend/stores/hyperliquid.ts) (line 18)
- [frontend/stores/hyperliquid.test.ts](frontend/stores/hyperliquid.test.ts) (line 4)
- [frontend/components/hyperliquid/TradingViewTerminalChart.tsx](frontend/components/hyperliquid/TradingViewTerminalChart.tsx) (line 21)
- [frontend/components/hyperliquid/TradingViewTerminalChart.test.tsx](frontend/components/hyperliquid/TradingViewTerminalChart.test.tsx) (line 4)
- [frontend/views/HyperliquidTerminalView.tsx](frontend/views/HyperliquidTerminalView.tsx) (line 32)

If any test or store has a strict type comparison that fails after the swap (e.g. an inferred type that's slightly looser than the original hand-written one — Zod treats `optional` and `nullable` distinctly), tighten the schema, not the consumer.

### Files to delete

- [frontend/types/hyperliquid.ts](frontend/types/hyperliquid.ts) — 236 LOC of pure TS types, fully superseded by `z.infer` exports from `frontend/schemas/hyperliquid.ts`. Single source of truth (Jesse: "Schema-first types"). `git rm` after the consumer imports are updated and `npm run build` is green.

## New interfaces

```
// frontend/schemas/hyperliquid.ts
// (Schemas listed above; each exports `<name>Schema` + derived `<PascalCaseName>` type.)
```

No new API endpoints. No new functions in `frontend/api/hyperliquid.ts` — only the same 8 exports re-implemented via `apiGet`/`apiPost`.

## Test plan

- **Unit (`frontend/schemas/hyperliquid.test.ts`):** `it.each` over the atomic-schema rows (valid round-trip + invalid rejected); response-level fixtures (`validBootstrapFixture`); discriminated-union variants + wrong-`kind` rejection; SSE-payload sanity (missing required nested object rejected).
- **Existing tests stay green:** [frontend/stores/hyperliquid.test.ts](frontend/stores/hyperliquid.test.ts), [frontend/components/hyperliquid/TradingViewTerminalChart.test.tsx](frontend/components/hyperliquid/TradingViewTerminalChart.test.tsx), [frontend/api/client.test.ts](frontend/api/client.test.ts) — no edits required, types assignment-compatible.
- **TypeScript build:** `npm run build` (runs `tsc -b` then `vite build`). Catches consumer-side type incompatibilities.
- **Lint:** `npm run lint`.
- **Test runner:** `npm run test:ui` (vitest).
- **Manual smoke (post-merge, not blocking):** start the dev server + a Redis with seeded HL state. Open the HL terminal. Confirm:
  1. Bootstrap loads (no `shape mismatch at /hl/bootstrap` console error).
  2. Candle fetch returns and renders.
  3. SSE stream ticks every ~1s.
  4. Submitting a paper order works.
  5. With the dev server connected to a backend missing a required field, the console shows the schema-mismatch error and the affected call doesn't propagate bad data into stores.

## Do not touch

- **Backend (`src/`)** — out of scope. The Pydantic surface (`audit-hl-routes-decompose-pr1-pydantic-surface.md`) is independent and may land before or after this PR.
- **`frontend/api/client.ts`** — already correct; reuse, don't modify.
- **`frontend/schemas/*.ts` (existing files)** — leave as-is.
- **Component rendering logic** — boundary validation, not UI.
- **`HLOrderRequest` outbound validation at submit time** — out of scope. (The brief recommends `apiPost('/hl/orders', payload, hlOpenOrderSchema)` validates the **response**; client-side request validation can be a follow-up if false alerts surface.)
- **Boolean naming in wire-shape fields** (`paperMode`, `liveModeEnabled`, `killSwitchActive`, `halted`, `stale`) — these are backend-emitted keys. Renaming requires backend coordination — out of scope. Jesse's `is*`/`has*` convention applies to new identifiers we author, not to wire shapes we mirror.

## Pre-conditions / notes

- **Zod v4 API:** `z.discriminatedUnion` is stable, `z.literal` accepts string/number/boolean. `.nullable()` differs from `.optional()` — match the source type strictly.
- **camelCase wire shape preserved exactly.** Backend currently emits camelCase; schemas mirror 1:1. Post-PR1 (backend Pydantic) preserves the same shape — no schema changes required when PR1 lands.
- **SSE error policy:** schema-validation failure in the listener logs and returns. `EventSource` does **not** auto-reconnect on listener exceptions, so an uncaught throw would silently kill the stream. Try/catch is mandatory.
- **TS narrowing on discriminated union:** consumers can `switch (hint.kind)` and Zod-inferred narrowing matches the existing hand-written union exactly. Verify in `HyperliquidTerminalView.tsx` if any narrowing exists today.
- **Z.infer round-trip caveat:** if a hand-written type uses `Record<string, number>`, Zod's `z.record(z.string(), z.number())` inference produces `Record<string, number>` in Zod 4.x — compatible. If a field uses `string` as the type for what's really an enum (e.g. `HLRecentTrade.side` is currently `string`), schema it as `z.string()` not `z.union([z.literal('buy'), z.literal('sell')])` — wire shape preserved.
- **No new dependencies.** Zod 4.4.3 already shipped.
- **Single commit, conventional title:** `feat(frontend): add Zod schemas for HL API; validate at boundary; drop raw casts`. Body references audit issue #2; notes the soft dependency on backend PR1.

## Order of work

1. Create `frontend/schemas/hyperliquid.ts` with all schemas + derived types. Run `npm run build` — must compile (no consumers yet on the new module).
2. Create `frontend/schemas/hyperliquid.test.ts` with `it.each` happy/sad + discriminated-union coverage. `npm run test:ui` green.
3. Rewrite `frontend/api/hyperliquid.ts` to use `apiGet`/`apiPost` + schemas. `npm run build` green.
4. Update the 5 consumer files to import from `../schemas/hyperliquid` (or `../../schemas/hyperliquid`). `npm run build` + `npm run test:ui` green.
5. `git rm frontend/types/hyperliquid.ts`. Final `npm run build && npm run test:ui && npm run lint`.
6. Grep gate: `grep -nE "as HL[A-Z][A-Za-z]*Response|as Promise<T>|frontend/types/hyperliquid" frontend/` returns empty.
7. Single commit per the conventional-title above.
