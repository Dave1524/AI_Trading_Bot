# Diagnosis: HL mean-reversion whipsaw churn — same-side re-entry every cycle
**Track:** Hyperliquid  **Date:** 2026-06-09
**Reported symptom (issue B):** After Codex's restart-staleness fix (`1175ba9`), the bulk of "lots of orders" remains: the mean-reversion strategy re-enters ~every second on fresh data, producing open→FULL_EXIT round-trips while price oscillates on the VWAP band. Staleness guard does not touch this. Needs a strategy-side entry cooldown / min-hold / hysteresis — Dave wants a steer on policy + numbers.

## Reproduction (read-only — evidence from pre-reset backup)
Live `data/hl_trading.db` was wiped by the paper-state reset; today's pre-fix backup holds the churn:
```bash
DB=data/backups/hl_trading_pre_replay_fix_20260609T170148Z.db
sqlite3 -header -column "$DB" \
  "SELECT exit_reason, COUNT(*) n, round(AVG(time_in_trade_sec),1) avg_hold_s, round(AVG(realized_R),3) avg_R \
   FROM hl_trade_journal GROUP BY exit_reason ORDER BY n DESC;"
```
Result:

| exit_reason | n | avg_hold_s | avg_R |
|---|---|---|---|
| reversal_signal | **169** | **5.6** | **0.004** |
| stop_hit | 2 | 13.9 | **4.028** |

Hold-time buckets: **166 / 171 trades held 0–2 s.** Recent 20 closes are all `ETH/BTC LONG … reversal_signal`, R≈0, hold 1.0 s, `setup_id=hl_mean_reversion` — i.e. the **same side reopened and closed every single second**. The 2 trades allowed to breathe (~14 s, stop_hit) earned +4 R each; the one reversal that held 928 s earned +0.68 R. The churn is **not** directional flip-flop — it is the *same* position being torn down and rebuilt each cycle, banking ~0 R while paying slippage.

## Root cause (two compounding defects)

**1. The strategy is a pure stateless function that re-fires every 1 s cycle.**
`MeanReversionStrategy.on_bar(features)` ([mean_reversion.py:45](src/strategy/mean_reversion.py:45)) returns a LONG signal *whenever* `current_px < vwap_1m - z*atr` and imbalance confirms. It has no notion of position, last-entry time, or hold duration (`BaseStrategy` is stateless by contract — [base.py:42](src/strategy/base.py:42)). `HLTAAgent` re-evaluates on every new feature snapshot at a **1-second cadence** ([hl_ta_agent.py:95](src/agents/hl_ta_agent.py:95) `_get_cycle_interval_sec → 1.0`; [:123](src/agents/hl_ta_agent.py:123) `run_cycle`). So while price sits just outside a quiet VWAP band, it emits the *same-side* signal once per second indefinitely. The existing position-aware logic ([hl_ta_agent.py:177](src/agents/hl_ta_agent.py:177) `_read_open_position_side`) only raises the threshold for **contrarian** (opposite-side) signals — it does **not** suppress a signal that agrees with the open position.

**2. The executor treats EVERY new fill as a reversal — even same-side — and has no min-hold or cooldown.**
This is the churn *amplifier* and the right place to fix it. `_apply_fill` ([hl_executor_agent.py:339](src/agents/hl_executor_agent.py:339)) calls `_close_existing_for_reversal` **unconditionally** ([:380](src/agents/hl_executor_agent.py:380)):
```python
def _close_existing_for_reversal(self, sym, fill_px):
    pos = self._open_positions.get(sym)
    if pos is None:
        return
    self._realize_pnl(pos, fill_px)
    self._lifecycle.transition(pos, TradeLifecycle.FULL_EXIT)
    self._close_journal_entry(sym, exit_px=fill_px, exit_reason="reversal_signal")  # <- even when pos.side == signal.side
    ...
```
There is **no check** that the incoming signal's side differs from the open position, and **no minimum hold time**. So a same-side re-fire = realize the old position (~0 PnL after 1 s), record a fake `reversal_signal` exit, reopen identical position. The entry loop `_consume_and_execute` ([:231](src/agents/hl_executor_agent.py:231)) processes every approved entry with no per-symbol throttle. Contrast Polymarket, which *does* throttle re-trades per cycle via the `executor:last_trade:{market_id}` TTL marker ([market_processor.py:194](src/executor/market_processor.py:194)) — **the HL path has no equivalent.**

## Data flow trace
```
features (fresh, 1 s cadence)
  → MeanReversionStrategy.on_bar  → LONG signal EVERY cycle (no position/time state)        [TRIGGER]
  → HLTAAgent publishes to hl:signals          (no same-side / cooldown suppression)
  → HLRiskAgent approves → hl:risk_approved     (staleness guard fixed in 1175ba9; no churn gate)
  → HLExecutorAgent._consume_and_execute        (no per-symbol throttle)
  → _apply_fill → _close_existing_for_reversal  → closes SAME-side pos as "reversal_signal"  [AMPLIFIER]
                                                → reopens identical pos → repeats next second
```
Stop / target / failure-safe exits are a **separate path** (`_close_position` [:605](src/agents/hl_executor_agent.py:605) → exit_reason `stop_hit`/`target_hit`/`flatten`), independent of `_close_existing_for_reversal`. **A min-hold gate on the reversal path will NOT block protective stops** — the SPEC-009 stop guarantee stays intact.

## Affected files
- `src/agents/hl_executor_agent.py:339` (`_apply_fill`) — calls reversal-close unconditionally; **primary fix site**.
- `src/agents/hl_executor_agent.py:380` (`_close_existing_for_reversal`) — closes any open position on a new fill regardless of side/age; the amplifier.
- `src/agents/hl_executor_agent.py:231` (`_consume_and_execute`) — entry loop; the guard belongs here, before the paper fill (~line 303).
- `src/risk/hl_default_risk_config.py:12` (`DEFAULT_HL_RISK_CONFIG`) — home for new tunables; already passed to the executor as `risk_config` ([run_hl.py:174](scripts/run_hl.py:174)).
- `src/strategy/mean_reversion.py:45` — stateless root trigger (context, not the fix site).
- `src/agents/hl_ta_agent.py:95` / `:123` — 1 s re-evaluation cadence sets the re-fire rate.

## Suggested fix — STEER ON POLICY + NUMBERS

**Where:** Enforce in the **executor**, not the strategy. The executor is the only place that owns authoritative position state (`self._open_positions[sym]` with `pos.side` and `pos.filled_ts`, already set [:404–412](src/agents/hl_executor_agent.py:404)) and is where the close+reopen actually happens. A strategy-layer cooldown alone would (a) break the intentional stateless `on_bar` contract, (b) still leave the same-side reversal mechanic in place, and (c) not see fills. Add a single guard method (e.g. `_should_apply_signal(signal) -> bool`) called at the top of the entry-loop body in `_consume_and_execute`, before `paper_sim.fill`. A blocked signal must `continue` **without** `record_reject()` (it is an intentional skip, not a reject — a reject would trip the circuit breaker); optionally bump a new `churn_suppressed_total` metric.

Three layers, ranked by impact. **Recommendation: ship (1) + (2); add (3) only if churn persists.**

**(1) Same-side dedup — MANDATORY. Kills ~95 % of the churn. Near-zero risk.**
If an open position exists for the symbol and `pos.side == signal.side`, **skip the signal entirely** (no fill, no close, no reopen). The position keeps running under its existing stop/target. A same-side signal carries no new information — you are already in that trade, and sizing is fixed so there is nothing to add. The evidence is unambiguous: every recent churn close is same-side LONG, so this one change alone collapses 169 fake reversals to a handful.

**(2) Min-hold before reversal — DO THIS. `min_hold_sec = 30`.**
If an open position exists, the new signal is the **opposite** side, **and** `time.time() - pos.filled_ts < min_hold_sec`, **drop the reversal** (keep the position; let stop/target manage the exit). Gate lives **only** on the `_close_existing_for_reversal` path — `stop_hit`/`target_hit`/`flatten` via `_close_position` are never blocked, so the protective-stop guarantee is untouched.
*Number rationale:* the data cleanly separates noise (1–2 s holds, R≈0) from signal (stop_hits at ~14 s = +4 R; the one real reversal at 928 s = +0.68 R). For mean-reversion against a 1-minute VWAP band, a genuine reversion takes tens of seconds to minutes, so 30 s sits above the noise floor without stranding real trades. **Start at 30 s; 30–60 s is the safe band** — raise toward 60 s if monitoring still shows sub-minute round-trips.

**(3) Post-exit entry cooldown — OPTIONAL hard rate cap. `entry_cooldown_sec = 30` (default off to start).**
After any close, record `last_exit_ts[sym]`; block new entries for that symbol until `entry_cooldown_sec` elapses. This is Dave's "min 30–60 s between entries" idea. With (1)+(2) in place it is mostly redundant. Real trade-off: a post-`stop_hit` cooldown makes you sit out 30 s after a stop — usually good in chop, but it can miss a fast *genuine* reversal. So **leave it at 0 initially** and enable (30 s) only if churn survives (1)+(2).

All knobs go in `DEFAULT_HL_RISK_CONFIG` (`min_hold_sec`, `entry_cooldown_sec`, default-safe to `0`/disabled if absent so existing tests are unaffected), tunable without code changes — mirrors how `cooldown_sec`, `k_atr`, etc. already live there.

> On "hysteresis": in this architecture the strategy does **not** emit its own exits (the executor reverses/stops/targets), so a classic two-band hysteresis would require re-architecting the strategy to drive exits. Given the current design, **same-side dedup + min-hold is the equivalent of hysteresis** and is the right scope for this fix.

## Regression test
- `tests/unit/test_hl_executor_lifecycle.py` (or new `tests/unit/test_hl_executor_churn_guard.py`):
  - same-side approved signal on an open position → **no** close/reopen: `_open_positions[sym]` unchanged, no new journal `reversal_signal` row, `fills_total` not incremented.
  - opposite-side signal with `pos` age `< min_hold_sec` → reversal **suppressed**, position retained.
  - opposite-side signal with `pos` age `>= min_hold_sec` → reversal **proceeds** (existing behaviour preserved).
  - `stop_hit` / `target_hit` / `flatten` fire **regardless** of `min_hold_sec` (protective path unaffected).
  - (if (3) implemented) entry within `entry_cooldown_sec` of last exit → suppressed; after → allowed.
  - Blocked signals do **not** call `record_reject()` / must not trip the circuit breaker.

## Related concerns (→ DOC-010)
- **Journal/attribution contamination:** 169 fake `reversal_signal` rows at R≈0 drag the strategy's *measured* edge to ~0 and bury the genuinely profitable longer holds. Historical rows stay polluted post-fix; attribution stats on `hl_mean_reversion` before today are unreliable.
- **Weak range gate:** `MeanReversionStrategy` uses `adx_1m` as a proxy for 15 m ADX (HL-PR-06 gap, noted in [mean_reversion.py:60](src/strategy/mean_reversion.py:60)) — the range-regime filter is looser than intended and lets the strategy fire in marginal regimes, feeding the over-firing. Worth a follow-up.
- **No HL re-trade throttle parity:** Polymarket has `executor:last_trade:{market_id}`; HL has nothing equivalent. The cooldown (layer 3) closes this gap if adopted.
