# Brief: HL-PR-15 Documentation Cleanup + HL-PR-09 Registration
**Spec:** N/A  **Date:** 2026-03-10

## Acceptance Criteria

1. DOC-004 §5 Implementation Log contains a complete HL-PR-09 entry with: date, spec, what was built, files created, deviations, and test count.
2. DOC-010 Snag List moves item #23 (setup_logging silent) and item #35 (ta_agent working-tree failures) from Open to Resolved, each with a resolution note and date.
3. `memory/interfaces.md` contains complete public interfaces for all four HL-PR-09 modules: `HLRiskLimits`, `HLKillSwitch`, `HLCircuitBreaker`, `compute_size` (hl_sizing), plus the three Redis keys they added (`hl_kill_switch`, `hl_kill_switch_reason`, `hl_circuit_breaker_state`).
4. Backlog at `.claude/briefs/Hyperliquid/PR's/backlog.md` reflects current status: HL-PR-06 through HL-PR-14 all marked Done with completion date.
5. No code changes — docs and memory only.

## Files to Modify

- `Docs/DOC-004-Development_Plan.md` — append HL-PR-09 row to §5 Implementation Log table
- `Docs/DOC-010-Snag_List.md` — move items #23 and #35 from Open table to Resolved table
- `/Users/davehamelink/.claude/projects/-Users-davehamelink-dev-AI-Trading-Bot/memory/interfaces.md` — append HL-PR-09 interface section after the `monitoring/__init__.py` block
- `.claude/briefs/Hyperliquid/PR's/backlog.md` — update Status column for HL-PR-06 through HL-PR-14

## Files to Create

None.

## New Interfaces (to add to memory/interfaces.md)

```
## risk/hl_limits.py  [HL-PR-09/2026-03-10]
@dataclass(frozen=True) RiskDecision(approved: bool, reason: str)

HLRiskLimits(config: dict)
  # Config keys: daily_loss_cap_pct (default 0.03), max_position_pct (default 0.05),
  #              max_total_exposure_pct (default 0.20)
  .check_daily_loss(realized_pnl_usd: float, capital_usd: float) → RiskDecision
    # approved=False + reason="daily_loss_cap" if realized_pnl <= -(daily_loss_cap_pct * capital)
  .check_position_size(size_usd: float, capital_usd: float) → RiskDecision
    # approved=False + reason="position_too_large" if size_usd > max_position_pct * capital
  .check_exposure(open_positions: list, new_size_usd: float, capital_usd: float) → RiskDecision
    # approved=False + reason="exposure_limit" if total > max_total_exposure_pct * capital
  NOTE: all methods are fail-safe — never raise; default approved=True on unexpected error

---

## risk/hl_kill_switch.py  [HL-PR-09/2026-03-10]
HLKillSwitch(redis_ops: RedisOperations)
  .activate(reason: str) → None    # string_set(hl:kill_switch, "1"); string_set(hl:kill_switch_reason, reason)
  .deactivate() → None              # string_set(hl:kill_switch, "0")
  .is_active() → bool               # string_get(hl:kill_switch) == "1"; default False on error
  .get_reason() → str | None        # string_get(hl:kill_switch_reason)

---

## risk/hl_circuit_breakers.py  [HL-PR-09/2026-03-10]
HLCircuitBreaker(redis_ops: RedisOperations, config: dict)
  # Config keys: cooldown_sec (default 300), max_consecutive_rejects (default 5),
  #              max_slippage_breaches_in_window (default 3)
  # State stored in Redis hash hl:circuit_breaker:state; persists across restarts
  .is_tripped() → bool              # True if trip_reason set and not yet cooled down
  .record_reject() → None           # increments consecutive_rejects; trips if >= max
  .record_success() → None          # resets consecutive_rejects to 0
  .record_slippage_breach() → None  # appends timestamp to slippage_history; trips if >= max in window
  .record_ws_disconnect() → None    # appends timestamp to ws_disconnect_times; trips if >= 3 in 60s
  .reset() → None                   # clears all state fields in Redis hash
  NOTE: all methods fail-safe; auto-reset after cooldown_sec on is_tripped() check

---

## risk/hl_sizing.py  [HL-PR-09/2026-03-10]
compute_size(signal: Signal, capital_usd: float, atr: float | None, config: dict) → float
  # Signal protocol: requires .price: float
  # Formula: raw_size = (risk_pct * capital) / (k_atr * atr * price); capped at capital * max_position_pct
  # Returns 0.0 if atr is None/<=0, price<=0, or on any error
  # Config keys: risk_pct (default 0.01), k_atr (default 2.0), max_position_pct (default 0.05)

---

## redis_layer/keys.py additions  [HL-PR-09/2026-03-10]
hl_kill_switch() → str              # hl:kill_switch ("1"=active, "0"=inactive)
hl_kill_switch_reason() → str       # hl:kill_switch_reason (human-readable string)
hl_circuit_breaker_state() → str    # hl:circuit_breaker:state (hash with state fields)
```

## HL-PR-09 DOC-004 Log Entry

Add this row to the §5 Implementation Log table after the HL-PR-08 row:

```
| 2026-03-10 | HL-PR-09 | N/A | HL Risk Engine Hard Gates + Kill Switch + Circuit Breakers + Position Sizing: `RiskDecision` frozen dataclass; `HLRiskLimits` (daily_loss_cap, position_size, exposure gates); `HLKillSwitch` (Redis-persisted, activate/deactivate/is_active/get_reason); `HLCircuitBreaker` (consecutive-rejects gate, slippage-breach gate, WS-disconnect gate, auto-reset after cooldown); `compute_size` (stop-distance sizing: risk_pct * capital / k_atr / atr / price, capped at max_position_pct); 3 Redis keys: hl_kill_switch, hl_kill_switch_reason, hl_circuit_breaker_state | Created: `src/risk/hl_limits.py`, `src/risk/hl_kill_switch.py`, `src/risk/hl_circuit_breakers.py`, `src/risk/hl_sizing.py`, `tests/unit/test_hl_risk.py` | All state fail-safe (never raise); HLCircuitBreaker state persists to Redis hash so trips survive process restarts; tick_size=0.01 still hardcoded in meta.py (tracked separately) | Tests pass (count included in wip commit; verify with `make test-hl`) |
```

## DOC-010 Resolutions

Move item **#23** from Open to Resolved:
- Resolution: `setup_logging()` called in `scripts/run_agent.py`; committed in wip:HL-sprint
- Date: 2026-03-10

Move item **#35** from Open to Resolved:
- Resolution: `ta_agent.py` and `ta_signal_builder.py` changes committed in wip:HL-sprint; tests pass
- Date: 2026-03-10

## Test Plan

None — docs-only PR. After applying, run `make test-hl` to confirm no regressions.

## Do Not Touch

- Any source files in `src/`
- Any test files in `tests/`
- `config/defaults.yaml`

## Pre-conditions / Notes

- HL-PR-09 code is committed in the wip commit (2026-03-10)
- The three HL Redis key functions (hl_kill_switch, hl_kill_switch_reason, hl_circuit_breaker_state) are already in `src/redis_layer/keys.py` lines ~165–180
- Snag #23 fix: `run_agent.py` already imports and calls `setup_logging()` — confirmed with grep
- Snag #35 fix: `ta_agent.py` changes committed — tests should pass with `make test`
