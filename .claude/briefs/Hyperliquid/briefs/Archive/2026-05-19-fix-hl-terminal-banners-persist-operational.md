# Diagnosis: Hyperliquid terminal banners persist on http://localhost:8000/hyperliquid

**Track:** Hyperliquid  
**Date:** 2026-03-22  
**Reported symptom:** After a code change, the user expected red/orange/blue banners on the HL terminal to disappear. They remain: halted, stale signal, activity on other symbols, etc.

**Verdict (read first):** This is **not a regression in the application**. Banners reflect **current Redis + agent state**. Clearing them requires **operations** (run agents, refresh feeds, clear kill switch), not another patch to the dashboard.

## Reproduction

1. Open `http://localhost:8000/hyperliquid` (Vite build served by FastAPI; same API as dev on `:5173`).
2. Observe banners unchanged until Redis/agents change.

**API (same payload the UI consumes):**

```bash
curl -s "http://localhost:8000/api/hl/bootstrap?symbol=BTC" | python -m json.tool
# Inspect: systemStatus, terminalHints
```

**Example observations (from one investigation):**

| Field | Example | Meaning |
|-------|---------|--------|
| `systemStatus.halted` | `true` | Feed stale and/or kill switch on |
| `systemStatus.hlFeedStale` | `true` | `hl:features:{symbol}:latest` missing or `updated_ts_ms` older than `HL_FEATURE_STALE_MS` (120_000 ms = **120 s**) |
| `systemStatus.warning` | `circuit_breaker_tripped (consecutive_rejects)` | Kill switch on; parenthetical comes from `hl:circuit_breaker:state.trip_reason` when kill reason is generic |
| `terminalHints` | `fills_on_other_symbols`, `stale_signal` | See table below |

**Redis checks:**

```bash
redis-cli GET hl:kill_switch
redis-cli GET hl:kill_switch:reason
redis-cli GET "hl:features:BTC:latest" | python -m json.tool
# Compare updated_ts_ms to int(time.time()*1000)
```

**Browser automation:** In some environments, MCP/browser cannot load `localhost`; use `curl` and `redis-cli` as above.

## Root cause

The last relevant **code** change only **enriched** the halt line: generic `circuit_breaker_tripped` → `circuit_breaker_tripped (consecutive_rejects)` when the circuit-breaker hash carries `trip_reason`. It does **not** reset `hl:kill_switch`, rewrite feature snapshots, or start processes.

Banners are **consistent with code** given typical stuck state:

| Banner / badge | Driven by | Why it appears |
|----------------|-----------|----------------|
| System halted | `systemStatus.halted` | `_hl_feed_stale()` **or** `hl:kill_switch == "1"` |
| Stale signal | `terminalHints` (`signalAgeSec` > `HL_STALE_SIGNAL_AGE_SEC`, 120 s) | Newest `hl:signals:{symbol}` stream entry has old `exchange_ts` |
| Activity on other symbols | `fills_on_other_symbols` | Metrics show fills globally but current symbol has no `hl:trade_log:*` rows (e.g. fills on ETH, UI on BTC) |
| HALTED badge | `automationStatus === 'halted'` | Same gate as `halted` |

**Operational cause:** HL **pipeline / TA / executor** are not keeping `hl:features:*:latest` and `hl:signals:*` fresh, and/or **kill switch stayed latched** after a circuit-breaker trip. Until that changes, the terminal **should** keep warning.

## Data flow trace

```
hl:features:BTC:latest.updated_ts_ms older than now by > HL_FEATURE_STALE_MS
  → _hl_feed_stale() → hlFeedStale, halted
hl:kill_switch == "1"
  → halted; warning from _hl_halt_warning() + Redis kill/CB fields
hl:signals:BTC latest exchange_ts very old
  → signalAgeSec → terminalHints stale_signal
GET /api/hl/bootstrap → HyperliquidTerminalView (faithful display)
```

## Affected files

- **None defective** — intended behavior in `src/dashboard_api/routes/hyperliquid.py`, `frontend/views/HyperliquidTerminalView.tsx`.
- Helpers: `_hl_feed_stale`, `_system_status`, `_hl_halt_warning`, `_terminal_hints`, `_latest_signal`.

## Suggested fix (operational)

1. **Start the HL stack** so features and signals update (e.g. `python scripts/run_hl.py` with `--use-pipeline` / `--use-ta-agent` / `--fully-decomposed` per your layout, or the Docker Compose service that runs HL agents).

2. **Confirm freshness** (optional): `updated_ts_ms` in `hl:features:BTC:latest` within the last ~2 minutes; new entries on `hl:signals:BTC` if TA is running.

3. **Clear kill switch** only when you accept risk and feeds are healthy:

```bash
redis-cli SET hl:kill_switch 0
redis-cli DEL hl:kill_switch:reason
# Optional — clean CB counters/trip flags:
redis-cli DEL hl:circuit_breaker:state
```

Or from Python: `HLKillSwitch(redis_ops).deactivate()` (see `src/risk/hl_kill_switch.py`).

**Do not** add an “ignore stale feed” mode for production trading without explicit product/risk sign-off; it hides real halt conditions.

## Regression test

- **N/A** — no incorrect code path. See `tests/unit/test_hl_dashboard_api.py::test_fix_hl_terminal_halted_stale_signals_cb_detail_in_warning` for the enriched halt **wording** when CB detail exists.

## Related concerns

- **Expectation management:** Deploying fixes does **not** reset Redis; terminal “errors” are often **persisted state**, not UI bugs.
- **DOC-010:** Kill switch persists after a CB trip; executor may return early while CB cooldown logic is unused — document for operators.

## /fix workflow note

This brief is a **diagnosis of correct behavior + ops recovery**. It is **not** input for `/fix` in the sense of “patch the repo to make banners disappear.” Use `/fix` only if you open a **new** brief that describes an actual logic defect with a failing test.
