# Brief: Unified Agents Phase 6 — Single executor venue routing
**Spec:** N/A (Unified-Agents-Roadmap.md §6 step 6)  **Date:** 2026-03-22
**Track:** Unified (Polymarket + HL touch; `make test` primary, `make test-hl` for HL regressions)
**Slug:** unified-agents-phase-6-single-executor-venue-routing

## Goal (1–3 sentences)
Implement roadmap item **6 — Single executor with venue routing:** the Polymarket `ExecutorAgent` consults `config.trading.venues`, routes Polymarket order placement through a neutral `VenueExecutionRouter` + `PolymarketExecutionAdapter` (wrapping existing `ClobAdapter`), and optionally runs `HLExecutorAgent.run_cycle()` in the same agent tick when `hyperliquid` is enabled and a delegate is wired. Full merge of HL OMS into one class is explicitly out of scope; delegation preserves existing HL behavior.

## Acceptance criteria
1. **`VenueExecutionRouter`:** Given `enabled_venues` (normalized lowercase) and per-venue `ExecutionAdapter` registrations, `submit(UnifiedOrder)` returns `OrderResult` with `reject_reason="venue_disabled"` if `order.venue` is not enabled, and `reject_reason="no_adapter"` if enabled but no adapter registered; otherwise delegates to the venue adapter.
2. **`PolymarketExecutionAdapter`:** Wraps `ClobAdapter`; `submit_order(UnifiedOrder)` maps `symbol`→`market_id`, `order_type`→`order_intent` string, calls `place_order`; maps `PlaceResult` ↔ `OrderResult` (success → filled + size; failure → reject_reason from error_message or `"place_failed"`).
3. **`ExecutorAgent`:** Uses the router + poly adapter for `_place_with_retry` when `polymarket` ∈ `trading.venues`. When `polymarket` ∉ `trading.venues`, skips the Polymarket market loop (lifecycle, risk portfolio, fusion, per-market processing, paper settle) — except global **data staleness** check remains at top of cycle for shared `system:data_stale`.
4. **Dual venue:** When both `polymarket` and `hyperliquid` are in `trading.venues` and `lifecycle` blocks Polymarket, still run the HL delegate cycle if provided (HL not gated on Poly lifecycle).
5. **HL delegate:** Optional `hl_executor: HLExecutorAgent | None` on `ExecutorAgent`; when `hyperliquid` ∈ venues and `hl_executor` is set, call `hl_executor.run_cycle()` after the Polymarket section (when poly disabled or after poly loop completes). If `hyperliquid` ∈ venues but `hl_executor` is None, do not fail (no-op for HL leg).

## Verification checklist (for human + /review)
- [ ] AC1: `tests/unit/test_venue_execution_router.py`
- [ ] AC2: `tests/unit/test_poly_execution_adapter.py`
- [ ] AC3–5: `tests/unit/test_executor_agent_venue_routing.py` (fakeredis / mocks as needed)

## Files to modify
- `src/agents/executor_agent.py`
- `src/adapters/__init__.py` (exports)

## Files to create
- `src/adapters/venue_router.py`
- `src/executor/poly_execution_adapter.py`
- `tests/unit/test_venue_execution_router.py`
- `tests/unit/test_poly_execution_adapter.py`
- `tests/unit/test_executor_agent_venue_routing.py`

## Files to delete (if any)
- None

## New interfaces
- `VenueExecutionRouter(enabled_venues: list[str]).register(venue: str, adapter: ExecutionAdapter) -> None` and `.submit(order: UnifiedOrder) -> OrderResult`
- `PolymarketExecutionAdapter(clob: ClobAdapter)` — implements `ExecutionAdapter`

## Test plan
- Router: disabled venue, missing adapter, successful delegate (mock adapter)
- Poly adapter: success/failure from mock ClobAdapter; wrong venue on order
- ExecutorAgent: config with only `hyperliquid` → no `risk:portfolio` requirement for cycle (skip poly); with `polymarket` → existing behavior; dual venue + lifecycle fail mock → HL delegate `run_cycle` called (mock)

## Do not touch
- `HLExecutorAgent` internals; `run_hl.py` wiring optional (not required for AC)
- Polymarket TA/Risk agents

## Pre-conditions / notes
- `adapters/` must not import `contracts` or `venues.hyperliquid` (existing unit test).

---

## /ship session progress (ephemeral — replaced by session record at end)

| Step | Status | Evidence |
|------|--------|----------|
| Phase 1 plan | done | `.claude/briefs/unified-agents-phase-6-single-executor-venue-routing.md` |
| Gate 1 lint | pending | |
| Phase 2 implement | pending | |
| Gate 2 tests | pending | |
| Gate 2.5 /review | pending | |
| Phase 3 finish | pending | |
| Gate 3 lint | pending | |
