# Brief: Audit — Zod schema validation for the HL frontend API surface
**Spec:** N/A (audit issue #2)  **Date:** 2026-05-20

## Acceptance criteria
- Every HL API response is validated at the boundary (in `frontend/api/hyperliquid.ts`) before reaching components. No untyped JSON crosses into hooks/stores.
- Zero raw `as T` casts on JSON in `frontend/api/hyperliquid.ts` (the two existing casts at line 22 and line 65 are removed).
- Schemas follow the same conventions as `frontend/schemas/trade.ts`, `frontend/schemas/signal.ts`, etc.: Zod schemas with derived TypeScript types via `z.infer<typeof xSchema>`.
- A co-located unit test exists for each schema with at least one valid fixture and one invalid fixture asserting `safeParse` returns `success: false`.
- `npm run test:ui` (frontend) passes.
- `npm run lint` (or the repo's frontend lint script) passes.
- Grep gate: `grep -nE "as HL[A-Z][A-Za-z]*Response|as Promise<T>" frontend/api/hyperliquid.ts` returns empty.

## Confirmed current state (verified, 2026-05-20)
- `frontend/api/hyperliquid.ts` defines a private `request<T>(path, init)` that returns `response.json() as Promise<T>` — a raw cast (line 22).
- The SSE handler `createHLStream` does `JSON.parse((event as MessageEvent<string>).data) as HLSnapshotResponse` — the second raw cast (line 65).
- HL response *types* are defined in `frontend/types/hyperliquid.ts` (236 LOC) — pure TS types with no runtime schemas. Every other API domain (trade, signal, latency, health, bot, polymarket, docker, market-data, system-logs, agent-observability, hl-latency, trade-events, metrics) already has a Zod schema in `frontend/schemas/`.
- `frontend/api/client.ts` exports the canonical `apiGet(endpoint, schema)` / `apiPost(endpoint, body, schema)` helpers that already do `safeParse` and throw a `"shape mismatch at <endpoint>"` error on validation failure (`parseOrThrow`, line 36). `client.test.ts` is the reference test pattern.
- `frontend/stores/hyperliquid.ts`, `frontend/views/HyperliquidTerminalView.tsx`, `frontend/components/hyperliquid/TradingViewTerminalChart.tsx`, and `frontend/App.tsx` consume the HL API client. Their types come from `frontend/types/hyperliquid.ts`.
- HL response shapes to schema-ify (every `export type HL*` in `frontend/types/hyperliquid.ts`): `HLCandle`, `HLTopBarState`, `HLMarketSnapshot`, `HLOrderBookLevel`, `HLOrderBook`, `HLRecentTrade`, `HLSignalSummary`, `HLPositionState`, `HLOpenOrder`, `HLEventLogEntry`, `HLTerminalHint` (discriminated union — three variants), `HLSystemStatus`, `HLChartMarker`, `HLAccountState`, `HLSnapshotResponse` (aliased as `HLBootstrapResponse`), `HLCandleResponse`, `HLAccountResponse`, `HLOpenOrdersResponse`, `HLEventLogResponse`, `HLOrderRequest`, `HLTimeframe`.
- Backend dependency: brief `audit-events-pydantic` (#1 referenced in the audit) tightens the backend response types. The frontend schemas should be written against the **current** response shapes (as observed in `src/dashboard_api/routes/hyperliquid.py`); when the backend brief lands and tightens types (e.g. enum literals where strings used to be free-form), revisit the schemas. Note the dependency in the commit body but do not block on it.

## Files to create
- `frontend/schemas/hyperliquid.ts` — one Zod schema per HL type. Each schema:
  - Mirrors the type fields in `frontend/types/hyperliquid.ts`.
  - Uses `z.literal(...)` for the literal-string union fields (`HLTimeframe`, side, orderType, mode, status, kind, level, automationStatus, source).
  - Uses `z.discriminatedUnion('kind', [...])` for `HLTerminalHint` (three variants keyed by `kind`).
  - Uses `.nullable()` for `... | null` fields (e.g. price/oraclePrice in `HLTopBarState`).
  - Exports both the schema and the derived type (`export type HLTopBarState = z.infer<typeof hlTopBarStateSchema>`). Keep the type names identical so callers don't change.
  - Keep symbol names camelCase (matches existing schema files).
- `frontend/schemas/hyperliquid.test.ts` — co-located test, one suite per schema:
  - Valid fixture round-trip: `expect(hlSnapshotResponseSchema.parse(validFixture)).toEqual(validFixture)`.
  - Invalid fixture rejection: `expect(hlSnapshotResponseSchema.safeParse(invalidFixture).success).toBe(false)`.
  - Discriminated union: assert each `HLTerminalHint` variant parses, and a wrong-kind payload is rejected.
  - Reuse one large `validBootstrap` fixture for the response-level schemas; build minimal fixtures for atomic schemas (`hlCandleSchema`, `hlOrderBookLevelSchema`, etc.).

## Files to modify
- `frontend/api/hyperliquid.ts` — refactor:
  - Delete the local `request<T>` helper.
  - Re-implement each function via `apiGet` / `apiPost` from `./client`, passing the matching schema:
    ```typescript
    export function getHLBootstrap(symbol: string) {
      return apiGet(`/hl/bootstrap?${new URLSearchParams({ symbol })}`, hlBootstrapResponseSchema)
    }
    ```
  - For `createHLOrder` (POST), use `apiPost('/hl/orders', payload, hlOpenOrderSchema)`. Add `hlOrderRequestSchema` parsing on the input side (optional but recommended — catches frontend-side typos before they hit the network).
  - For `createHLStream` (SSE): keep the `EventSource` flow, but replace the cast with `hlSnapshotResponseSchema.parse(JSON.parse((event as MessageEvent<string>).data))`. If schema validation fails inside the listener, log the error and skip the snapshot (do not crash the stream). Wrap the parse in a try/catch.
  - Drop the `import type { ... }` block that pulls types from `../types/hyperliquid` — instead import the inferred types from `../schemas/hyperliquid`. The existing types file (`frontend/types/hyperliquid.ts`) can stay (still useful for consumer code) but its re-exports should source from the schema module to keep a single source of truth.
- `frontend/types/hyperliquid.ts` — convert each `export type HL... = { ... }` block to `export type HL... = z.infer<typeof hl...Schema>` re-exports from `../schemas/hyperliquid`, OR delete the file entirely if every consumer can be updated to import from `frontend/schemas/hyperliquid` directly. Preferred: delete the types file and update imports — fewer indirection layers. Either is acceptable.
- Consumer files (`frontend/stores/hyperliquid.ts`, `frontend/components/hyperliquid/*`, `frontend/views/HyperliquidTerminalView.tsx`, `frontend/App.tsx`) — update the `import` paths if the types file is deleted; otherwise no changes (types remain assignment-compatible).

## New interfaces
- `frontend/schemas/hyperliquid.ts` exports (schema + derived type for each):
  - `hlTimeframeSchema`, `hlCandleSchema`, `hlTopBarStateSchema`, `hlMarketSnapshotSchema`, `hlOrderBookLevelSchema`, `hlOrderBookSchema`, `hlRecentTradeSchema`, `hlSignalSummarySchema`, `hlPositionStateSchema`, `hlOpenOrderSchema`, `hlEventLogEntrySchema`, `hlTerminalHintSchema`, `hlSystemStatusSchema`, `hlChartMarkerSchema`, `hlAccountStateSchema`, `hlSnapshotResponseSchema`, `hlBootstrapResponseSchema` (alias of snapshot), `hlCandleResponseSchema`, `hlAccountResponseSchema`, `hlOpenOrdersResponseSchema`, `hlEventLogResponseSchema`, `hlOrderRequestSchema`.

## Test plan
- `npm run test:ui` (or whatever script the frontend uses — check `package.json`) — must pass.
- `frontend/schemas/hyperliquid.test.ts` exercises every schema with valid + invalid fixtures (mirror `frontend/api/client.test.ts` style).
- `frontend/stores/hyperliquid.test.ts` and `frontend/components/hyperliquid/TradingViewTerminalChart.test.tsx` — must continue to pass without modification (types stay assignment-compatible).
- Manual smoke: with the dev server running and the backend up, open the HL terminal. Verify:
  - Bootstrap loads (no console error mentioning "shape mismatch").
  - Candle stream loads.
  - SSE updates (snapshot stream) tick.
  - Submitting a paper order works.
- Grep gate: `grep -nE "as HL[A-Z][A-Za-z]*Response|as Promise<T>" frontend/api/hyperliquid.ts` returns empty.

## Do not touch
- Backend (`src/`) — out of scope. The audit dependency note on backend type tightening is informational; do not modify backend code in this PR.
- Other frontend schemas (`frontend/schemas/*.ts` excluding the new file) — leave as-is.
- `frontend/api/client.ts` — already correct (`apiGet`/`apiPost`/`parseOrThrow`). Do not rewrite.
- Component-level rendering logic — schema validation is the boundary, not a UI change.

## Pre-conditions / notes
- Zod is already a runtime dependency (verified: `frontend/api/client.ts`, every existing schema file imports it).
- Existing pattern observed in `trade.ts`: lowercase camelCase schema names, derived type with capitalized PascalCase name via `z.infer`. Mirror that.
- For the SSE listener: schema validation failures should NOT crash the stream — `EventSource` does not auto-reconnect on listener exceptions. Catch and log; the next snapshot tick will retry.
- The `HLOrderRequest` is the only outbound (client → server) shape; validating it on the way out is optional but cheap and catches frontend typos early. Recommended.
- `HLTerminalHint` is a discriminated union on `kind` (`'fills_on_other_symbols' | 'stale_signal' | 'stale_features'`). Use `z.discriminatedUnion('kind', [hint1Schema, hint2Schema, hint3Schema])` — it produces better error messages than a plain union.
- Single atomic commit — title: `feat(frontend): add Zod schemas for HL API; validate at boundary; drop raw casts`. Reference issue #2 and note the soft dependency on backend issue #1.
