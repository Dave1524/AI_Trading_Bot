# Brief: A3 — Allocator steers on NET R (kill the gross tilt)
**Spec:** N/A (Notion story 253 — Feature "Net-Edge Reset" Phase A)  **Date:** 2026-07-23
**Track:** HL — gate = `make test-hl` (+ `make test` cross-track)
**Slug:** hl-a3-allocator-net-tilt
**Isolation:** branch — **stack on A2** (`hl-a2-journal-net-truth`, HEAD `69751f5`). A1+A2 are an unmerged stacked pair on origin; A3 branches off A2's tip.
**depends-on:** A2 (journal now carries `net_realized_R` per live row) · **blocks:** — (last actively-harmful defect in Phase A)
**edge-gate:** n/a (measurement/allocation infra, not a strategy — the backtest harness step does not apply).

## Goal (1–3 sentences)
The allocator today tilts strategy weight on **gross** `avg_realized_R`, so a strategy that is gross-positive but net-negative (loses money after the ~12 bps toll) gets *up-weighted* — the one actively-harmful defect in the book: it steers capital toward the biggest net loser. A3 switches the allocator's expectancy-tilt input from gross `realized_R` to A2's `net_realized_R` (via `get_expectancy_by_setup`), so a net-negative strategy tilts **< 1.0** and a net-positive one tilts **≥ 1.0**, while preserving the existing fail-safe (no net data → neutral, never a boosted weight). **Out of scope:** the dashboard/EOD net surfaces (A4), any change to `AllocationConfig` shape or its consumers, variant handling, and the gross attribution readers (dashboard scorecard/journal_service keep gross).

## Acceptance criteria (from Notion story 253)
- [ ] Unit fixture: a gross-positive **but net-negative** strategy gets tilt **< 1.0**; a net-positive one gets tilt **≥ 1.0**.
- [ ] Allocator reads `net_realized_R` (not gross `realized_R`) for the expectancy tilt.
- [ ] Fail-safe preserved: net NULL/None (mixed old rows / no net data) → neutral floor tilt (1.0), **never a boosted weight** — identical to today's cold-start.
- [ ] No behaviour change for strategies with no net data yet (cold-start → floor, same as today).
- [ ] `hl:allocator:current_config` shape **unchanged**; all `AllocationConfig` readers untouched.
- [ ] `make test-hl` green (+ `make test` cross-track clean).

## Verification checklist (for human + /review)
- [ ] AC1 (net-neg <1.0 / net-pos ≥1.0): `tests/unit/test_hl_allocator_net_tilt.py::test_gross_positive_net_negative_tilts_below_one` + `::test_net_positive_tilts_at_or_above_one`
- [ ] AC2 (reads net): `tests/unit/test_hl_allocator_net_tilt.py::test_read_journal_metrics_feeds_net_R` + `test_hl_journal_repo.py::test_expectancy_by_setup_returns_avg_net_realized_R`
- [ ] AC3 (fail-safe none→neutral, never boosted): `::test_none_net_tilts_neutral_never_boosted`
- [ ] AC4 (cold-start unchanged): existing `test_hl_allocator_agent.py` cold-start tests stay green (empty metrics → neutral)
- [ ] AC5 (shape unchanged): `src/allocator/deterministic.py` `compute_allocation` and `AllocationConfig` **untouched** except doc-comment; existing `test_hl_allocator.py` / `test_hl_allocator_config.py` unchanged and green
- [ ] Track boundary: HL-only files; no `contracts` imports added

## Files to modify
- `src/storage/journal_repo.py` — `get_expectancy_by_setup`: add `AVG(net_realized_R) AS avg_net_realized_R` to the SELECT (additive; gross `avg_realized_R` stays for the dashboard/journal_service callers). `net_realized_R` is NULL on pre-A2 and shadow rows → `AVG` skips NULLs → net tilt is automatically live-only.
- `src/agents/hl_allocator_agent.py` — `_read_journal_metrics`: source the **net** column into the allocator's tilt input (`avg_realized_R` metric key), coercing None→0.0 so a setup with no net data tilts neutral (never boosted). Add a precise comment documenting the gross→net switch + fail-safe.
- `src/allocator/deterministic.py` — **doc-comment only** (no logic change): note that the `avg_realized_R` metric the tilt consumes is net-of-fee expectancy as of A3, fed by `HLAllocatorAgent`. Keeps the pure allocator generic; its tests stay untouched.

## Files to create
- `tests/unit/test_hl_allocator_net_tilt.py` — the A3 behavioural tests (agent `_read_journal_metrics` over a real in-memory journal DB + `_tilt_weight`/`compute_allocation` net-sign assertions).

## Files to delete
None.

## New interfaces
- `journal_repo.get_expectancy_by_setup(...)` → each row gains `avg_net_realized_R: float | None` (AVG of `net_realized_R`; None when no net rows for that setup). Signature unchanged. Register in `memory/interfaces.md`.

## Test plan
1. **Repo (additive column):** insert journal rows with distinct gross vs net (e.g. gross `realized_R=+1.0`, `net_realized_R=-0.3`) → `get_expectancy_by_setup` row has `avg_realized_R≈+1.0` (unchanged) AND `avg_net_realized_R≈-0.3`. All-None-net setup → `avg_net_realized_R is None`.
2. **Agent (feeds net):** seed a real DB via `_make_db_manager`; call `agent._read_journal_metrics()` → returned metrics dict's tilt value (`avg_realized_R` key) equals the **net** AVG (negative for a gross-pos/net-neg setup), and `count` reflects the rows.
3. **Tilt sign (AC1):** `compute_allocation` / `_tilt_weight` with a metrics dict carrying net-negative → multiplier < 1.0; net-positive (count ≥ min_sample) → ≥ 1.0.
4. **Fail-safe (AC3):** net None coerced to 0.0 → multiplier 1.0 (neutral), never > 1.0; count < min_sample → 1.0 (unchanged cold-start).
5. Existing `test_hl_allocator_agent.py`, `test_hl_allocator.py`, `test_hl_journal_repo.py` stay green.

## Do not touch
- `AllocationConfig` (`src/allocator/config.py`) shape / `to_json` / readers (`HLRiskAgent`, dashboard).
- Gross attribution readers: `src/dashboard_api/services/hl/journal_service.py`, `scorecard_service.py` (they keep gross `avg_realized_R`).
- Variant handling in `get_expectancy_by_setup` (spans variants today; net-only-live falls out naturally because only live rows have net — no change needed).
- A1/A2 code (`_paper_close_accounting`, `trade_journal.py`, backfill script).

## Pre-conditions / notes
- Branch stacks on A2 (`hl-a2-journal-net-truth`, `69751f5`). Working tree is clean except the unrelated untracked `Docs/AUDIT-2026-07-21-No-Edge-Research-Review.md` — leave it.
- Design rationale for feeding net under the existing `avg_realized_R` metric key (vs. renaming): the pure allocator is a generic tilt engine and its `AllocationConfig` shape/readers must not change; the agent owns the gross-vs-net policy. This is the minimal correct change and keeps every existing allocator test valid.
- `None → 0.0` and a genuine net `0.0` both yield a neutral 1.0 multiplier — numerically identical, so the coercion is safe and satisfies "never boosted".
