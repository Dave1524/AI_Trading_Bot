# Diagnosis: Duplicate entries in HL Decisions tab

**Track:** Hyperliquid  **Date:** 2026-06-12
**Reported symptom:** Two identical EXIT.MANUAL "LONG partial close" rows appear in the Decisions tab at the same timestamp with matching R, size, and price.

## Root cause

When two `run_hl.py` stack instances were running simultaneously (a documented risk in CLAUDE.md), **both executor instances consumed the same entry from `hl:risk_approved:{symbol}` stream** (no consumer groups → both read every message). Each generated a distinct `trade_id` via `time.time_ns()` and wrote a separate `hl:trade_log:*` hash with identical signal data.

Later, when TP fills or partial closes fired, both executor instances processed the same event again → both called `_write_partial_exit_fact` on their respective trade hashes → two nearly-identical records now live in Redis permanently.

`scan_trade_logs()` picks up both records, `event_log()` calls `_partial_exit_event()` on each, and the Decisions tab renders two visually identical rows.

**Confirmed in Redis** — four confirmed duplicate pairs, all sharing `exchange_ts`:

```
hl_BTC_1781254898159728000  }  exchange_ts=1781254896149, fill_px=63450.0, partial_exit_pct=0.3
hl_BTC_1781254897763523094  }

hl_ETH_1781255060597529000  }  exchange_ts=1781255059..., partial_exit_pct=0.3
hl_ETH_1781255060131331419  }

hl_BTC_1781191113691110000  }  exchange_ts=1781191112034, fill_px=62627.0, partial_exit_pct=0.4
hl_BTC_1781191113502779963  }

hl_BTC_1781193399471417590  }  exchange_ts=1781193398752, fill_px=62616.0, partial_exit_pct=0.4
hl_BTC_1781193400104409000  }
```

## Data flow trace

```
hl:risk_approved:BTC  (stream)
  → Executor A reads entry E1  (OK)
  → Executor B reads entry E1  (OK — no consumer groups, both see every message)
  → A: trade_id = hl_BTC_<ns_A>, write hl:trade_log:hl_BTC_<ns_A>  (OK)
  → B: trade_id = hl_BTC_<ns_B>, write hl:trade_log:hl_BTC_<ns_B>  (DUPLICATE)
      ↓
  Both hashes have same exchange_ts, fill_px, size
      ↓
  _bank_tranche() or partial_close() fires on both:
    → both call _write_partial_exit_fact → each hash gets partial_exit_ts, pct, px
      ↓
  scan_trade_logs() → both records returned
  event_log() → _partial_exit_event() × 2 (same display fields, different ts by ~350ms)
  TerminalDock:38 filter(kind==='exit') → both pass
  DecisionRow renders two identical-looking rows
```

## Affected files

- `src/agents/hl_executor_agent.py:625` — `trade_id = f"hl_{sym}_{time.time_ns()}"` — unique per-instance, no dedup guard before writing
- `src/agents/hl_risk_agent.py:442` — risk-agent dedup exists but only prevents duplicate *approvals*; executor-level dedup is absent
- `src/dashboard_api/services/hl/fills.py:125` — `scan_trade_logs()` returns duplicate trade records without dedup
- `src/dashboard_api/services/hl/snapshot_views.py:221` — `event_log()` emits both `_exit_event` and `_partial_exit_event` for a partial-then-full-close trade (Bug 2)

## Two independent display bugs

### Bug 1 (primary — causes the identical screenshot duplicates)
Duplicate `hl:trade_log:*` records from past double-executor runs. Permanent until those Redis keys are deleted or the display layer deduplicates.

### Bug 2 (secondary — would appear even with one executor)
A trade that was partially closed AND then fully closed with `manual_close` produces **two** `kind="exit"` events per trade:
- `_exit_event()` → kind="exit", title="LONG manual close"
- `_partial_exit_event()` → kind="exit", title="LONG partial close"

Both pass the `e.kind === 'exit'` filter in `TerminalDock.tsx:38`. The trade appears twice in Decisions with different titles.

## Suggested fixes

### Fix A — Executor-level fill dedup (prevents recurrence, does NOT fix existing Redis state)

In `hl_executor_agent.py`, before `_open_positions[sym] = pos` is written (around line 618), add a dedup guard:

```python
# guard: one fill per (symbol, side, exchange_ts) per 1-hour window
_dedup_member = f"{sym}|{signal.side}|{int(signal.timestamp_ms or 0)}"
_dedup_key = hl_dedupe("executor_fill", sym)
if not self.redis_ops.set_add(_dedup_key, _dedup_member):
    logger.info("[hl_executor] Duplicate fill suppressed for %s ts=%s", sym, signal.timestamp_ms)
    return
self.redis_ops.set_ttl(_dedup_key, 3600)
```

### Fix B — Display-layer dedup (fixes existing stale Redis state immediately)

In `fills.py:scan_trade_logs()`, after building the trades list, collapse duplicates before returning:

```python
# Collapse twin records from past double-executor runs:
seen_fills: set[tuple] = set()
unique_trades: list[dict[str, Any]] = []
for t in trades:
    key = (t["symbol"], t["fillPrice"], round(t["size"], 8))
    if key not in seen_fills:
        seen_fills.add(key)
        unique_trades.append(t)
trades = unique_trades
```

### Fix C — Bug 2: skip partial event when trade is also fully closed

In `snapshot_views.py:event_log()`, change the current loop body from emitting both events to an elif pattern:

```python
exit_ev = _exit_event(trade, symbol)
partial_ev = _partial_exit_event(trade, symbol)
if exit_ev is not None:
    events.append(exit_ev)
    # Full exit supersedes the partial — don't also add partial to Decisions
elif partial_ev is not None:
    events.append(partial_ev)
```

## Regression tests

- `tests/unit/test_hl_executor_agent.py::test_duplicate_fill_suppressed` — call fill handler twice with the same `exchange_ts`; assert only one `hl:trade_log:*` key exists
- `tests/unit/test_hl_snapshot_views.py::test_event_log_no_duplicate_exits_for_partial_then_full_close` — trade with both `partialExitTs` and `exitReason=manual_close` → Decisions list has exactly one item for the trade

## Recommended action

1. **Ship Fix B + Fix C today** — display-only, no executor change; fixes both existing stale Redis duplicates and Bug 2.
2. **Ship Fix A in a follow-up** — executor dedup guard; pair with the consumer-group durability work (`project_hl_signal_consumer_durability.md`).

## Related concerns

- The underlying executor stream consumption has no consumer group. Without it, any restart or duplicate stack will re-create this problem. Fix A is a band-aid until consumer groups land.
- Four duplicate BTC trade pairs inflate fill counts and R totals in attribution queries. Consider running `clean_hl_paper_state.py` to remove the lower-filled_ts member of each duplicate pair, or add a one-time migration.
