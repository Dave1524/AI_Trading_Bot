# Brief: Audit #4 — Decompose `_process_market` / `_settle_open_positions` / `run_cycle` in executor_agent.py

**Spec:** N/A (audit issue [#4](https://github.com/Dave1524/PolyScalper-AI/issues/4) — see [Docs/AUDIT-2026-05-19.md](Docs/AUDIT-2026-05-19.md) §3 + roadmap line 159)  **Date:** 2026-05-25

## Acceptance criteria

_(copied verbatim from GitHub issue #4)_

- [ ] No function in `executor_agent.py` exceeds one level of abstraction
- [ ] Max 1 level of nesting in any function (guard clauses / early returns used)
- [ ] Each latency stage is independently named so it can be timed and measured
- [ ] All existing executor tests pass; new unit tests added for each extracted concern
- [ ] `make test` passes

**Audit context (§3 — function-shape hotspots):**
- `executor_agent.py:451` — `_process_market`: **257 lines**, 3+ nesting, six latency stages inline — biggest readability blocker on the critical path
- `executor_agent.py:819` — `_settle_open_positions`: 139 lines, 4-level nesting; mixes settle-decision + Redis write + SQLite write + calibration + hypothesis_outcomes
- `executor_agent.py:289` — `run_cycle`: 121 lines, multiple abstraction levels

**Roadmap §Prioritized #4 (the WHAT — direction, not prescription):**
> Extract `EVRejector`, `SlippageGate`, `SizeResolver`, `PaperSettlementService`. Each stage named so the <500ms SLA is measurable per stage.

**Invariant — this is a refactor, not a rewrite:**
- No behavior change. Every existing integration test in `tests/integration/test_executor_agent.py` MUST pass without modification.
- Redis read/write contract unchanged (keys, fields, semantics in [interfaces.md → agents/executor_agent.py](memory/interfaces.md)).
- Decision-event stream (`executor:decisions`) fields and reasons must remain identical — dashboards depend on the existing `reason` strings (`already_traded`, `signal_abstain`, `ev_below_buffer`, `slippage_reject`, `size_zero`, `place_failed`, `risk_veto`, `data_stale`, `redis_error`, `no_markets`, `risk_missing`, `risk_invalid`, `order_placed`).
- Latency stage names (`signal_fusion`, `order_validation`, `execution`, settlement-latency sorted-set) must remain identical.
- `_metrics` counters (`fill_count`, `reject_count`, `slippage_sum_bps`, `retry_count`) must continue to be flushed via `_flush_metrics()` once per cycle.
- Paper-mode min-ticket floor (PR-R) and TTL behavior on `trade:pending:*` (PR-P) must be preserved.

## Files to modify

- `src/agents/executor_agent.py` — collapse `_process_market`, `_settle_open_positions`, `run_cycle` into thin orchestrators that delegate to extracted services. Each helper at one abstraction level, ≤1 nesting level. Latency stages remain named (`signal_fusion`, `order_validation`, `execution`).

## Files to create

The four extractions named in the audit. Each is one concept per file; the implementer chooses class-vs-function shape — match the existing seam in `src/executor/` (functions for stateless checks, classes for stateful collaborators).

- `src/executor/ev_rejector.py` — gates the EV-after-costs check against `min_edge_buffer_bps`; returns a structured rejection (or None on pass) so the caller writes one decision-event without branching.
- `src/executor/slippage_gate.py` — gates `estimated_slippage_pct` against `max_slippage_pct`; same structured-rejection shape.
- `src/executor/size_resolver.py` — resolves `size_usd` from `risk_state.max_size_pct × paper_capital_usd`, applies the paper-mode min-ticket floor (PR-R) when configured, and reports `size_zero` rejection.
- `src/executor/paper_settlement.py` — orchestrates per-position settlement for one cycle: read mid, call `settle_paper_trade`, build the trade log, write Redis + SQLite + delete `trade:pending`, update calibration buckets, append `hypothesis_outcomes`. Mirrors today's inline body of `_settle_open_positions` but with each concern as a named step.

- `tests/unit/test_executor_ev_rejector.py` — pass cases (above buffer), reject cases (at/below buffer), exact `ev_after_costs_bps` and `min_edge_buffer_bps` carried through to the rejection payload.
- `tests/unit/test_executor_slippage_gate.py` — pass/reject around `max_slippage_pct`; payload carries `estimated_slippage_pct` and `max_slippage_pct`.
- `tests/unit/test_executor_size_resolver.py` — normal sizing, `size_zero` (no floor), floor applied (paper + approved + max_size_pct=0), no floor in live mode, no floor when status≠approved.
- `tests/unit/test_executor_paper_settlement.py` — hold path (settle returns None → no trade log, position retained), win/loss/timeout outcomes write trade log + delete `trade:pending`, calibration bucket increment, hypothesis_outcomes insert when `storage_db` present, missing market mid retains position.

## New interfaces

The implementer picks the signatures. Suggested seams to capture in `memory/interfaces.md` after `/finish`:

- `src/executor/ev_rejector.py` — exports an EV-check entry point returning either a pass marker or a `(reason: str, extra: dict)` rejection that the caller writes verbatim to `executor:decisions`.
- `src/executor/slippage_gate.py` — same shape; rejection carries `estimated_slippage_pct` + `max_slippage_pct`.
- `src/executor/size_resolver.py` — entry point returning either `size_usd: float` or a `size_zero` rejection; floor parameters come from config.
- `src/executor/paper_settlement.py` — entry point taking `(now_ts, active_market_ids)` and side-effecting Redis + SQLite + position tracker; returns settled count (replaces `self._settled_this_cycle += 1` accumulation).

## Test plan

**Must-pass without modification** (regression guard for behavior parity):
- `tests/integration/test_executor_agent.py` — all 6 tests (`test_executor_reads_redis_writes_trade_log`, `test_executor_risk_veto_skips_orders`, `test_executor_data_stale_skips_cycle`, `test_executor_abstain_low_confidence_no_trade_log`, `test_executor_consumption_rule_fail_no_trade_log`, `test_paper_mode_uses_paper_adapter`).
- `tests/unit/test_executor_agent_venue_routing.py`
- `tests/unit/test_executor_rejection_logging.py`
- `tests/unit/test_executor_consumption_rule.py`, `test_executor_slippage.py`, `test_executor_fusion.py`, `test_executor_trade_log_writer.py` — only touch the existing helpers if their imports change.

**New unit tests** (TDD red → green → refactor; co-locate per project convention in `tests/unit/`):
- `tests/unit/test_executor_ev_rejector.py` — parametrize the `ev_after_costs_bps` × `min_buffer_bps` matrix per coding standards "Parameterize with `it.each` / `pytest.parametrize` for 3+ cases of the same shape".
- `tests/unit/test_executor_slippage_gate.py` — parametrized boundary cases around `max_slippage_pct`.
- `tests/unit/test_executor_size_resolver.py` — parametrized matrix over (paper_mode, risk_status, max_size_pct, floor_usd) → expected (size, rejection_reason).
- `tests/unit/test_executor_paper_settlement.py` — uses `fakeredis` (`redis_ops` fixture from `tests/conftest.py:50`) and `tmp_path` SQLite; covers hold / settle-win / settle-loss / settle-timeout / missing-mid / calibration-increment / hypothesis-outcomes-write.

**Run via:** `make test-unit` (fast loop), then `make test` (full).

## Do not touch

- `src/executor/fusion.py`, `consumption_rule.py`, `slippage_check.py`, `paper_position_tracker.py`, `clob_adapter.py`, `poly_execution_adapter.py`, `trade_log_writer.py` — keep as-is; new modules call into them.
- `src/risk/` — risk evaluation is out of scope (audit #3 is a separate ticket).
- `src/agents/hl_executor_agent.py` — HL track; out of scope.
- `src/adapters/venue_router.py` — cross-track routing (audit #3); not part of this issue.
- Public Redis key schema in `src/redis_layer/keys.py` — no key changes.
- Decision-event reason strings — bit-identical to today.
- Latency-stage names — bit-identical to today.

## Pre-conditions / notes

- `_process_market` already wraps three latency stages with `self.latency_writer.track_stage(cycle_id, "executor_agent", <stage>)`: `signal_fusion`, `order_validation`, `execution`. Keep these exact stage names; only the surrounding orchestration changes.
- `_write_settlement_latency(start_ms)` writes to `metrics:latency:settlement` (sorted set, capped 1000) — preserve every call site, including the early-return paths in `_process_market` (consumption fail, slippage reject, size zero, place failure).
- `_record_decision_event` is the dashboard's single source of truth for executor decisions. Every existing call site must produce the same `(decision, reason, market_id, extra)` tuple after refactor — diff the decision-event stream in an integration test if uncertain.
- Helpers `_check_lifecycle`, `_get_active_market_ids_from_redis`, `_get_weights`, `_read_ta_signal`, `_read_narrative_signal`, `_read_market_mid`, `_read_market_slug`, `_place_with_retry`, `_alert_after_failure`, `_flush_metrics`, `_run_smoke_test`, `_initialize`, `_cleanup` already exist at acceptable shape — leave them alone unless `run_cycle` decomposition requires extracting another orchestration step.
- Track-boundary rule (CLAUDE.md): `executor_agent.py` is Polymarket — new files in `src/executor/` are Polymarket too. Do not import from `src/venues/hyperliquid/` or `src/domain/`. `from contracts import …` is the canonical surface.
- Pure refactor — no commit should change Redis schema, config keys, or test expectations. If a test must change, that's a signal to re-examine whether the refactor changed behavior.
