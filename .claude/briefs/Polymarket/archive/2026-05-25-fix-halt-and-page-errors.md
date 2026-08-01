# Diagnosis: HL halted + /latency and /agents page errors
**Track:** Hyperliquid (halt) + Polymarket (dashboard pages)
**Date:** 2026-05-25
**Reported symptom:** "Why is the system halted? Also /latency and /agents have multiple errors."

## Summary

Three independent issues, all read-only confirmed:

| # | Where | Symptom | Root cause type |
|---|---|---|---|
| A | HL trading | `hl:kill_switch=1` latched ~21h, blocks every restart | Circuit breaker tripped on bad signals + stale data; never reset |
| B | `/latency` (Polymarket tab) | Red "API response shape mismatch" wall of text | Zod schema requires `min`; route response omits it (schema/API drift) |
| C | `/agents` (Exit Reasons chart) | "Failed to load exit reasons" | Route returns bare array; Zod schema expects `{exit_reasons: [...]}` wrapper |

Polymarket trading itself is healthy — all 7 agent heartbeats are current. HL agent PID 93782 is now `<defunct>` because the kill-switch check at startup exits immediately.

---

## Issue A — HL trading halted (latched circuit breaker)

### Reproduction
```
redis-cli GET hl:kill_switch                        # → "1"
redis-cli GET hl:kill_switch:reason                 # → "circuit_breaker_tripped"
redis-cli HGETALL hl:circuit_breaker:state          # consecutive_rejects=5
tail logs/hl_agent.log                              # last line: "HL circuit breaker TRIPPED: consecutive_rejects"
ps -p $(cat .hl/hl_agent.pid)                       # → <defunct>
```

### Root cause
- Tripped **2026-05-24 12:59:37 UTC** by `consecutive_rejects=5` ([logs/hl_agent.log](logs/hl_agent.log) last line).
- The 5 signals on `hl:risk_approved:BTC` immediately before the trip all carry empty playbook fields: `stop_loss=0.0`, `exit_rules.targets=[]`, `entry_rules.size_pct=0.0`. Executor rejected each → CB trip.
- Compounded by **~52h of stale data** prior to the trip — [logs/hl_agent.log](logs/hl_agent.log) shows `Health: ws_connected=True data_fresh=False kill_switch_active=False last_event_age=189000s` repeated for ~30 minutes before CB tripped. The staleness gate didn't halt.
- Today's restart at **09:31 UTC** detected the latched flag and exited: `[hl_agent] HLTradingAgent: kill switch activated — halting`.

### Data flow trace
```
strategy_on_bar tick → emits SHORT @ 77068 (stop_loss=0, targets=[], size_pct=0)  [BROKEN: should not pass validation]
  → hl:signals:BTC                                                                 [OK — 5 entries queued]
  → HLRiskAgent approves (no playbook validation)                                  [BROKEN: empty exit_rules accepted]
  → hl:risk_approved:BTC                                                           [OK — 5 entries written]
  → HLExecutorAgent rejects 5×                                                     [OK — defensive rejection working]
  → consecutive_rejects=5 → kill_switch=1                                          [OK — CB doing its job]
  → next restart sees latched flag, immediately exits                              [OK — by design]
```

### Affected files
- [src/agents/hl_risk.py](src/agents/hl_risk.py) — risk approval missing playbook completeness check
- [src/strategy/hl_mean_reversion.py](src/strategy/hl_mean_reversion.py) (likely) — emits signals with empty `exit_rules`
- [src/agents/hl.py](src/agents/hl.py) — staleness gate did not raise kill switch despite 52h `last_event_age`
- [scripts/reset_hl_trading_halt.py](scripts/reset_hl_trading_halt.py) — manual reset path (per [CLAUDE.md](CLAUDE.md))

### Suggested fix
1. **Immediate unhalt** (to get HL paper trading running again):
   ```
   python scripts/reset_hl_trading_halt.py
   ```
   `start.sh --stop` runs this automatically; the user can also use that flow.

2. **Prevent recurrence — add playbook validation in HLRiskAgent**: reject any signal where `stop_loss <= 0` or `exit_rules.targets` is empty *before* it reaches the executor. This avoids the executor having to be the playbook validator.

3. **Investigate the data staleness gate**: `data_fresh=False, last_event_age=189000s` ran for 30+ minutes without the agent halting. The threshold logic in the HL agent main loop (likely [src/agents/hl.py](src/agents/hl.py)) needs to raise the kill switch instead of just logging a warning. CLAUDE.md says "Data staleness >30s → halt trading" — that rule is violated.

4. **Investigate why mean-reversion emitted empty playbook signals**: likely a `MeanReversionPlaybook` instance not populated, or a NULL default leaking through. Check [src/strategy/hl_mean_reversion.py](src/strategy/hl_mean_reversion.py) for the path that builds the signal `pre_trade_context.exit_rules`.

### Open paper positions (still on the books)
```
BTC SHORT  size 0.00059  entry 77043
ETH SHORT  size 0.0381   entry 2118.9
```
These will not auto-close until the agent comes back online.

### Regression test
- `tests/unit/test_hl_risk_*.py` — add `test_hl_risk_rejects_signal_with_empty_exit_rules` and `test_hl_risk_rejects_signal_with_zero_stop_loss`
- `tests/unit/test_hl_data_staleness.py` — assert kill switch is set after >30s `last_event_age`

---

## Issue B — `/latency` Polymarket tab: schema/API drift on `min`

### Reproduction
1. `npm run dev` → http://localhost:5173/latency (Polymarket tab is the default)
2. Stage Breakdown card shows red text:
   > `API response shape mismatch at /metrics/latency/summary: ... "path": [ "stages", 0, "min" ], "message": "Invalid input: expected number, received undefined"` (×10 — one per stage + critical_path)

Screenshot: [latency-poly-error-full.png](latency-poly-error-full.png)

### Root cause
Backend never returns a `min` field; frontend Zod schema requires it.

- [src/monitoring/latency.py:34-43](src/monitoring/latency.py:34) — `compute_percentiles()` returns `{p50, p95, p99, max, count}` only.
- [src/dashboard_api/routes/latency.py:104-108](src/dashboard_api/routes/latency.py:104) — `get_latency_summary()` returns `{stages, critical_path, total_events}` where each stage is the percentiles dict + `agent_name`, `stage_name`, `sla_breach_pct`. **No `min`.**
- [frontend/schemas/latency.ts:15-25](frontend/schemas/latency.ts:15) — `latencyStageStatsSchema` includes `min: z.number()`.
- [frontend/schemas/latency.ts:27-35](frontend/schemas/latency.ts:27) — `criticalPathStatsSchema` includes `min: z.number()`.
- [frontend/api/client.ts:36-43](frontend/api/client.ts:36) — `parseOrThrow()` throws `API response shape mismatch at ...` on Zod failure; LatencyView surfaces this as the red `sumError`.

### Data flow trace
```
Redis Stream latency:events → _get_stream_events → compute_percentiles {p50,p95,p99,max,count}  [OK]
  → /api/metrics/latency/summary JSON (no `min`)                                                 [OK]
  → frontend latencySummaryResponseSchema.safeParse                                              [FAIL — `min` required]
  → apiGet throws → LatencyView.sumError → red banner                                            [VISIBLE BUG]
```

### Affected files
- [src/monitoring/latency.py:27-43](src/monitoring/latency.py:27) — add `min` to the returned dict
- [frontend/schemas/latency.ts:15](frontend/schemas/latency.ts:15) — alternative: drop `min` requirement
- [src/dashboard_api/routes/latency.py:73-108](src/dashboard_api/routes/latency.py:73) — no change needed if `compute_percentiles` fix is applied

### Suggested fix
**Add `min` to `compute_percentiles()`** in [src/monitoring/latency.py:34-43](src/monitoring/latency.py:34) — it's the cleaner direction (the test suite, HL endpoint, and dashboard all benefit from a real `min`). One-line change:
```python
# in compute_percentiles, return dict:
"min": s[0],
# and in empty branch:
"min": 0.0,
```
The HL latency summary route at [src/dashboard_api/routes/latency.py:130-139](src/dashboard_api/routes/latency.py:130) does not expose `min` either — but [frontend/schemas/hl-latency.ts](frontend/schemas/hl-latency.ts) doesn't require it, so HL tab is unaffected.

### Regression test
- `tests/unit/test_latency.py::test_compute_percentiles_returns_min` — assert `"min"` key exists with value `== sorted(values)[0]` (or `0.0` for empty input)
- `frontend/schemas/latency.test.ts` (new) — round-trip parse of real API response shape

---

## Issue C — `/agents` Exit Reasons chart: bare array vs. object wrapper

### Reproduction
1. http://localhost:5173/agents
2. "Exit Reasons" tile shows: **"Failed to load exit reasons"**
3. Network: `GET /api/trade-log/exit-reasons` → 200 `[]`
4. Frontend silently catches the Zod failure and renders the error text.

Screenshot: [agents-error.png](agents-error.png)

### Root cause
- [src/dashboard_api/routes/trade_log.py:86-93](src/dashboard_api/routes/trade_log.py:86) — route returns `list[ExitReasonRow]` directly (FastAPI serializes as a JSON array).
- [frontend/schemas/trade.ts](frontend/schemas/trade.ts) — `exitReasonsResponseSchema = z.object({ exit_reasons: z.array(exitReasonRowSchema) })`.
- [frontend/components/ExitReasonPieChart.tsx:38-43](frontend/components/ExitReasonPieChart.tsx:38) — consumer reads `resp.exit_reasons`, confirming it expects the wrapper.

When the API returns `[]`, Zod attempts to parse it as an object → fails → `apiGet` throws → component's silent `catch {}` sets `'Failed to load exit reasons'`.

### Data flow trace
```
SQLite trades.exit_reason_code → get_trades_by_exit_reason → list[ExitReasonRow]   [OK]
  → /api/trade-log/exit-reasons JSON `[]`                                          [OK — server-side correct]
  → frontend exitReasonsResponseSchema.safeParse                                   [FAIL — needs object]
  → apiGet throws → ExitReasonPieChart.setError("Failed to load exit reasons")    [VISIBLE BUG]
```

Note: the chart would also render empty *even after fixing the wrapper* because no Polymarket trades have closed yet (SQLite `trades` table is empty for exit-reasons aggregation today). The wrapper fix is required to surface "No exit data recorded yet." instead of an error.

### Affected files
- [src/dashboard_api/routes/trade_log.py:86-93](src/dashboard_api/routes/trade_log.py:86) — wrap return in `{"exit_reasons": [...]}`
- [src/dashboard_api/models/trade_log_models.py](src/dashboard_api/models/trade_log_models.py) — add `ExitReasonsResponse` Pydantic model with `exit_reasons: list[ExitReasonRow]`

### Suggested fix
Add a `ExitReasonsResponse` Pydantic model and change the route:
```python
# trade_log_models.py
class ExitReasonsResponse(BaseModel):
    exit_reasons: list[ExitReasonRow]

# routes/trade_log.py:86
@router.get("/trade-log/exit-reasons", response_model=ExitReasonsResponse)
def get_trade_log_by_exit_reason() -> ExitReasonsResponse:
    ...
    return ExitReasonsResponse(
        exit_reasons=[ExitReasonRow(**row) for row in get_trades_by_exit_reason(db)],
    )
```
This matches the existing frontend contract; no frontend change needed.

### Regression test
- `tests/unit/test_trade_log_routes.py::test_exit_reasons_returns_wrapped_object` — assert `response.json() == {"exit_reasons": [...]}` (not a bare array)

---

## Related concerns (for DOC-010 / follow-ups)

- **Schema/API contract testing is missing.** Both B and C are textbook schema drifts that a contract test would have caught. Consider a small `tests/contract/` directory that hits each `/api/*` endpoint and validates against the corresponding Zod schema via `pytest` + Node script, or generate types from FastAPI's OpenAPI spec.
- **`stops_loss=0` + empty `exit_rules.targets` passing risk approval is a hole in defense-in-depth.** Risk should be the playbook gatekeeper; executor's rejection is the last line, not the first.
- **30s data staleness rule in CLAUDE.md was violated for 30+ minutes.** Either the threshold wasn't wired, the WS reconnection silently masked the freshness signal, or the kill switch path requires a separate trigger. Worth a focused audit.
- **`scripts/reset_hl_trading_halt.py` should optionally also flatten open paper positions** — currently restarting just resumes from a stale position state and may produce immediate exits.

## Reproduction quick reference
```
# Halt
redis-cli GET hl:kill_switch                                  # → 1

# Latency page error
curl -s http://localhost:8000/api/metrics/latency/summary \
  | python3 -c "import json,sys; d=json.load(sys.stdin); print(list(d['stages'][0].keys()))"
# → ['p50', 'p95', 'p99', 'max', 'count', 'agent_name', 'stage_name', 'sla_breach_pct']   (no 'min')

# Exit reasons page error
curl -s http://localhost:8000/api/trade-log/exit-reasons
# → []   (bare array, no wrapper)
```
