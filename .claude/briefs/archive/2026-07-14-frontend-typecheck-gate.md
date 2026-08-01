# Brief: Frontend TS typecheck gate — close Snag #39
**Date:** 2026-07-14   **Verify:** `make test-hl` + `make lint` + `make typecheck`
**Track:** Tooling / build gate (frontend). Config + docs only — no Python, no trading code.
**Isolation:** branch. **Slug:** frontend-typecheck-gate
**Decision context:** DOC-010 Snag #39 — systemic fix OPEN. Dave's own documented plan: add
`"typecheck": "tsc -b"` and wire it into the gate so frontend test-file type errors are caught
before the Docker `dashboard-build` stage, not at image-build time.

## Why (one paragraph)
`npm run test:ui` (`vitest run`) transpiles via esbuild and does **not** type-check; nothing else
runs `tsc` outside the Docker build (`tsc -b && vite build`). So a `.test.ts` type error passes
every local/pre-merge gate and only fails `npm run build` in Docker, blocking every agent image
(this bit build #24 — three Audit #8 hook tests written blind in worktrees). `tsconfig.app.json`
already type-checks the test files (intentional — keep that); the fix is to run it *earlier* than
Docker by giving it a named script + a make target and wiring it into `/finish` for frontend work.
`tsc -b` is currently green on master (~2.3s), so this is pure gate plumbing with no errors to fix.

## Acceptance criteria (WHAT, not HOW)
1. `npm run typecheck` exists and runs the project references type-check (`tsc -b`) — green on master.
2. `make typecheck` runs it and fails **loudly with an actionable message** if `node_modules` is
   absent (a silent skip re-introduces the exact "it didn't run" bug the snag is about).
3. The frontend typecheck is a gate in `/finish`: it runs whenever a brief touches a frontend file
   (`*.ts` / `*.tsx` / `package.json` / `tsconfig*`), analogous to the existing track-based test
   selection. It is **not** folded into `make lint` (which stays fast, Python-only, and must not
   require `node_modules` — worktrees run it without a frontend install).
4. The gate is discoverable: `CLAUDE.md` `## Testing` documents `make typecheck` as the pre-Docker
   frontend type gate, and `## Verification` notes it as a frontend extra-gate.
5. Snag #39's systemic fix is marked **CLOSED** in DOC-010 with the commit.
6. Track hygiene: `make test-hl` + `make lint` + `make typecheck` green; no Python/trading change.

## Out of scope
- No Python type checker (mypy/pyright) — separate, still-unwired concern.
- No change to `npm run test:ui` / vitest config, no frontend source changes.
- Not making `make typecheck` run on every Python `/finish` (would couple the Python gate to a
  frontend install and break node-less worktrees) — it runs for frontend-touching work only.
