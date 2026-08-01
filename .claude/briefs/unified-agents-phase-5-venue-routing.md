# Brief: Unified Agents Phase 5 — Venue Routing
**Spec:** N/A (Unified Agents Roadmap §6 item 6, merged into Phase 5 per progress memory)  **Date:** 2026-05-19

## Context — read this first

The implementation for this brief is **already on disk** as uncommitted/untracked files
(see "Pre-conditions" below). A prior `/ship` session on 2026-03-22 ran the work end-to-end
and recorded `Gate 1 lint PASS`, `Gate 2 tests PASS (1344 passed, 1 skipped; HL 442 passed)`,
and `Gate 2.5 /review PASS`. The session record was archived at
`.claude/briefs/Polymarket/archive/2026-05-19-ship-session-record-phase-6-venue-routing.md`.

What was never done: the **commit**, the **doc updates** (DOC-004 / DOC-009 / interfaces.md
have pending diffs but were never landed), and the **Notion Story** entry.

This brief therefore is a **close-the-loop brief**, not a re-implementation brief:
1. Rename internal "Phase 6" → "Phase 5" everywhere to match progress memory (Phase 4 = HL
   Risk + Executor extraction, shipped in commit `592a050`; this is the next phase).
2. Re-run gates against current master to verify nothing rotted in the 58 days since the
   /ship session.
3. Commit as one atomic Conventional Commit: `feat: Unified Agents Phase 5 — venue routing`.
4. Create the Notion Story entry.
5. Append DOC-004 / DOC-009 / DOC-010 updates and refresh `memory/interfaces.md`.

Until this lands, master is in a half-state where the unified `ExecutionAdapter` protocol
exists (Phase 1) and `HLExecutorAgent` exists (Phase 4), but `ExecutorAgent` has no router
and `trading.venues` is not actually consulted at order-placement time — blocking every
HL story that wants venue-routed signals.

## Acceptance criteria

A1. `VenueExecutionRouter` exists in `src/adapters/venue_router.py` and is re-exported from
    `src/adapters/__init__.py` (`__all__` includes `"VenueExecutionRouter"`).
    - Constructor takes `enabled_venues: list[str]` (case-insensitive, normalised to lower).
    - `register(venue, adapter: ExecutionAdapter)` stores adapter under normalised key.
    - `submit(order: UnifiedOrder) → OrderResult`:
      - `reject_reason="venue_disabled"` when `order.venue` is not in enabled set;
      - `reject_reason="no_adapter"` when enabled but no adapter registered;
      - otherwise delegates to `adapter.submit_order(order)`.

A2. `PolymarketExecutionAdapter` exists in `src/executor/poly_execution_adapter.py`,
    implements `ExecutionAdapter`, and:
    - Rejects with `reject_reason="wrong_venue"` when `order.venue != "polymarket"` (case-insensitive).
    - On success: returns `OrderResult(filled=True, fill_price=order.price if order.price>0 else None, size=order.size, reject_reason=None)`.
    - On failure: returns `OrderResult(filled=False, fill_price=None, size=0.0, reject_reason=<clob_error or "place_failed">)`.
    - `cancel_order` delegates to wrapped `ClobAdapter`; `get_positions` returns `[]` (Poly
      positions remain tracked via `trade:pending:*` and `PaperPositionTracker` — not unified here).

A3. `ExecutorAgent`:
    - New kwarg `hl_executor: HLExecutorAgent | None = None` on `__init__`.
    - `_initialize()` builds `self._venue_router = VenueExecutionRouter(list(config.trading.venues))`
      and, if `"polymarket"` is enabled, registers `PolymarketExecutionAdapter(self._clob_adapter)`.
    - `run_cycle()`:
      - Reads `system:data_stale` once before any venue leg (shared gate).
      - Polymarket leg only runs when `"polymarket" ∈ trading.venues`.
      - When both `polymarket` and `hyperliquid` are enabled and `_check_lifecycle()` returns
        False → log "Polymarket lifecycle blocked — skipping Poly leg; HL may still run"
        and continue to HL leg; do not `return`.
      - When only `polymarket` is enabled and lifecycle blocks → `return` early.
      - Risk veto on Poly skips Poly markets but still runs HL when `hyperliquid` enabled.
      - After Poly leg (or skipped Poly leg), if `"hyperliquid" ∈ trading.venues` and
        `self._hl_executor is not None`, call `self._hl_executor.run_cycle()`.
    - `_place_with_retry()` constructs a `UnifiedOrder(venue="polymarket", symbol=market_id,
      direction=direction, size=size, price=0.0, order_type=order_intent, signal_id=market_id)`
      and routes via `self._venue_router.submit(order)`; on `filled=True` it synthesises
      `PlaceResult(success=True, order_id=f"poly-{market_id}-{int(time.time()*1000)}")`;
      on `filled=False` it returns `PlaceResult(success=False, error_message=ore.reject_reason or "place_failed")`.

A4. Tests pass:
    - `tests/unit/test_venue_execution_router.py` — 4 tests (disabled, no_adapter, delegate, Protocol isinstance).
    - `tests/unit/test_poly_execution_adapter.py` — success, failure (`"mock failure"`), wrong_venue.
    - `tests/unit/test_executor_agent_venue_routing.py` — 4 tests covering HL-only, dual-venue
      lifecycle blocked but HL still runs, polymarket-only lifecycle blocked → no HL,
      polymarket place_order goes through the router with `venue="polymarket"`.
    - `tests/integration/test_hl_unified_pipeline_e2e.py` — `@pytest.mark.integration` chain
      test: publish signal → `HLRiskAgent.run_cycle()` writes `hl:risk_approved:BTC` stream →
      `HLExecutorAgent.run_cycle()` writes `hl:trade_log:*` with non-empty `fill_px` and no `reject_reason`.

A5. Phase label is "Phase 5" everywhere — no "Phase 6" strings remain in this slice of code.

A6. `make lint` clean; `make test` clean; `make test-hl` clean. No `# type: ignore` without
    inline `why` comment. No new dependencies. No emojis.

A7. One atomic Conventional Commit, message:
    ```
    feat: Unified Agents Phase 5 — venue routing

    VenueExecutionRouter dispatches UnifiedOrder by venue against trading.venues.
    PolymarketExecutionAdapter wraps ClobAdapter behind the ExecutionAdapter protocol.
    ExecutorAgent runs Polymarket leg only when polymarket ∈ trading.venues, delegates
    HL leg to HLExecutorAgent.run_cycle() when hyperliquid ∈ trading.venues, and routes
    place_order through VenueExecutionRouter.submit.

    Closes the Phase 4 → Phase 5 open loop on master (work was implemented and gate-tested
    on 2026-03-22 but never committed).
    ```
    Stage files by name (never `git add -A`). Never `--no-verify`.

A8. Notion Story created in the workspace pipeline. Title: "Unified Agents Phase 5 — Venue
    Routing (shipped)". Status: Done. Body: 3-line summary + commit SHA + link to the
    archived /ship session record. Use `notion:create-database-row` against the Story / Task
    database the user has configured for this project — pick the same DB that holds the
    Phase 4 entry if one exists; otherwise the default Task Inbox.

## Files to modify

Already pending in working tree (do not re-create — these are the in-progress diffs):

- `src/adapters/__init__.py` — adds `VenueExecutionRouter` to imports + `__all__`. **No further change.**
- `src/agents/executor_agent.py` — adds `hl_executor` kwarg, `_venue_router` init,
  per-venue `run_cycle` branches, router-based `_place_with_retry`. **Update only:**
  any "Phase 6" string in comments/docstrings → "Phase 5" (no functional change).
- `memory/interfaces.md` — pending diff removes the deleted `market_data/collector.py`
  block and adds entries for `adapters/venue_router.py`, `executor/poly_execution_adapter.py`,
  `agents/executor_agent.py` venue-routing behaviour. **Update only:** rewrite the
  `[UA-Phase-6/2026-03-22]` tags to `[UA-Phase-5/2026-05-19]`. Keep the structural content.
- `Docs/DOC-004-Development_Plan.md` — pending diff. **Update only:** rename "Phase 6" →
  "Phase 5" and bump the date to 2026-05-19.
- `Docs/DOC-009-Lessons_Learned.md` — pending diff. **Update only:** rename "Phase 6" →
  "Phase 5" and bump the date to 2026-05-19.

## Files to create

None — all files already exist on disk as untracked:

- `src/adapters/venue_router.py` *(untracked, complete)*
- `src/executor/poly_execution_adapter.py` *(untracked, complete)*
- `tests/unit/test_venue_execution_router.py` *(untracked, complete; first-line docstring says "Phase 6" → rewrite to "Phase 5")*
- `tests/unit/test_poly_execution_adapter.py` *(untracked, complete; first-line docstring says "Phase 6" → rewrite to "Phase 5")*
- `tests/unit/test_executor_agent_venue_routing.py` *(untracked, complete; first-line docstring says "Phase 6" → rewrite to "Phase 5")*
- `tests/integration/test_hl_unified_pipeline_e2e.py` *(untracked, complete; already says "Phase 5" — leave as-is)*

`/implement` should treat these as authoritative inputs and only rename the "Phase 6" label.

## New interfaces

```
VenueExecutionRouter(enabled_venues: list[str])
  .register(venue: str, adapter: ExecutionAdapter) → None
  .submit(order: UnifiedOrder) → OrderResult
    # reject_reason ∈ {"venue_disabled", "no_adapter", <delegated>}

PolymarketExecutionAdapter(clob: ClobAdapter)  # implements ExecutionAdapter
  .submit_order(order: UnifiedOrder) → OrderResult
  .cancel_order(order_id: str) → bool
  .get_positions() → list[UnifiedPosition]   # always []

ExecutorAgent(
    config: GlobalConfig,
    redis_client: RedisClient,
    clob_adapter: ClobAdapter | None = None,
    storage_db = None,
    hl_executor: HLExecutorAgent | None = None,   # NEW
)
```

No new HTTP endpoints. No new Redis keys.

## Test plan

Run, in order, from the repo root:
1. `make lint` — must pass (ruff + isort + mypy as configured).
2. `make test-hl` — fast HL subset to catch HL-side regressions early.
3. `make test` — full unit + integration (excludes slow e2e by Makefile default).
4. `make test-slow` is **not required** for this phase — venue routing is unit + integration only.

Expected after rename: same numbers as the prior /ship session, give-or-take any tests that
landed in the 58 intervening days. Target ≥1344 passed, 0 failed.

Sanity grep after rename:
```
rg -n "Phase 6" src/ tests/ Docs/ memory/ .claude/briefs/
```
Should return nothing in code or tests. (Archived briefs in `archive/` may still mention
"Phase 6" — leave them as historical record.)

## Do not touch

- `src/agents/hl_executor_agent.py`, `src/agents/hl_risk_agent.py`, `src/agents/hl_ta_agent.py`,
  `src/agents/hl_data_pipeline.py` — Phase 4 work; HL pipeline is the upstream this phase
  consumes. The pending diff to `hl_executor_agent.py` and HL tests is in scope of
  separate work — leave those diffs alone; they will land with their own commit.
- `src/contracts/` — no Polymarket contract changes needed.
- `src/venues/hyperliquid/` — venue adapters layer; out of scope.
- Frontend (`frontend/*`) — the pending diffs there are unrelated streaming/schema work;
  do **not** include them in this commit.
- `Docs/Architecture_Specs/` and `Docs/Strategy_Specs/` — specs unchanged.
- `Docs/DOC-010-Snag_List.md` — no new snags discovered.
- Any HL stream key, signal namespace, or Redis schema.
- The other 40+ pending diffs in `git status` (frontend hooks, run_hl.py, scripts/,
  hl_fills_repo.py, etc.). Those are out of scope and must be left untouched in the
  working tree. **The commit must include only the files listed in "Files to modify" +
  "Files to create".**

## Pre-conditions / notes

- Untracked files present in working tree (confirmed via `git status`):
  - `src/adapters/venue_router.py`
  - `src/executor/poly_execution_adapter.py`
  - `tests/unit/test_venue_execution_router.py`
  - `tests/unit/test_poly_execution_adapter.py`
  - `tests/unit/test_executor_agent_venue_routing.py`
  - `tests/integration/test_hl_unified_pipeline_e2e.py`
- Modified files with relevant pending diffs:
  - `src/adapters/__init__.py` — adds `VenueExecutionRouter` export
  - `src/agents/executor_agent.py` — full venue-routing branch logic
  - `memory/interfaces.md` — adds router + adapter + executor entries; removes deleted `market_data/collector.py` block
  - `Docs/DOC-004-Development_Plan.md`, `Docs/DOC-009-Lessons_Learned.md` — phase notes
- `UnifiedOrder`, `OrderResult`, `UnifiedPosition`, `ExecutionAdapter` already exist in
  `src/adapters/types.py` and `src/adapters/interfaces.py` from Phase 1 — no changes needed.
- `HLExecutorAgent` already exists from Phase 4 (commit `592a050`) — no changes needed.
- `GlobalConfig.trading.venues` already exists from Phase 1 — no changes needed.
- `MockClobAdapter(success: bool)` (the test double used by `test_poly_execution_adapter.py`)
  is already exported from `executor.clob_adapter`. If `make test` complains it isn't, the
  fix is to add the `success` kwarg there — but it was passing on 2026-03-22, so verify
  before assuming a regression.
- Conftest fixtures `default_config` and `redis_client` (used by
  `test_executor_agent_venue_routing.py`) exist in `tests/conftest.py`.
- The /ship session record (now at `.claude/briefs/Polymarket/archive/2026-05-19-ship-session-record-phase-6-venue-routing.md`)
  contains the exact `make test` output from 2026-03-22 — diff against your numbers if anything
  looks off.
- 58 days have passed since the /ship session — drift is possible. If a test now fails,
  fix the root cause; do not commit broken work and do not bypass hooks.

## Notion Story deliverable

After the commit lands and `git push` succeeds:

1. Look up the Notion DB the user uses for project stories. Memory file
   `project_unified_agents_progress.md` suggests there is a Phase 4 entry — use the same DB.
2. Use the `notion:create-database-row` skill with:
   - Title: `Unified Agents Phase 5 — Venue Routing (shipped)`
   - Status: `Done`
   - Body (markdown):
     ```
     ## Summary
     Single `ExecutorAgent` now routes orders by venue. `VenueExecutionRouter` consults
     `trading.venues` and dispatches `UnifiedOrder` to the right `ExecutionAdapter`.
     `PolymarketExecutionAdapter` wraps the existing `ClobAdapter`. When both venues are
     enabled, the Polymarket leg and HL delegate run independently in one cycle.

     ## Commit
     <SHA>

     ## Why this mattered
     Closes the Phase 4 → 5 open loop. Master had Phase 4 (HLExecutorAgent) but no router,
     so `trading.venues` was effectively cosmetic at order-placement time. Every HL story
     downstream depended on this landing.

     ## Reference
     - Archived /ship session: `.claude/briefs/Polymarket/archive/2026-05-19-ship-session-record-phase-6-venue-routing.md`
     - Brief: `.claude/briefs/unified-agents-phase-5-venue-routing.md`
     ```
3. Save the resulting Notion page URL in the commit body? **No** — Notion creation happens
   after the commit. Just note the URL in the `/finish` output for the user.

If the Notion MCP tool is unavailable in `/implement`, defer the Notion step to a follow-up
and surface that as a `// TODO Notion` line in the `/finish` summary — do not block the
commit on it.
