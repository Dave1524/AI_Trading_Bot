# Brief: M3.3 — Per-strategy risk-contribution view + LIQ DIST gauge
**Track:** Hyperliquid  **Date:** 2026-06-15  **Type:** North Star M3 — observability (the reader)
**Epic:** [M3](https://app.notion.com/p/37b8d7681ede816fa55ee7db45296de2) · story [M3.3](https://app.notion.com/p/37b8d7681ede81888396e78ee6cd16ab) · plan: [`README.md`](README.md)
**Depends on:** m3-0 (merged). **Parallel-safe with m3-1 and the m3-4/m3-2 track** (disjoint files — dashboard backend + frontend only).

## Why
> *As the operator, I want a per-strategy risk-contribution view (weight / vol / risk% / VaR$ / concentration + stop-proximity), so that I can see where portfolio risk actually sits.* — M3.3

Once capital is split across strategies (m3-1/m3-4) and bounded by family/concurrency limits (m3-2), the operator needs to **see** the resulting risk shape — not just per-trade rows. This adopts FinceptTerminal's `RiskManagementView` Risk-Contribution table (Vision §12, §9 M3 row): per-strategy weight / volatility / risk% / VaR$ / concentration, plus a `LIQ DIST` stop-proximity gauge showing how close open positions sit to their stop/liquidation. It makes "no silent same-bet concentration" visible.

## What (the task)
Mirror the existing M2 scorecard endpoint + panel end-to-end. Backend (Pydantic + service + route), then frontend (Zod + fetcher + hook + panel + mount).

### Backend
1. **Response model** — add to `src/dashboard_api/models/hl_journal_models.py` (Pydantic, like `ScorecardRow`/`ScorecardResponse`):
   - `RiskContributionRow`: `setup_id`, `family`, `weight` (from allocator), `volatility_R` (stddev of recent realized_R for the setup), `risk_pct` (avg risk per trade), `var_usd` (Value-at-Risk estimate — see fork), `concentration_pct` (this setup's share of total open notional), `liq_dist_pct` (min stop-proximity across its open positions: `abs(mark − stop)/mark`, smaller = closer to stop).
   - `RiskContributionResponse`: `rows`, `portfolio_var_usd`, `total_open_notional_usd`, `as_of_ts`, `variant`.
2. **Service** — new `src/dashboard_api/services/hl/risk_contribution_service.py`:
   `get_risk_contribution(db, ops, since_ts=None, variant="live") -> RiskContributionResponse`
   - Read open positions via `dashboard_api/services/hl/positions.py::load_all_open_positions(ops)` (reads `hl:executor:positions`).
   - Read the allocation config via `redis_ops.string_get(hl_allocator_config())` → `AllocationConfig.from_json(...)` for `weight_for`/`family_for` (fail-safe to floor).
   - Read per-setup metrics from `journal_repo` (`get_expectancy_by_setup` / `get_scorecard_rows`) for vol + risk%.
   - Compute concentration + LIQ DIST from open positions; assemble rows. **Fail-safe: `db is None` or any error → empty response, HTTP 200** (match `scorecard_service._empty`).
3. **Route** — add to `src/dashboard_api/routes/hyperliquid.py` beside `/hl/scorecard` (`:250`):
   ```python
   @router.get("/hl/risk-contribution", response_model=RiskContributionResponse)
   def get_hl_risk_contribution(
       since_ts: int | None = Query(default=None, ge=0),
       variant: str = Query(default="live", pattern=r"^(live|shadow_trail|all)$"),
   ) -> RiskContributionResponse:
       return risk_contribution_service.get_risk_contribution(
           fills.get_hl_db(), get_redis_ops(), since_ts, variant)
   ```

### Frontend
4. **Zod schema** — `frontend/schemas/hyperliquid.ts`: `hlRiskContributionRowSchema` + `hlRiskContributionResponseSchema` + inferred types (mirror the scorecard schemas at `:503`).
5. **API fetcher** — `frontend/api/hyperliquid.ts`: `getHLRiskContribution(sinceTs?) = apiGet('/hl/risk-contribution'..., hlRiskContributionResponseSchema)` (mirror `getHLScorecard` `:88`).
6. **Hook** — `frontend/hooks/useHLRiskContribution.ts`: `useFetch(fetcher, 30_000)` (mirror `useHLScorecard.ts`).
7. **Component** — `frontend/components/hyperliquid/RiskContributionPanel.tsx`: a `Card` + semantic `<table>` (weight / vol / risk% / VaR$ / concentration columns) + a `LIQ DIST` gauge per row (a small bar; closer-to-stop = more danger-colored, using the existing `--color-danger/success` CSS vars). Smart/dumb split: panel takes `{data, loading, error}` props; no fetching inside the dumb table. Mirror `StrategyLeaderboardPanel.tsx`.
8. **Mount** — in `frontend/views/HyperliquidTerminalView.tsx`, surface it where the leaderboard/scorecard lives (right rail when flat, or a dock tab). Match the existing composition; don't restructure the view.

## Where (integration points — verified)
- **Backend route/model/service pattern:** `src/dashboard_api/routes/hyperliquid.py:250` (scorecard), `src/dashboard_api/models/hl_journal_models.py` (`ScorecardRow`/`Response`), `src/dashboard_api/services/hl/scorecard_service.py` (`get_scorecard`, `_empty`, fail-safe HTTP 200).
- **Open positions read:** `src/dashboard_api/services/hl/positions.py::load_all_open_positions(ops)` → `{symbol: {side, size, entryPrice, markPrice, stopPx, liqPx, marginUsedUsd, leverage, ...}}`. LIQ DIST = stop/liq proximity from these fields.
- **Metrics (vol/risk%):** `src/storage/journal_repo.py` — `get_expectancy_by_setup(db, ...)`, `get_trade_series_by_setup_regime(db, ...)` (ordered realized_R series → stddev for `volatility_R`). DB via `fills.get_hl_db()` in the route.
- **Allocation config:** `hl_allocator_config()` + `AllocationConfig.from_json` (m3-0).
- **Frontend patterns:** `frontend/hooks/useHLScorecard.ts` + `frontend/hooks/useFetch.ts` (30 s poll), `frontend/api/hyperliquid.ts:88`, `frontend/api/client.ts` (`apiGet` + Zod), `frontend/schemas/hyperliquid.ts:503`, `frontend/components/hyperliquid/StrategyLeaderboardPanel.tsx`, `frontend/views/HyperliquidTerminalView.tsx`. UI primitives: custom `Card`/`CardHeader`/`CardContent` in `frontend/components/ui/` + Tailwind CSS vars (not shadcn).

## Design fork (implementer picks — recommend `simple-var`)
**VaR$ estimate:** full historical/parametric VaR is overkill for M3.
- **`simple-var`** (recommended): `var_usd ≈ open_notional × volatility_R × risk_pct` (or position R × capital), a transparent per-strategy risk proxy. Label it clearly as an estimate. Deterministic, no new deps.
- **`parametric-var`**: 95% parametric VaR from the realized_R distribution. More "correct," more code, more failure surface. Defer unless trivial.
Keep the column; the formula is the choice. Document whichever in the model docstring.

## Tests (TDD)
- Backend `tests/unit/test_hl_risk_contribution_service.py`: empty DB → empty response (HTTP-200-safe); seeded positions + journal + allocator key → rows with expected weight/family/concentration; LIQ DIST computed from stop proximity; no allocator key → floor weights (1.0). Mirror `test_hl_scorecard_service` if it exists.
- Backend route smoke test (mirror the scorecard route test) — 200 + shape.
- Frontend co-located `RiskContributionPanel.test.tsx`: renders rows from fixture props; LIQ DIST gauge reflects proximity (test behavior/conditional classes, not static styling); empty/loading/error states. Run via `npm run test:ui`.
- Gate: `make test-hl` + `make lint` (backend) **and** `npm run test:ui` (frontend — Phase 3 must run this explicitly; deferred frontend tests have slipped before).

## Caveats
- **Read-only view** — it must never mutate trading state or call the executor. Pure observability.
- If `setup_id` isn't on the open-position record (see m3-2 caveat), `concentration`/`liq_dist` per *strategy* may need the trade_id→setup_id join or the executor-side field add. Flag it; degrade to per-symbol if the field is missing rather than fabricate.
- Fail-safe like the scorecard: any backend error → empty rows, 200, so the terminal never white-screens.

## Out of scope / don't
- No allocation/sizing/risk-gate logic (m3-1/m3-4/m3-2). This brief only *reads and displays*.
- Don't restructure `HyperliquidTerminalView` — slot the panel into the existing layout.
- No new charting library — use the existing primitives + CSS vars.

## Ops
Backend is a Docker container with **no source mount** — after merge, `docker compose build dashboard_api && up -d` (or rsync the frontend per the VPS deploy note) or the endpoint serves the stale image. Frontend rebuild for the new panel.
