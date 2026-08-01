# Cleanup 05 — Frontend: adopt Zod schemas for API responses

**Spec:** CLAUDE.md frontend rule "Schema-first types" (no prior brief)  **Date:** 2026-05-19  **Effort:** large (refactor)

## Context

CLAUDE.md (frontend section) already locks the rule:

> "**Schema-first types:** when parsing API payloads, define a schema and infer the type.
> The repo doesn't ship Zod yet — if you reach for schema parsing, add Zod (don't hand-roll
> predicates that drift from the Python contracts)."

The working tree implements that rule across the entire `frontend/api` surface. It adds
`zod` as a dependency, creates 13 schema files under `frontend/schemas/`, rewires `apiGet`
/ `apiPost` in `frontend/api/client.ts` to take an optional `ZodType<T>` and validate
responses with `safeParse`, drops the hand-rolled `frontend/types/index.ts` type bag in
favour of inferred types, and cleans up every hook that used `as TypeXxx` casts.

A `frontend/api/client.test.ts` (vitest + mocked fetch) covers happy path and schema
mismatch errors. No production behavior change beyond runtime validation of API shapes.

There is **no prior brief** for this work — discovered solely from working-tree state.

## Acceptance criteria

1. `zod ^4.4.3` added to `package.json` dependencies; `package-lock.json` regenerated to
   match (no extraneous lockfile churn).

2. `frontend/api/client.ts`:
   - `apiGet<T>(endpoint, schema?: ZodType<T>)` and `apiPost<T>(endpoint, body?, schema?)`
     accept an optional schema; when present, response is validated with `safeParse` and
     the resulting `data` (or thrown `Error` with the endpoint + zod error message) is
     returned.
   - All `API.*` methods that have a matching schema pass it through.
   - `withQuery(path, params)` helper used in place of ad-hoc query-string concatenation.

3. `frontend/schemas/` contains the 13 schema modules (`agent-observability.ts`, `bot.ts`,
   `docker.ts`, `health.ts`, `hl-latency.ts`, `latency.ts`, `market-data.ts`, `metrics.ts`,
   `polymarket.ts`, `signal.ts`, `system-logs.ts`, `trade-events.ts`, `trade.ts`). Each
   exports both the schema constant(s) and a `z.infer`-derived type.

4. `frontend/types/index.ts` no longer hand-declares duplicates of any schema-backed type;
   it re-exports inferred types from `frontend/schemas/*`.

5. All hooks in `frontend/hooks/*.ts` drop redundant `as SomeType` casts on the fetcher
   return — `API.*` already returns the schema-inferred type.

6. `frontend/api/client.test.ts` exists and asserts:
   - Successful schema match → parsed payload returned.
   - Schema mismatch → error thrown with endpoint name and zod error in the message.
   - Non-OK response → error thrown with `API error: {status} - ...`.
   - `apiPost` honours `body` JSON serialization and `Content-Type` header.

7. Quality gates:
   - `npm run lint` clean.
   - `npm run test:ui` clean (vitest must include `frontend/api/client.test.ts`).
   - `npm run typecheck` (or `tsc --noEmit` via the existing script) clean — no `as any`,
     no `as unknown as X`.
   - `make test` clean (Python untouched; lockfile changes must not break Python CI).

## Files in scope

**New:**
- `frontend/schemas/agent-observability.ts`
- `frontend/schemas/bot.ts`
- `frontend/schemas/docker.ts`
- `frontend/schemas/health.ts`
- `frontend/schemas/hl-latency.ts`
- `frontend/schemas/latency.ts`
- `frontend/schemas/market-data.ts`
- `frontend/schemas/metrics.ts`
- `frontend/schemas/polymarket.ts`
- `frontend/schemas/signal.ts`
- `frontend/schemas/system-logs.ts`
- `frontend/schemas/trade-events.ts`
- `frontend/schemas/trade.ts`
- `frontend/api/client.test.ts`

**Modified:**
- `package.json`, `package-lock.json` (zod dep)
- `frontend/api/client.ts` (full rewrite of fetch wrappers + API object)
- `frontend/types/index.ts` (gutted to re-exports)
- `frontend/types/hyperliquid.ts` (minor — 5-line addition)
- `frontend/components/PerformanceByMarketTab.tsx`, `SetupPerformanceTab.tsx` (minor)
- `frontend/views/HyperliquidTerminalView.tsx` (minor)
- `frontend/hooks/useBotControl.ts`, `useCurrentSignal.ts`, `useHealth.ts`, `useLatency.ts`,
  `useMarketData.ts`, `useMetrics.ts`, `usePolymarketMarkets.ts`, `useSystemLogs.ts`,
  `useTradeContext.ts`, `useTradeEvents.ts`, `useTradeLogDiagnostics.ts`, `useTrades.ts`

## Leave untouched

- All Python files in the working tree (covered by cleanup-01..04 briefs).
- `CLAUDE.md` and `.claude/commands/*.md` (cleanup-06 brief).
- Schema content: do **not** add new fields beyond what the existing Python API actually
  returns — if a hook complains that the schema doesn't match, the schema is the source of
  truth and the hook caller needs updating, but verify against
  `src/dashboard_api/routes/*` before adding fields.

## Verification before commit

This is a refactor across 25+ frontend files. Before staging:

1. `npm install` (after package.json change).
2. `npm run lint` — must be 0 errors.
3. `npm run test:ui` — all suites green; new `client.test.ts` runs.
4. `npm run typecheck` (or `npx tsc --noEmit`) — 0 errors.
5. Spot-check at runtime: `npm run dev` and load `/`, `/hyperliquid`, `/latency`
   in a browser. Confirm no console errors of the form "API response shape mismatch
   at /api/...". If any appear, the schema is wrong relative to the Python contract —
   fix the schema (or the Python route) at the root cause, do not loosen the schema
   to `z.any()`.

## Tests

```
npm install
npm run lint
npm run test:ui
npm run typecheck         # or: npx tsc --noEmit -p tsconfig.json
make test                 # Python untouched — must remain green
```

## Commit

```
refactor(frontend): adopt Zod schemas for API responses

- Add zod ^4.4.3 dependency.
- frontend/schemas/* (13 modules) own the canonical shape of every dashboard API
  response; types are derived via z.infer.
- frontend/api/client.ts apiGet/apiPost accept an optional ZodType<T> and validate
  responses with safeParse — schema mismatch throws "API response shape mismatch at
  {endpoint}: {zod error}" so contract drift fails loudly instead of silently
  returning unknown shapes.
- frontend/types/index.ts now re-exports inferred types; remove duplicated hand-rolled
  interfaces and the `as TypeXxx` casts in every hook.
- frontend/api/client.test.ts covers parse success, schema mismatch, and non-OK
  responses.

Implements the CLAUDE.md "Schema-first types" rule for the frontend.
```
