# Cleanup 02 — HL executor cold-start: skip stale `hl:risk_approved` backlog

**Spec:** Unified Agents Phase 5 follow-up  **Date:** 2026-05-19  **Effort:** small

## Context

DOC-009 already documents the lesson behind this fix:

> "HL executor seeds risk_approved cursor on init: `HLExecutorAgent._initialize()`
> seeds `_last_ids[symbol]` to the latest stream entry so cold start does not replay
> a stale `hl:risk_approved` backlog."

That lesson was recorded as part of the Phase 5 ship, but the corresponding code +
regression test were intentionally excluded from c459542 ("leave hl_executor_agent.py
diff alone — will land with its own commit", per the Phase 5 brief's "Do not touch").

This cleanup brief lands them. On restart, replaying up to `maxlen=1000` stale approvals
trips the paper-sim consecutive-rejects gate, which activates the kill switch and forces
operators to run `scripts/reset_hl_trading_halt.py` before the executor will trade again.

## Acceptance criteria

1. `HLExecutorAgent._initialize()` seeds `self._last_ids[symbol]` to the newest entry id
   of `hl:risk_approved:{symbol}` via `redis_ops.stream_rev_range(..., count=1)` for each
   configured symbol. Empty stream → leave at `"0-0"`.
2. Bytes-vs-str safety: if Redis returns a bytes id, it is decoded before storing.
3. On exception during seeding: warning logged, cursor stays `"0-0"` (fail-safe, never raise).
4. `test_init_skips_stale_risk_approved_backlog` covers: write old approval, init agent,
   write fresh approval, `run_cycle()` produces a `hl:trade_log:*` for the new approval
   only (assert `setup_id == "new"`).
5. `make test-hl` clean; `make test` clean; `make lint` clean.

## Files in scope

- `src/agents/hl_executor_agent.py` — `_initialize()` adds cursor seeding loop (~20 lines).
- `tests/unit/test_hl_executor_agent.py` — adds `test_init_skips_stale_risk_approved_backlog`
  (~29 lines).

## Leave untouched

- All other pending diffs (collector removal, HL operator tooling, terminal banners,
  frontend Zod, CLAUDE.md/workflow commands).
- `HLRiskAgent`, `HLTAAgent`, `HLDataPipelineAgent` — same cursor pattern but out of scope.

## Tests

```
make lint
make test-hl
make test
```

## Commit

```
fix(hl): executor seeds risk_approved cursor at init to skip stale backlog

After restart, HLExecutorAgent replayed up to maxlen=1000 old hl:risk_approved
entries. PaperSim rejected them as no_market_data → consecutive-rejects → kill
switch latched → operator must reset. Seed _last_ids[symbol] to the newest
stream entry at init so cold start consumes only fresh approvals.
```
