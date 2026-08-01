# Diagnosis: Docker `dashboard-build` fails — `tsc -b` type errors in 3 co-located hook tests
**Track:** Frontend / Build (Hyperliquid terminal hooks)  **Date:** 2026-05-30
**Reported symptom:** Docker image build fails at `RUN npm run build` (Dockerfile:10) with three TypeScript errors in `frontend/hooks/*.test.ts`, breaking every agent image (all services share the single image's `dashboard-build` stage).

## Reproduction
From repo root (node_modules present):
```bash
npx tsc -b --force
```
Output (exactly 3 errors, nothing else):
```
frontend/hooks/useFundingCountdown.test.ts(31,39): error TS2304: Cannot find name 'global'.
frontend/hooks/useHLCandles.test.ts(57,26): error TS2322: Type '"1m"' is not assignable to type '"5m"'.
frontend/hooks/useOrderTicket.test.ts(46,9): error TS2322: Type 'Promise<void>' is not assignable to type 'Promise<undefined>'.
  Type 'void' is not assignable to type 'undefined'.
```
`npm run build` runs `tsc -b && vite build`; `tsc -b` exits 2 → Docker `RUN npm run build` fails before `vite build`.

## Root cause
Two layers:

**1. Why it only fails in Docker (not locally).** The build's `tsc -b` step is the *only* place full type-checking runs. `npm run test:ui` = `vitest run`, which transpiles via esbuild and **does not type-check** (no `typecheck` block enabled in `vite.config.ts`). There is no `typecheck` npm script and no Makefile target that runs `tsc`. So when commit `4d2d50f` ("decompose HyperliquidTerminalView", Audit #8) added these hook tests, the type errors passed `vitest run` locally and only surfaced in the Docker `dashboard-build` stage. `tsconfig.app.json` has `"include": ["frontend/**/*"]` with **no test exclude**, so every `*.test.ts(x)` is type-checked by the build — by design here (48 other test files type-check cleanly; this is the project convention, keep it).

**2. The three test files have genuine type errors** under `tsconfig.app.json` (strict; `types: ["vite/client"]` only — no `node`):

- **`useFundingCountdown.test.ts:31`** — `vi.spyOn(global, 'clearInterval')`. `global` is a Node global; the app tsconfig pulls only `vite/client` types (not `@types/node`), so `global` is undefined. This is the only test file in the repo using bare `global` (all others avoid it).
- **`useHLCandles.test.ts:46-58`** — `renderHook` is seeded with `initialProps: { s: 'BTC', t: '5m' as const }`. The `as const` pins the inferred `Props['t']` generic to the literal `'5m'`, so `rerender({ s: 'ETH', t: '1m' })` on line 57 is rejected even though the callback param is annotated with the full union. The hook's real type is `HLTimeframe` = `'1m' | '5m' | '15m' | '1h'`.
- **`useOrderTicket.test.ts:42-49`** — `const refresh = vi.fn(async () => undefined)` infers `Mock<() => Promise<undefined>>` (an async fn returning `undefined` yields `Promise<undefined>`, not `Promise<void>`). Line 44-48 then calls `refresh.mockImplementation(() => new Promise<void>(...))`, and `Promise<void>` is not assignable to the mock's `Promise<undefined>`. The hook's contract is `refreshSnapshot: () => Promise<void>`, so the mock should be `Promise<void>`.

## Data flow trace
```
commit 4d2d50f adds hooks + co-located tests
  → npm run test:ui (vitest, esbuild transpile)   → PASS (no type-check)  ← errors hidden here
  → Docker dashboard-build: npm run build
       → tsc -b over tsconfig.app.json include "frontend/**/*"  → type-checks *.test.ts
           → useFundingCountdown.test.ts:31  global undefined          (BROKEN)
           → useHLCandles.test.ts:57          'as const' pins t='5m'    (BROKEN)
           → useOrderTicket.test.ts:46         Promise<void> vs <undefined> (BROKEN)
       → tsc exits 2  → vite build never runs  → RUN npm run build fails (exit 2)
```

## Affected files
- `frontend/hooks/useFundingCountdown.test.ts:31` — replace `global` with `globalThis` (defined by the DOM lib; `globalThis.clearInterval` exists; identical behavior under jsdom).
- `frontend/hooks/useHLCandles.test.ts:5,48-51` — drop the `as const`; type both sites to `HLTimeframe` so `Props['t']` is the full union.
- `frontend/hooks/useOrderTicket.test.ts:30,42` — make the `refreshSnapshot` mock return `Promise<void>`, not `Promise<undefined>`.
- (Context only — do **not** change) `tsconfig.app.json` includes tests intentionally; `package.json` build = `tsc -b && vite build`; `Dockerfile:10` runs it.

## Suggested fix
Behavior-preserving; verify each with `npx tsc -b` after.

**1. `useFundingCountdown.test.ts:31`**
```ts
const clearIntervalSpy = vi.spyOn(globalThis, 'clearInterval')   // was: global
```

**2. `useHLCandles.test.ts`** — add `HLTimeframe` to the existing type import (line 5) and replace `as const` with the union type:
```ts
import type { HLCandle, HLCandleResponse, HLTimeframe } from '../schemas/hyperliquid'
...
const { rerender, result } = renderHook(
  ({ s, t }: { s: string; t: HLTimeframe }) => useHLCandles(s, t),
  { initialProps: { s: 'BTC', t: '5m' } as { s: string; t: HLTimeframe } },
)
```
The `as { s: string; t: HLTimeframe }` is what fixes it — it stops `as const` from narrowing `Props['t']` to `'5m'`. Using `HLTimeframe` also removes the duplicated inline union and matches the hook's actual signature.

**3. `useOrderTicket.test.ts`** — change both `async () => undefined` to `async () => {}` (an empty async body infers `Promise<void>`, matching `refreshSnapshot: () => Promise<void>`):
```ts
function _renderHook(refreshSnapshot = vi.fn(async () => {})) {   // line 30
...
const refresh = vi.fn(async () => {})                            // line 42
```
After this, `refresh.mockImplementation(() => new Promise<void>(...))` type-checks (mock is now `() => Promise<void>`). Alternative if you prefer keeping `undefined`: type the mock explicitly with `vi.fn<() => Promise<void>>(async () => undefined)`.

## Regression test
These *are* the tests, so the regression guard is the build gate, not a new test:
- `npx tsc -b` exits 0 (the canonical reproduction; currently exits 2).
- `npm run build` completes through `vite build`.
- `npm run test:ui` still green — behavior of all three suites unchanged (`useHLCandles` refetch-on-timeframe-change still asserts `'1m'`; `useOrderTicket` still awaits `refreshSnapshot`; `useFundingCountdown` still spies on `clearInterval`).

## Related concerns (→ DOC-010 Snag List)
- **Process gap — type errors in tests escape until the Docker build.** `vitest run` doesn't type-check and nothing else runs `tsc` locally or pre-merge. Recommend adding `"typecheck": "tsc -b"` to `package.json` scripts and wiring it into `make lint` (and the pre-merge gate / `/finish`) so test-file type errors are caught before they reach the image build. This is the systemic fix; the three edits above are the immediate one.
- The audit memory note "deferred frontend tests need gate verification" (`project_dynamic_workflow_behavior.md`) is exactly this failure mode — co-located tests written without a `tsc` gate.
- Decision recorded: we fix the 3 files rather than excluding tests from `tsconfig.app.json`. Excluding would silently drop type-checking for all 48 currently-passing test files and contradict the established convention.
