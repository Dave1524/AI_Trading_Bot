# Brief: A4 — Net metrics on dashboard + EOD (no unlabeled gross)
**Spec:** Notion story 254 (Feature "Net-Edge Reset" Phase A) · **Date:** 2026-07-23
**Track:** HL (frontend-touching) — gate is `make test-hl` + `make typecheck` + `npm run test:ui`
**Slug:** hl-a4-dashboard-eod-net
**Isolation:** branch (off master — A1+A2+A3 are all merged; A4 is independent of A3)

## Goal (1–3 sentences)
The daily surfaces Dave actually reads — the EOD Daily-Analysis card and the Strategy
Leaderboard — still show **gross** R with no label, the same lie A1–A3 fixed at the
accounting/allocation layer. A4 makes those surfaces lead with **net-of-fee** truth
(net PnL, net avg R, net sharpe, per-strategy fee-in-R) sourced from A2's journal net
columns, and never presents an unlabeled gross number where a net one exists. This
closes Phase A (honest gauges — measured, acted on, AND visible) and unpauses the
keystone lever `htf-strategy-quality-lift`.

**Out of scope:** converting the scorecard's per-trade Equity/Sharpe/MaxDD *series*
to net (net_realized_R is NULL for the entire pre-backfill historical book and the
VPS backfill is a post-merge op — net-ifying the series would blank the panel and
regress the read until backfill runs). Instead the scorecard keeps its gross R series
**explicitly labeled "gross"** and gains a per-strategy **Fee-R** drag column. Live
unrealized position PnL (PositionHero/CommandCenter — mark-to-market, not realized)
is not a net/gross-realized concern and is left as-is; noted in the walkthrough.

## Scope decision (the one real ambiguity, resolved)
Net is the **headline** wherever a single honest net number exists: EOD net PnL (already),
EOD net **Avg R** + net **Sharpe**, per-strategy **Fee-R**. Gross stays only where the
metric needs the per-trade-ordered series (scorecard Equity/Sharpe/MaxDD) and is then
**labeled "gross"**. Fail-safe everywhere: a row/day with NULL net (pre-backfill, shadow
rows) shows the gross value with an explicit **"net n/a"** marker — never a silent
gross-as-net. This is the non-regressive reading; do not net-ify the historical series.

## Terminal walkthrough (AC #1 checklist — every P&L number)
| Surface | Number(s) | Current | A4 action |
|---|---|---|---|
| TerminalHeader "Day P&L" pill | netPnlUsd | already NET | OK — leave (net is the honest default) |
| FooterStatusBar Day P&L | netPnlUsd | already NET | OK — leave |
| DailyPerformanceModal | net/gross/fees/funding | already net+gross+fee labeled (schema) | OK — leave |
| **DailyAnalysisCard (EOD)** | Net PnL, Avg R, Sharpe, Fees | Net PnL ✓, Fees ✓, **Avg R + Sharpe = unlabeled GROSS** | **FIX**: net Avg R + net Sharpe headline; gross labeled; fee drag |
| **StrategyLeaderboardPanel** | Equity_R, Return%, Sharpe, R:R | **all unlabeled GROSS** | **FIX**: label gross; add per-strategy **Fee-R** column |
| RiskContributionPanel | var_usd, risk% | risk metric, not P&L | OK — leave |
| PositionHero/CommandCenter | unrealizedPnlUsd | mark-to-market (not realized net/gross) | OK — leave (noted) |
| `/hl/journal/summary` endpoint | avg_realized_R | GROSS but **no frontend consumer** | out of scope (not on terminal) |

## Acceptance criteria (verbatim — Notion 254)
- [ ] Every P&L number on the terminal is either net or explicitly labeled gross (walkthrough checklist of all cards).
- [ ] EOD card leads with net and shows the fee total.
- [ ] `make typecheck` + `npm run test:ui` green (frontend-touching gate).
- [ ] (project gate) `make test-hl` green — backend net columns/service changes.
- [ ] Scope add from Notion "Scope": dashboard cards + `/api/hl/daily-analysis` show **per-strategy fee-in-R**; anywhere gross remains visible it is labeled "gross".
- [ ] Fail-safe: NULL-net rows/days render gross + "net n/a", never silent gross-as-net.

## Verification checklist (for human + /review)
- Backend net columns: `test_hl` — journal_repo `get_scorecard_rows` returns `avg_net_realized_R` (None when a group has no net rows); daily_analysis net R block computes from `net_realized_R`.
- None-preservation: a mixed group (some net, some NULL) count-weights only the non-null net rows; an all-NULL group → net field is None (NOT coalesced to 0.0). Parametrized test across {all-net, mixed, all-null}.
- Frontend: DailyAnalysisCard test asserts net Avg R headline + "gross" label present + "net n/a" fallback; StrategyLeaderboardPanel test asserts Fee-R column header + a gross label + "n/a" cell when net null.
- Track boundary: all edits under `src/dashboard_api/` (HL, `domain`-free) + `frontend/` — no `contracts` import, no `venues.hyperliquid` in frontend.

## Files to modify
- `src/storage/journal_repo.py` — `get_scorecard_rows`: additive `AVG(net_realized_R) AS avg_net_realized_R` (NULL-safe). Update docstring (mirror the A3 note already on `get_expectancy_by_setup`).
- `src/dashboard_api/models/hl_journal_models.py` — `ScorecardRow`: add `avg_net_realized_R: float | None = None` (None-preserving parity field).
- `src/dashboard_api/services/hl/scorecard_service.py` — `_row_model`: pass `avg_net_realized_R` through **without** `_as_float` coalesce (keep None). Fee-in-R is derived in the panel from gross − net.
- `src/dashboard_api/models/hl_daily_analysis_models.py` — additive optional fields on `HLDailyAnalysisResponse`: `rMultipleNet: RMultipleDistribution | None = None`, `sharpeNet: float | None = None`, `feeDragR: float | None = None` (defaults keep frozen snapshots valid).
- `src/dashboard_api/services/hl/daily_analysis.py` — `compute_daily_analysis`: build net R series from rows' `net_realized_R` (skip NULL); set `rMultipleNet`/`sharpeNet` (None when <1/<2 net rows); `feeDragR = mean(gross) − mean(net)` over rows with both (None when none).
- `frontend/schemas/hyperliquid.ts` — `hlScorecardRowSchema`: add `avg_net_realized_R: z.number().nullish()`. `hlDailyAnalysisResponseSchema`: add `rMultipleNet` (nullish object), `sharpeNet: z.number().nullish()`, `feeDragR: z.number().nullish()`.
- `frontend/components/hyperliquid/DailyAnalysisCard.tsx` — headline "Net Avg R" from `rMultipleNet.avg`; net Sharpe from `sharpeNet`; show gross Avg R as a muted sub-label tagged "gross"; add fee drag (R). NULL-net → gross value + "net n/a".
- `frontend/components/hyperliquid/StrategyLeaderboardPanel.tsx` — aggregate net avg R count-weighted (non-null rows only); add **Fee R** column = grossAvgR − netAvgR (cell "n/a" when net null); tag the gross R columns (Equity/Return%/Sharpe) as gross via a header note.

## Files to create
- (tests only — co-located frontend, parallel-tree backend)
  - `tests/unit/dashboard_api/services/hl/` — extend existing scorecard_service / daily_analysis tests (or add net-specific test modules if none cover these paths).
  - `frontend/components/hyperliquid/DailyAnalysisCard.test.tsx` + `StrategyLeaderboardPanel.test.tsx` — extend.

## Files to delete
- none

## New interfaces
- `ScorecardRow.avg_net_realized_R: float | None`
- `HLDailyAnalysisResponse.rMultipleNet / sharpeNet / feeDragR` (all optional, default None)
- `get_scorecard_rows` gains `avg_net_realized_R` in its returned dicts.

## Test plan
1. `journal_repo.get_scorecard_rows` — parametrized over a fixture journal with {all-net, mixed net/NULL, all-NULL} setup groups → `avg_net_realized_R` is the correct AVG over non-null rows, None when the group has zero net rows. Gross `avg_realized_R` unchanged.
2. `scorecard_service._row_model` / `get_scorecard` — None flows through un-coalesced; a fully-empty/db-None path still returns the empty ScorecardResponse.
3. `daily_analysis.compute_daily_analysis` — net R block: net avg/sharpe from net rows only; `feeDragR = mean(gross) − mean(net)`; all-NULL day → net fields None while gross rMultiple + money summary still compute (fail-safe).
4. Frontend DailyAnalysisCard — net headline present; gross sub-label tagged "gross"; NULL-net fixture → "net n/a" + no silent gross-as-net; existing loading/error/empty/dash tests stay green.
5. Frontend StrategyLeaderboardPanel — Fee-R column header + a per-row Fee-R value; "n/a" cell when `avg_net_realized_R` null; gross columns carry a "gross" tag; existing sort/regime/aggregation tests stay green.

## Do not touch
- Executor write-path / journal insert schema (A2 already writes the net columns).
- `get_expectancy_by_setup` (A3 already added `avg_net_realized_R` there; the `/hl/journal/summary` surface is not on the terminal).
- Promotion-metrics path (`backtest.run_metrics`) — run-scoped, separate concern.
- The DailyPerformanceModal / performance service (already net+gross+fee labeled).

## Pre-conditions / notes
- **Deploy (post-merge, not this PR):** dashboard_api runs in Docker with **no source mount** → the image must be rebuilt (`docker compose build dashboard_api && up -d`) on the VPS; engine image untouched. (memory `project_hl_candle_pipeline_and_docker_deploy`.)
- **Post-merge OPS (carried from A2):** `python scripts/backfill_hl_journal_net.py --db data/hl_trading.db --yes` on the VPS restates historical rows so net is non-NULL. Until it runs, the terminal correctly shows "net n/a" for historical rows (this is the fail-safe working, not a bug).
- Frozen EOD snapshots stored pre-A4 must still validate → all new daily-analysis fields are optional with `None` defaults (Pydantic) / `.nullish()` (zod).
- `analyze_hl_daily.py` is the sole snapshot writer and calls `compute_daily_analysis` — changing that one function covers the API recompute, the systemd-timer snapshot, and the CSV upsert. No second path.
