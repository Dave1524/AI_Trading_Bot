# Brief: M3.4 — Weights into per-trade sizing + active-set gate
**Track:** Hyperliquid  **Date:** 2026-06-15  **Type:** North Star M3 — consumer (closes the loop)
**Epic:** [M3](https://app.notion.com/p/37b8d7681ede816fa55ee7db45296de2) · story [M3.4](https://app.notion.com/p/37b8d7681ede81669985f03ec31d5f96) · plan: [`README.md`](README.md)
**Depends on:** m3-0 (merged). **SEQUENCE: implement this BEFORE m3-2 — both edit `hl_risk_agent.py`; this is the lighter, foundational edit.**

## Why
> *So that allocation actually changes trade sizes, translate capital weights into per-trade sizing under the existing stop-derived sizer.* — M3.4

m3-1 publishes weights, but nothing reads them yet — so allocation is inert. M3.4 makes the risk agent **consume** the allocation config: skip signals from inactive strategies, and scale the stop-derived size by the strategy's capital weight, **without ever breaching the existing hard caps** (`max_position_pct`, daily loss, exposure). This is the seam the Vision flags as an open design question (§10): "how capital weights translate to per-trade sizing under the existing stop-derived sizer."

## What (the task)
1. **Read + cache the allocation config per cycle.** In `HLRiskAgent`, add an `_read_allocation() -> AllocationConfig` that fetches `hl_allocator_config()` and returns `AllocationConfig.from_json(raw)` — which **fail-safes to the floor** (all active, weight 1.0) on missing/garbage. Read it once at cycle start (or cache with a short TTL), mirroring how regime is read. Never raises, never blocks on a missing key.
2. **Active-set gate.** In the per-signal path (`_process_signal`), beside the existing vetoes (no-trade-zone, volatile), reject when `not allocation.is_active(signal.setup_id)`:
   - reason `allocator_inactive`; `self._metrics.increment("rejects_total")` (+ a dedicated `allocator_inactive_total` counter); `self._write_feedback(symbol, reason, conf)`; `return`. Match the existing reject pattern exactly.
3. **Weight into sizing.** Thread the weight into `_size_signal` (`src/agents/hl_risk_agent.py:580`):
   - Add `strategy_weight: float = 1.0` param. After the base size is computed by `compute_size_from_stop(...)` (line 590), multiply: `size = base_size * strategy_weight`.
   - **Re-clamp to the hard notional cap** so a weight > 1.0 can never breach `max_position_pct`: cap at `(capital_usd * max_position_pct) / signal.price`. (The cap already lives inside `compute_size_from_stop`; re-applying after the multiply is the safety net — do it in `_size_signal` or pass the weight *into* `compute_size_from_stop` and clamp there. See fork.)
   - Caller (`_process_signal`, ~`:282`) passes `allocation.weight_for(signal.setup_id)`.
4. **Decision visibility.** Include the applied weight + active flag in the executor/decision log line the risk agent already emits, so the dashboard and journal can see *why* a size was what it was.

## Where (integration points — verified)
- **Sizing call site:** `HLRiskAgent._size_signal` at `src/agents/hl_risk_agent.py:580-601`; it calls `compute_size_from_stop(signal, self._capital_usd, stop_plan.stop_distance, self._sizing_config(stop_plan))` (`:590`). The multiply goes after this returns.
- **Sizer internals:** `src/risk/hl_sizing.py::compute_size_from_stop` (`:65`); `size = min(raw_size, cap_size)` then optional Kelly cap. If threading the weight *into* the sizer (fork B), apply it before the final `min(...)` so the notional cap still bounds the result.
- **Signal context at the call:** `signal.setup_id` (the strategy id), `signal.symbol`, `self._capital_usd`, `self._risk_config` are all in scope in `_process_signal`.
- **Reject pattern to mirror:** the no-trade-zone / volatile vetoes in `_process_signal` (`_write_feedback` + `_metrics.increment("rejects_total")` + `return`) — see `src/risk/hl_no_trade_zone.py` wiring and `TestNoTradeZoneVeto` / `TestVolatileRegimeVeto` in `tests/unit/test_hl_risk_agent.py`.
- **Config:** `AllocationConfig.from_json` from m3-0 (`src/allocator/config.py`); no new knobs (m3-0 added them).

## Design fork (implementer picks — recommend `clamp-after`)
**Where to enforce the cap after weighting:**
- **`clamp-after`** (recommended): multiply in `_size_signal`, then re-clamp to `(capital * max_position_pct)/price` right there. Keeps `compute_size_from_stop` untouched and pure; the safety net is explicit and unit-testable at the agent layer.
- **`weight-in-sizer`**: add an optional `weight` arg to `compute_size_from_stop` and apply before the final `min(...)`. Cleaner single-responsibility for "size", but changes a shared signature used elsewhere — check callers first.
Either way the invariant is fixed: **final size ≤ `max_position_pct` notional, always.** Test that explicitly.

## Tests (TDD)
Pure/agent split:
- `tests/unit/test_hl_risk_agent.py::TestAllocatorWeighting` (mirror `TestNoTradeZoneVeto`):
  - Inactive `setup_id` (config `active[setup_id]=False`) → no `hl:risk_approved` entry, `allocator_inactive` feedback, reject counter ≥ 1.
  - Active with `weight=0.5` → approved size ≈ half the floor size for the same signal/stop.
  - Active with `weight=2.0` → size **clamped to `max_position_pct` notional**, not 2×.
  - **No allocator key present** → floor: all active, weight 1.0, size identical to pre-M3 behavior (regression guard).
- If fork B: `tests/unit/test_hl_sizing.py` — `compute_size_from_stop(..., weight=w)` scales then clamps.
- Gate: `make test-hl` + `make lint`.

## Caveats
- The floor path (no/garbage config → weight 1.0, all active) **must** reproduce today's sizes exactly — this is the rollback guarantee. Make it a regression test.
- Weight scales the **size**, not the risk-per-trade %: a 0.5 weight halves notional → halves R risked, which is the intended "less capital to this strategy." Don't also touch `risk_per_trade_pct`.
- Interaction with the VOLATILE size-reduction already in `compute_size_from_stop`: weighting composes *on top* (allocator may also set VOLATILE strategies inactive via m3-1, making this moot in VOLATILE). Note it; don't double-discount unintentionally.

## Out of scope / don't
- No portfolio-heat / family / concurrency logic (that's m3-2, the next edit on this file).
- Don't change the allocator agent or its publishing (m3-1).
- Don't bypass or weaken any existing risk gate (Iron Law #4).

## Ops
Restart `run_hl.py` after merge. With the allocator disabled / no key, behavior is unchanged (floor).
