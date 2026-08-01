# Brief: M3.2 — Portfolio risk first-class (family/correlation heat + concurrency floor)
**Track:** Hyperliquid  **Date:** 2026-06-15  **Type:** North Star M3 — risk enforcement
**Epic:** [M3](https://app.notion.com/p/37b8d7681ede816fa55ee7db45296de2) · story [M3.2](https://app.notion.com/p/37b8d7681ede813fb7edf449e71cd39f) · plan: [`README.md`](README.md)
**Depends on:** m3-0 (merged) **and m3-4 (sequence AFTER it — both edit `hl_risk_agent.py`).**

## Why
> *As the operator, I want portfolio-level risk enforced (total heat, cross-strategy correlation, concurrency floor), so that concurrent strategies can't silently become one big bet.* — M3.2

Running 2+ strategies concurrently (now possible after m3-1/m3-4) creates a new failure mode the Vision calls out as the **big correlation risk** (§10): `hl_trend_continuation` and `hl_breakout` are the *same momentum bet* in a trend — without a family limit, the portfolio can quietly stack both into one oversized directional position even while each passes its own per-position cap. M3.2 makes **correlation (via family tags)** and **concurrency** first-class portfolio constraints, enforced before approval, alongside the existing total-heat and sector-heat gates.

## What (the task)
Extend the existing `PortfolioHeatEngine` (don't build a parallel one) with two new portfolio constraints, and wire them into `HLRiskAgent` beside the current heat checks.

1. **Family / correlation heat** — `src/risk/portfolio_heat.py`:
   - Add `check_family_heat(family_positions_r: dict[str, float], new_trade_r: float, new_family: str, max_family_heat_R: float) -> RiskDecision` — reject if `sum(R for positions in new_family) + new_trade_r > max_family_heat_R`. Same shape as the existing `check_sector_heat` (`:147`).
   - The family of a position/signal comes from the **AllocationConfig.families** map (m3-0) — `family_for(setup_id)`. This is the "correlation via family tags." Build the per-family R map from open positions the same way `compute_heat` builds `sector_heat` (`:116`), but keyed by family instead of sector.
2. **Concurrency floor / min-weight guard** — reject a *new* strategy entering when the portfolio already has `allocator_max_concurrent_strategies` distinct active `setup_id`s open (count distinct `setup_id` across open positions). This guards capital fragmentation from the risk side (the allocator also enforces it from the allocation side in m3-1 — defense in depth). A pure helper (`check_concurrency`) is cleanest.
3. **Wire into `HLRiskAgent`** — in `_process_signal`, after the existing portfolio/sector-heat checks and before approval:
   - read the open-position set (the agent already tracks/reads `hl:executor:positions` for heat), map each to its family via the cached `AllocationConfig` (from m3-4's `_read_allocation()`), compute family-R and distinct-`setup_id` count, call the two new checks.
   - On reject: reason `family_heat` / `concurrency_cap`, `rejects_total` increment (+ named counters), `_write_feedback`, `return`. Mirror the existing heat reject.
4. **Knobs already exist** (m3-0): `allocator_max_family_heat_R` (2.0), `allocator_max_concurrent_strategies` (3), `allocator_family_overrides`. Read via `self._risk_config.get(...)`.

## Where (integration points — verified)
- **Heat engine:** `src/risk/portfolio_heat.py` — `class PortfolioHeatEngine(config: dict)` (`:80`); `compute_heat(positions, risk_per_trade_pct, capital_usd, sector_assignments) -> HeatSnapshot(portfolio_heat_R, sector_heat, per_position_R)` (`:91`); `check_portfolio_heat` (`:129`); `check_sector_heat` (`:147`). Per-position R formula at `:67-77`. **Today it has sector_assignments but no family/correlation** — add families alongside, don't replace sectors. Fail-open on exception (matches `compute_heat`).
- **`RiskDecision`:** the heat engine returns `risk.hl_limits.RiskDecision(approved, reason)` — reuse it (NOT `adapters.types.RiskDecision`; they're distinct — CLAUDE.md pitfall).
- **Open positions:** read from `hl:executor:positions` (key helper `hl_executor_positions()`); each record has `side, size, entryPrice, stopPx, ...` and a `setup_id`/`trade_id` (confirm the field carrying `setup_id` on the open-position record — if absent, derive family from the position's originating signal; see caveat).
- **Allocation config:** reuse `_read_allocation()` added in m3-4 — do **not** add a second reader.
- **Reject pattern + tests to mirror:** `TestNoTradeZoneVeto` / `TestVolatileRegimeVeto` / the m3-4 `TestAllocatorWeighting` in `tests/unit/test_hl_risk_agent.py`; the heat-engine tests in `tests/unit/test_portfolio_heat.py` (or wherever `PortfolioHeatEngine` is currently tested — find it).

## Design fork (implementer picks — recommend `families-alongside-sectors`)
**Family vs sector relationship:**
- **`families-alongside-sectors`** (recommended): families and sectors are independent axes both enforced (sector = asset correlation like BTC/ETH "large_cap"; family = strategy correlation like momentum). A trade must pass both. More constraints, but they catch different concentrations.
- **`families-replace-sectors`**: fold sector into the family concept. Simpler but loses the asset-correlation axis that already exists and works. Don't — keep both.

## Tests (TDD)
- `tests/unit/test_portfolio_heat.py` (extend):
  - `check_family_heat`: two momentum positions summing past `max_family_heat_R` → rejected; a reversion trade with momentum already loaded → approved (different family); empty positions → approved; exception → fail-open approve (match existing).
  - `check_concurrency`: at `max_concurrent` distinct setups → new *distinct* setup rejected; a *same-setup* add (already open) → not blocked by concurrency.
- `tests/unit/test_hl_risk_agent.py::TestPortfolioRiskGate`:
  - With one momentum position open near the family cap, a second momentum signal → no `hl:risk_approved`, `family_heat` feedback. A reversion signal in the same state → approved.
  - Concurrency: 3 distinct setups open → 4th distinct rejected `concurrency_cap`.
  - Floor: no allocator config → families resolve via `DEFAULT_FAMILIES` (momentum/reversion still enforced) — confirm the guard works even when the allocator is disabled (it should: family taxonomy is config, not allocator-state).
- Gate: `make test-hl` + `make lint`.

## Caveats
- **`setup_id` on the open position:** the family check needs to know each open position's strategy. Verify `hl:executor:positions` records carry `setup_id` (or a trade_id that resolves to it). If they don't, that's a small executor-side addition — flag it; do **not** guess the family.
- Fail-open is the house style for the heat engine (a heat-calc error must not block trading). Keep it — but the *active-set gate* (m3-4) is fail-safe-to-floor, not fail-open; don't conflate the two policies.
- Families are config-declared (m3-0). When M1 merges and families move onto the strategy contract, only the `family_for` source changes — the risk math here is unaffected.

## Out of scope / don't
- No allocation/weight computation (m3-1) or sizing multiply (m3-4).
- Don't weaken `check_portfolio_heat` / `check_sector_heat` — add to them.
- No dashboard (m3-3).
- Don't bypass any existing gate (Iron Law #4).

## Ops
Restart `run_hl.py` after merge. Family limits apply whenever positions are open (independent of `allocator_enabled`, since the taxonomy is config). Verify with two concurrent momentum signals in TRENDING — the second should reject `family_heat` once the cap is hit.
