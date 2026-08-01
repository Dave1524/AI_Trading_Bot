# Diagnosis: Hyperliquid terminal shows halted, stale signal, and cross-symbol fills hint

**Track:** Hyperliquid  
**Date:** 2026-03-22  
**Reported symptom:** Terminal shows red “System halted” with `circuit_breaker_tripped`, orange “Stale signal” (~153k s), and blue “Activity on other symbols” (paper fills on ETH while viewing BTC).

## Reproduction

1. Ensure Redis retains HL keys from a prior run (typical with Docker volume or long-lived `redis-server`).
2. Open [http://localhost:5173/hyperliquid](http://localhost:5173/hyperliquid) (or the app URL you use) with symbol **BTC**.
3. Observe badges: **HALTED**, **PAPER**, **REALTIME**; banners as in screenshot.

**Local Redis inspection (reproduced on investigator machine):**

```bash
redis-cli GET hl:kill_switch
redis-cli GET hl:kill_switch:reason
redis-cli HGETALL hl:circuit_breaker:state
redis-cli GET hl:features:BTC:latest   # check updated_ts_ms vs wall clock
redis-cli XRANGE hl:signals:BTC - + COUNT 1   # oldest entry
```

**Screenshot:** `assets/image-f31d6da0-75b1-474c-bdec-48e599cada89.png` (workspace assets path under Cursor project).

## Root cause

This is **mostly expected behavior from stopped agents plus persistent Redis state**, not a single UI bug.

### 1. “System halted” + message `circuit_breaker_tripped`

- The red banner comes from `systemStatus.halted` and `systemStatus.warning` in the bootstrap payload (`HyperliquidTerminalView` `safetyBanner` when `halted` is true).
- `_system_status()` sets `warning` to `hl:kill_switch:reason` when the kill switch string is `"1"`.
- `HLExecutorAgent` calls `kill_switch.activate("circuit_breaker_tripped")` whenever the circuit breaker is tripped or when handling rejects while tripped — the **stored reason is always the literal string** `circuit_breaker_tripped`, even if `hl:circuit_breaker:state` has a more specific `trip_reason` (e.g. `consecutive_rejects`).
- **Observed Redis:** `hl:kill_switch` = `1`, `hl:kill_switch:reason` = `circuit_breaker_tripped`, `hl:circuit_breaker:state` includes `trip_reason` = `consecutive_rejects`, `consecutive_rejects` = `5`.

So the halt is real: the executor **latched the kill switch** after five consecutive rejects (per CB state). The kill switch **does not auto-clear** when the circuit breaker cools down (`HLKillSwitch` requires explicit `deactivate()`).

### 2. “Stale signal” (~153k s)

- `_latest_signal()` sets `signalAgeSec` from the **newest** message on Redis stream `hl:signals:{symbol}`: `(now_ms - exchange_ts) / 1000`.
- `_terminal_hints()` appends a `stale_signal` hint when `signalAgeSec > HL_STALE_SIGNAL_AGE_SEC` (120 s).
- **Observed:** `hl:signals:BTC` still has entries whose `exchange_ts` is tens of hours behind wall clock because **`run_hl.py` (HL TA / pipeline stack) is not updating** that stream.

### 3. “Activity on other symbols” (ETH)

- `_terminal_hints()` emits `fills_on_other_symbols` when `hl:monitoring_metrics` reports `fills_total > 0`, the current symbol has **no** trades in `hl:trade_log:*` for that symbol, but **other** symbols have fill counts from the SCAN.
- **Interpretation:** Paper fills exist for **ETH** in Redis; viewing **BTC** correctly shows an informational hint to switch symbol. **Not an error.**

### 4. Why everything lines up

- `hl:features:BTC:latest` `updated_ts_ms` was **~153k s** behind wall clock at inspection — same order as the UI stale signal. The HL feature feed is considered stale after `HL_FEATURE_STALE_MS` (120 s) in `_hl_feed_stale()`, which also contributes to `halted` / `automationStatus: halted`.
- **Operational root cause:** The **Hyperliquid agent stack is not running** (or cannot reach Redis / exchange), so features and signals do not advance. The **kill switch left on** from the last CB trip keeps the system in “halted” until Redis is cleared or `deactivate()` runs.

## Data flow trace

```
hl:features:BTC:latest.updated_ts_ms (STALE: >120s old)
  → _hl_feed_stale() → halted + warning if kill not overriding
hl:kill_switch == "1"
  → _system_status() → halted, warning = hl:kill_switch:reason ("circuit_breaker_tripped")
hl:signals:BTC latest exchange_ts (STALE)
  → signalAgeSec huge → terminalHints stale_signal
hl:trade_log:* SCAN: fills for ETH, none for BTC + fills_total > 0
  → terminalHints fills_on_other_symbols
Frontend: HyperliquidTerminalView safetyBanner + terminalHints map
```

## Affected files (behavior reference — no code changes in diagnose)

- `src/dashboard_api/routes/hyperliquid.py` — `_system_status`, `_hl_feed_stale`, `_latest_signal`, `_terminal_hints`, `HL_FEATURE_STALE_MS`, `HL_STALE_SIGNAL_AGE_SEC`
- `frontend/views/HyperliquidTerminalView.tsx` — `safetyBanner`, terminal hint titles
- `src/agents/hl_executor_agent.py` — `kill_switch.activate("circuit_breaker_tripped")` on CB / rejects
- `src/risk/hl_kill_switch.py` — persistent kill switch until `deactivate()`
- `src/risk/hl_circuit_breakers.py` — CB trip on consecutive rejects; auto-reset only when `is_tripped()` is evaluated after cooldown

## Suggested fix (operational — for `/fix` if product change desired)

**To resume trading after intentional recovery:**

1. Start the HL stack with pipeline + agents (e.g. `scripts/run_hl.py` with the flags your setup uses, or the Docker compose service that runs HL).
2. After confirming feeds are healthy, **clear the kill switch** (choose one):
   - Application: call `HLKillSwitch.deactivate()` from a small admin path or REPL; or
   - Redis: `SET hl:kill_switch 0` and `DEL hl:kill_switch:reason` (and optionally reset `hl:circuit_breaker:state` if you want a clean CB slate).

**Optional product improvements (separate PR):**

- Surface `hl:circuit_breaker:state.trip_reason` in the terminal when kill reason is the generic `circuit_breaker_tripped`, so operators see `consecutive_rejects` vs slippage vs WS disconnects.
- Document in operator runbook: kill switch persists past CB cooldown; executor returns early when kill switch is on, so CB cooldown logic may not run until another component calls `is_tripped()`.

## Regression test

- `tests/unit/test_hl_dashboard_api.py` — extend or add a case asserting bootstrap `systemStatus.warning` prefers `kill_reason` and that `terminalHints` includes `stale_signal` when `hl:signals:{sym}` `exchange_ts` is older than `HL_STALE_SIGNAL_AGE_SEC` (fixtures already cover stale features for halt in part).

## Related concerns

- **UX:** “REALTIME” reflects SSE/connection to the API, not freshness of `hl:features` / `hl:signals` — can look contradictory when feeds are stale.
- **Stuck halt:** Kill switch + executor early-return can leave CB state and kill switch out of sync with CB auto-reset semantics; worth a short note in `Docs/DOC-010-Snag_List.md` if not already documented.
