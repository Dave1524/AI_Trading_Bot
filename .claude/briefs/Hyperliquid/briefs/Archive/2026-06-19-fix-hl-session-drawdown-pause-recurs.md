# Diagnosis: HL "Session paused (drawdown limit)" recurs and survives reboot + reset_hl_trading_halt.py
**Track:** Hyperliquid  **Date:** 2026-06-19
**Reported symptom:** On the VPS the terminal keeps showing "Session paused (drawdown limit)". Rebooting the VPS and running `reset_hl_trading_halt.py` did not clear it.

## TL;DR (two independent findings)
- **A — Operational gap (why it won't clear):** the banner is driven by the Redis key `hl:executor:paused`, which is set by the executor's *session-drawdown guard*. **Nothing in the reset tooling clears that key** — not `reset_hl_trading_halt.py`, not the `/hl/reset-halt` API, not the UI (the paused banner has `showReset: false`), and not an engine restart. The guard only ever *sets* the flag; it "auto-expires at 00:00 UTC". A reboot does nothing because Redis (Docker container `ai_trading_bot-redis-1`) persists across host reboots. The reset script clears `hl:kill_switch` + `hl:circuit_breaker:state` — a *different* mechanism. So the operator's documented reset path is a no-op for this banner.
- **B — Behavioral (why it trips in the first place, repeatedly):** the guard pauses when session equity drops `session_drawdown_pause_pct` (**2%** = **$200** on the default $10k capital) below the day's first-fill baseline. It keeps firing because the strategy is net-negative on fees/edge (documented: 2026-06-15 analysis net −$1.46 after $1.29 fees, ~0.4R/trade fee drag; n218 loss attribution). The guard is working as designed — the recurrence is a symptom of negative edge, not a guard bug.

## Reproduction
- Symptom text maps verbatim to `frontend/components/hyperliquid/SystemRibbon.tsx:77` → `'Session paused (drawdown limit)'`, shown only when `status.paused === true` **and** `status.halted === false` (halted is checked first, returns "Trading halted").
- `status.paused` ← `src/dashboard_api/services/hl/status.py:124` → `ops.string_get(hl_executor_paused()) == "1"` → key `hl:executor:paused`.
- Confirm live (VPS): `docker exec ai_trading_bot-redis-1 redis-cli GET hl:executor:paused` → `"1"`, and `... TTL hl:executor:paused` → seconds remaining to 00:00 UTC.
- Note: because the paused banner requires `halted === false`, the kill switch was almost certainly **not** set — which is exactly why `reset_hl_trading_halt.py` (kill-switch + CB only) had no effect.

## Root cause
**A.** `reset_hl_trading_halt.py` (`scripts/reset_hl_trading_halt.py:37-38`) calls only `HLKillSwitch.deactivate()` + `HLCircuitBreaker.reset()`. The `/hl/reset-halt` route does the same. Neither touches `hl:executor:paused`. The guard's own docstring (`src/agents/hl_executor_agent.py:2125`) states it "Never clears the flag explicitly — it auto-expires at midnight UTC." The UI never offers a reset for it (`SystemRibbon.tsx:80` `showReset: false`). Net: once set, the only clears are `DEL hl:executor:paused` or the 00:00-UTC TTL.

**A (restart subtlety).** On restart `_realized_pnl_usd` resets to `0.0` (`hl_executor_agent.py:216`, not rehydrated) but the **session baseline is rehydrated for the same UTC day** (`_load_persisted_baseline_if_same_day`, `:2099`). The guard never *clears* the existing flag, so a restart leaves the stale `"1"` in Redis regardless of current equity → banner stays lit until DEL or midnight.

**B.** `_session_drawdown_guard()` (`hl_executor_agent.py:2121-2148`) runs every executor cycle (`:515`). It sets `hl:executor:paused="1"` when `baseline_equity - session_equity >= session_drawdown_pause_pct * capital_usd` = `0.02 * 10_000 = $200`. Baseline = session equity at the first fill of the UTC day (`:2076`). With net-negative edge/fee drag, the book reaches −$200 within a session most days → daily auto-pause.

## Data flow trace
```
executor cycle (:515)
  → _session_drawdown_guard() (:2121)
      drawdown = baseline_equity - session_equity   [baseline = first-fill equity, :2085]
      if drawdown >= 0.02 * capital ($200 on $10k):
          SET hl:executor:paused = "1"  TTL→00:00 UTC   (:2136)   ← never cleared by code
  → HLRiskAgent reads hl:executor:paused, vetoes all new entries
  → status.py build_system_status reads hl:executor:paused → status.paused=true (:124)
  → /hl/status → SystemRibbon → "Session paused (drawdown limit)" (:77)

reset_hl_trading_halt.py / /hl/reset-halt:
  clears hl:kill_switch + hl:circuit_breaker:state  ← DIFFERENT keys, does NOT clear hl:executor:paused  (BROKEN expectation)

VPS reboot:
  Redis (Docker ai_trading_bot-redis-1) persists hl:executor:paused  ← reboot is a no-op  (BROKEN expectation)
```

## Affected files
- `src/agents/hl_executor_agent.py:2121-2148` — `_session_drawdown_guard`; sets but never clears `hl:executor:paused`.
- `scripts/reset_hl_trading_halt.py:37-38` — operator reset clears kill-switch + CB only; gap: does not clear the session pause or re-baseline.
- `src/dashboard_api/routes/hyperliquid.py` — `/hl/reset-halt` route mirrors the script (same gap).
- `frontend/components/hyperliquid/SystemRibbon.tsx:74-81` — paused banner has `showReset: false`; operator has no UI clear.
- `src/risk/hl_default_risk_config.py:14` — `session_drawdown_pause_pct: 0.02` (the $200 trip on $10k).
- `src/dashboard_api/services/hl/status.py:124` — surfaces `status.paused`.

## Suggested fix (operational gap — the genuinely fixable part)
1. **Make the reset path clear the session pause + re-baseline.** In `reset_hl_trading_halt.py` and the `/hl/reset-halt` route, also `DEL hl:executor:paused` and `DEL hl:executor:session_baseline` so the next fill re-baselines at current equity (otherwise a same-day clear can immediately re-pause). This makes the documented operator action actually resolve the banner.
2. **Give the paused banner a Reset button.** `SystemRibbon.tsx` paused spec → `showReset: true`, wired to the (now pause-aware) reset endpoint.
3. **Decide the policy for B (separate from the bug).** A 2% same-day pause that latches until 00:00 UTC is aggressive when the engine is in paper and net-negative; either (a) accept it as a working guardrail and stop treating the banner as an error, or (b) tie resumption to the existing edge work rather than manual clears. Do **not** simply widen the threshold to silence it — that hides the negative edge.

## Immediate operator clear (no code change)
```
# on the VPS
docker exec ai_trading_bot-redis-1 redis-cli DEL hl:executor:paused hl:executor:session_baseline
sudo systemctl restart hl-trading-bot   # re-baselines at current equity on next fill
```
Or do nothing and it auto-clears at the next 00:00 UTC.

## Regression test
- `tests/unit/test_reset_hl_trading_halt.py` (or HL reset route test) — assert that after the reset, `hl:executor:paused` and `hl:executor:session_baseline` are both absent.
- `tests/unit/test_hl_executor_session_drawdown.py` — assert the guard sets `hl:executor:paused` at exactly `0.02*capital` drawdown, and (new) that the reset path clears it.

## Related concerns
- **This is fundamentally a symptom of negative edge.** The recurrence won't stop until the strategy clears cost. See existing briefs / memory: edge-vs-cost gate (`edge_vs_cost_*` config, already shipped-but-loose), n218 loss attribution, dual-engine fee-drag incident, 2026-06-15 trade analysis. The pause is correctly protecting capital.
- Capital base is hardcoded default `--capital 10000` in `scripts/run_hl.py:370` — confirm the VPS engine is started with the intended capital (the $200 trip scales with it).
