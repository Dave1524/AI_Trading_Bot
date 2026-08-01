# Diagnosis: TP Ladder Not Visible in UI — Runner Mode Opaque After All Tranches Fill

**Track:** Hyperliquid  **Date:** 2026-06-12
**Reported symptom:** ETH position appears to have reached its take-profit target, but the UI shows no TP targets defined — user cannot tell if TP1/TP2/TP3 were set or whether they fired.

---

## What Actually Happened (confirmed from Redis)

The ETH LONG entered at 1671.10. The executor had TWO TP rungs defined:
- TP1: 1672.80 (30% of position)
- TP2: 1674.60 (30% of position)
- Runner: 40% remaining, no fixed target

**Both TPs fired.** `tranches_filled = 2` in `hl:executor:positions` and both trade-log hashes confirm `partial_exit_reason: tp2_fill`. The remaining 40% runner is active with stop ratcheted to TP1 (1672.80). The engine auto-closed this residual (the "Close position applied by the engine" toast is a ToastAck for a completed intent — not a proposal).

The UI shows nothing about any of this. It displays "0 = trail-" in the Set Target field and renders the price ladder with no Target rung at all.

---

## Root Cause

Three-layer visibility gap — the TP plan is never forwarded from executor → API → schema → UI:

### Layer 1 — `position_metrics.py:managed_fields()` drops the ladder

`src/dashboard_api/services/hl/position_metrics.py:37–43`

```python
target_px = _positive_or_none(safe_float(record.get("target_px")))
...
"targetPx": target_px,
```

`target_px` is the executor's SINGLE next-pending-rung field. After all tranches fill, `_next_pending_target_px()` returns `0.0` (executor `hl_executor_agent.py:924–927`). `_positive_or_none()` converts `0.0` → `None`. So `targetPx` is `null` in the API response when the runner is active.

The full TP plan — `tp_targets_px`, `tranches_filled`, `tp_fractions`, `runner_fraction` — exists in the `hl:executor:positions` record but is never read by `managed_fields()` and never included in the returned dict.

### Layer 2 — `hlPositionStateSchema` has no TP ladder fields

`frontend/schemas/hyperliquid.ts:104–140`

```typescript
stopPx: z.number().nullish(),
targetPx: z.number().nullish(),   // single value only
```

No `tpTargetsPx`, `tranchesFilled`, `tpFractions`, or `runnerFraction` fields exist. Even if the API sent them, the schema would strip them.

### Layer 3 — `buildLadderRungs()` renders nothing when `targetPx` is null

`frontend/components/hyperliquid/positionLadder.ts:24–26`

```typescript
if (position.targetPx != null) {
  priced.push(_rung('target', 'Target', position.targetPx, ...))
}
```

No `targetPx` → no target rung → the ladder shows only MARK / ENTRY / STOP. There is no "runner mode" indicator anywhere.

---

## Data Flow Trace

```
hl:executor:positions["ETH"]["tp_targets_px"] = [1672.80, 1674.60]
                              ["tranches_filled"] = 2
                              ["runner_fraction"] = 0.4
                              ["target_px"] = 0.0   (← _next_pending_target_px returns 0 when exhausted)
         ↓
position_metrics.managed_fields()
  reads only target_px → _positive_or_none(0.0) → None
  NEVER reads tp_targets_px / tranches_filled / tp_fractions / runner_fraction
         ↓
API response: { "targetPx": null, ... }   (all other TP fields absent)
         ↓
frontend schema: strips unknown fields, validates targetPx as null
         ↓
buildLadderRungs(): targetPx == null → no Target rung rendered
         ↓
UI: ladder shows MARK/ENTRY/STOP only; Set Target shows "0 = trail-"
```

**Break point:** `position_metrics.py` — the four TP ladder fields are present in the executor record but never forwarded.

---

## Secondary Issue: Duplicate Decisions Entries

The Decisions tab shows two identical "EXIT.MANUAL LONG partial close 30% · +1.81R · 0.0054 @ 1674.60" entries at 11:15:06.

**Cause:** Two separate trade log hashes exist for this position:
- `hl:trade_log:hl_ETH_1781255060131331419` — the main position hash (`partialExitTs: 1781255706962`)
- `hl:trade_log:hl_ETH_1781255060597529000` — a partial-fill snapshot hash (`partialExitTs: 1781255706568`)

Both have `partial_exit_reason: tp2_fill`. The `snapshot_views.event_log()` function iterates `trades[:8]` from the trade-log query and calls `_partial_exit_event()` on each — generating two events for the same physical TP fill because both hashes appear in the query results.

The event ID in `_partial_exit_event()` is `f"pexit-{trade['tradeId']}-{ts}"` which should be unique — but the two hashes have different `trade_id` values (`1781255060131331419` vs `1781255060597529000`), so both IDs are unique and both render.

---

## Affected Files

- `src/dashboard_api/services/hl/position_metrics.py:37–43` — must also read and forward `tp_targets_px`, `tranches_filled`, `tp_fractions`, `runner_fraction`
- `frontend/schemas/hyperliquid.ts:104–140` — add `tpTargetsPx`, `tranchesFilled`, `tpFractions`, `runnerFraction` to `hlPositionStateSchema`
- `frontend/components/hyperliquid/positionLadder.ts:22–26` — render individual TP rungs (TP1, TP2, …) with a "filled" vs "pending" visual state; show runner chip when all tranches exhausted
- `frontend/components/hyperliquid/PriceLadder.tsx` — add rung kinds `tp1`, `tp2`, `tp3` or a generic `tp` with tranche index; indicate which have fired (greyed / strikethrough / checkmark)

---

## Suggested Fix

### Step 1 — `position_metrics.py:managed_fields()`

Add four fields to the returned dict:

```python
tp_targets_px = record.get("tp_targets_px") or []
tp_fractions = record.get("tp_fractions") or []
tranches_filled = int(record.get("tranches_filled") or 0)
runner_fraction = safe_float(record.get("runner_fraction"))

return {
    ...existing fields...,
    "tpTargetsPx": [float(t) for t in tp_targets_px],
    "tpFractions": [float(f) for f in tp_fractions],
    "tranchesFilled": tranches_filled,
    "runnerFraction": runner_fraction,
}
```

### Step 2 — `frontend/schemas/hyperliquid.ts`

Add to `hlPositionStateSchema`:

```typescript
tpTargetsPx: z.array(z.number()).nullish(),
tpFractions: z.array(z.number()).nullish(),
tranchesFilled: z.number().nullish(),
runnerFraction: z.number().nullish(),
```

### Step 3 — `frontend/components/hyperliquid/positionLadder.ts`

Replace the single target rung with a loop over the TP ladder:

```typescript
const targets = position.tpTargetsPx ?? (position.targetPx != null ? [position.targetPx] : [])
const filled = position.tranchesFilled ?? 0
targets.forEach((px, i) => {
  const label = targets.length === 1 ? 'Target' : `TP${i + 1}`
  const isFilled = i < filled
  priced.push(_rung('target', label, isFilled ? null : px, ...))
  // isFilled rungs: render as a greyed annotation, not a live price level
})
```

When `targets.length === 0` and `runnerFraction > 0`, show a "RUNNER" chip on the mark rung.

### Step 4 (Secondary) — Duplicate decisions

Root cause is that `_partial_exit_event()` generates one event per trade-log row, and multiple rows share the same physical TP fill. Short-term: deduplicate in `event_log()` by `(ts, partialExitPx, partialExitPct)` before emitting. Longer-term: the executor should write TP fills to a dedicated stream rather than updating multiple trade-log hashes.

---

## Regression Tests

- `tests/unit/test_position_metrics.py::test_managed_fields_includes_tp_ladder` — assert the four new fields (`tpTargetsPx`, `tpFractions`, `tranchesFilled`, `runnerFraction`) are present in the returned dict
- `tests/unit/test_position_metrics.py::test_managed_fields_runner_mode_target_px_zero` — when `target_px=0` and `tranches_filled=2`, `targetPx` is None but `tpTargetsPx` and `tranchesFilled` are correctly forwarded
- `tests/unit/positionLadder.test.ts::renders_tp_ladder_with_filled_state` — `buildLadderRungs()` with two TPs defined and one filled renders two rungs: one filled (no price) + one pending
- `tests/unit/positionLadder.test.ts::renders_runner_chip_when_all_tranches_filled` — all tranches filled + `runnerFraction > 0` → runner chip present in output

---

## Related Concerns (for DOC-010)

1. **`target_px = 0.0` is doing double duty** — it means both "no TP defined" and "all TPs exhausted, runner active." A proper `runner_mode: bool` flag on the position record would disambiguate these two states cleanly without relying on downstream null-coercion.
2. **TP fills write to multiple trade-log hashes** — the partial-exit facts in `hl_ETH_1781255060131331419` (main position hash) and `hl_ETH_1781255060597529000` (fill snapshot) diverge. This makes the Decisions tab noisy and could cause double-counting in realized-R reporting.
