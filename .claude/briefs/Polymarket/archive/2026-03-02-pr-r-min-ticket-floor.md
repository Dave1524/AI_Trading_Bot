# Brief: PR-R — PAPER+DEV Min-Ticket Floor Sizing
**Spec:** N/A (forensic remediation)  **Date:** 2026-03-02

## Acceptance criteria

AC-R-01: When paper_mode=true, paper_dev_min_ticket_usd>0, risk approved, max_size_pct=0, executor uses effective_size = paper_dev_min_ticket_usd and logs event=min_ticket_floor_applied.
AC-R-02: When risk_state.status == "veto", floor NEVER applied (executor returns early).
AC-R-03: When paper_mode=false, floor NEVER applied.
AC-R-04: Default paper_dev_min_ticket_usd = 0.0 (disabled).
AC-R-05: defaults.yaml has paper_dev_min_ticket_usd: 0.0 (or absent).
AC-R-06: EV consumption rule still rejects when ev_after_costs_bps too low (floor does not bypass).
AC-R-07: make test passes; tests for floor applied, not on veto, not in live, not when disabled, EV rule still rejects, floor size is exact USD.

## Files to modify

- src/config/schema.py — Add paper_dev_min_ticket_usd: float = 0.0 to ExecutorConfig
- config/defaults.yaml — Add paper_dev_min_ticket_usd: 0.0 under executor
- src/agents/executor_agent.py — In _process_market(), replace size<=0 guard with floor logic

## Files to create

- tests/unit/test_min_ticket_floor.py

## Do not touch

- src/risk/, src/executor/fusion.py, consumption_rule.py, contracts, frontend, docker-compose
