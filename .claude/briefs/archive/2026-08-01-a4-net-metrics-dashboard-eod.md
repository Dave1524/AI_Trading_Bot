# Last /ship session

**Feature:** A4 — Net metrics on dashboard + EOD (no unlabeled gross)
**Date:** 2026-07-23
**Argument:** `/ship A4`
**Brief (archived):** `.claude/briefs/Hyperliquid/briefs/Archive/2026-07-23-hl-a4-dashboard-eod-net.md`
**Branch:** `hl-a4-dashboard-eod-net` (off master; independent of A3). NOT committed — awaiting review.

## Gates
- Gate 1 lint: PASS — `make lint` (ruff clean)
- Gate 2 tests: PASS
  - `make test-hl` → 4473 passed, 1 skipped
  - `make test` (cross-track) → 4589 passed, 1 skipped
  - `npm run test:ui` → 509 passed (68 files)
  - `make typecheck` → clean
- Gate 2.5 /review: **PASS WITH WARNINGS** (all 6 AC PASS; warning = bundled baseline fixes)
- Gate 3 lint: PASS — `make lint` clean

## Review warnings
1. Branch bundles a **baseline repair** (per Dave): fixed 10 pre-existing frontend failures (client auth-header test drift; App auth-gate test seeding; TradeHistoryPanel `toLocaleString` locale bug) + a vitest worktree-exclude in `vite.config.ts`. Legit root-cause fixes, but the PR spans two concerns → DOC-010 #66.
2. Note: EOD CSV export not extended with net columns (brief scoped to card/API only).
3. Note: `App.tsx` has a pre-existing conditional-hook smell (`if (!token) return` before `useState`) — untouched, out of scope.

## Deliverables
- Files modified (A4 feature — 8): `src/storage/journal_repo.py`, `src/dashboard_api/models/hl_journal_models.py`, `src/dashboard_api/services/hl/scorecard_service.py`, `src/dashboard_api/models/hl_daily_analysis_models.py`, `src/dashboard_api/services/hl/daily_analysis.py`, `frontend/schemas/hyperliquid.ts`, `frontend/components/hyperliquid/DailyAnalysisCard.tsx`, `frontend/components/hyperliquid/StrategyLeaderboardPanel.tsx`
- Files modified (baseline repair — 4): `frontend/api/client.test.ts`, `frontend/App.test.tsx`, `frontend/components/command/TradeHistoryPanel.tsx`, `vite.config.ts`
- Tests modified (A4): `tests/unit/test_hl_journal_repo.py`, `tests/unit/test_hl_scorecard_service.py`, `tests/unit/test_hl_daily_analysis.py`, `frontend/components/hyperliquid/DailyAnalysisCard.test.tsx`, `frontend/components/hyperliquid/StrategyLeaderboardPanel.test.tsx`
- Files created: none (tests extended in place)
- Files deleted: none

## Docs
- DOC-004: appended (A4 session entry)
- DOC-009: appended (4 lessons — net-headline scoping, NULL-through-every-layer, same-red-opposite-fix, worktree glob pollution)
- DOC-010: appended (#66 — baseline red cluster, RESOLVED)
- memory/interfaces.md: updated + synced to auto-memory

## Post-merge (NOT this PR)
- OPS (carried from A2): `python scripts/backfill_hl_journal_net.py --db data/hl_trading.db --yes` on the VPS so historical rows carry net (until then surfaces show "net n/a" — fail-safe working).
- Deploy: rebuild the dashboard_api Docker image (no source mount); engine image untouched.
- Closes Phase A → unpauses keystone lever `htf-strategy-quality-lift`.
