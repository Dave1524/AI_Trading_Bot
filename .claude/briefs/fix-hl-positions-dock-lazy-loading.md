# Diagnosis: TerminalDock positions panel only shows active symbol's position on load

**Track:** Hyperliquid  **Date:** 2026-06-12  
**Reported symptom:** On page load the Positions tab in the bottom dock only shows the BTC position (or "No open positions"). If an ETH position is open, it doesn't appear until the user navigates to the ETH symbol. Once ETH is visited, both positions show correctly.

---

## Reproduction

1. Start run_hl.py with open positions on both BTC and ETH.
2. Navigate to http://localhost:5173/hyperliquid (defaults to BTC).
3. Observe: Positions tab in the bottom dock shows only BTC.
4. Switch symbol selector to ETH.
5. Observe: Both BTC and ETH now appear in the Positions tab.

Redis confirms two open positions exist before any UI interaction:
```
hl:executor:positions → { "BTC": { side:LONG, lifecycle:ACTIVE, ... }, "ETH": { side:LONG, lifecycle:ACTIVE, ... } }
```

---

## Root cause

The bootstrap/stream snapshot API is symbol-scoped. Every call to `build_snapshot(symbol, ...)` loads and returns `position` for **only the requested symbol**. The frontend `positionsBySymbol` store is lazily populated — only symbols the user explicitly navigates to ever get their positions fetched and merged.

At page load only BTC is bootstrapped, so ETH never enters `positionsBySymbol`.

Additionally, there is **no stale-position eviction**: if a position closes while the user stays on the other symbol, the closed position lingers in `positionsBySymbol` until the user visits that symbol again.

---

## Data flow trace

```
hl:executor:positions (Redis JSON dict — ALL symbols, currently BTC + ETH)
  → positions.load_open_position(ops, 'BTC')        [src/dashboard_api/services/hl/positions.py:21]
      ← reads full dict, extracts ONLY 'BTC'
  → snapshot_views.current_position('BTC', ...)     [snapshot_views.py:26]
  → HLSnapshotResponse.position = btc_position_only [hl_terminal_models.py:147]
  → applyHyperliquidSnapshot(snapshot)              [stores/hyperliquid.ts:128]
      setAccountState({ account, position: btc_position })
      mergePosition('BTC', btc_position)            → positionsBySymbol = { BTC: ... }
  → TerminalDock receives positionsBySymbol         [HyperliquidTerminalView.tsx:128]
  → Object.values(positionsBySymbol) = [btcPos]     [TerminalDock.tsx:37]
  → ETH position never shown until user visits ETH
```

---

## Affected files

- `src/dashboard_api/services/hl/positions.py:21` — `load_open_position` extracts one symbol from the full dict; a sibling `load_all_open_positions` function is missing
- `src/dashboard_api/services/hl/terminal.py:167` — `build_snapshot` only loads position for `symbol`; never passes cross-symbol positions to the response
- `src/dashboard_api/models/hl_terminal_models.py:137` — `HLSnapshotResponse` has `position: HLPositionState | None` (single symbol); no `allPositions` field
- `frontend/schemas/hyperliquid.ts:245` — `hlSnapshotResponseSchema` has `position` (single); no `allPositions` field
- `frontend/stores/hyperliquid.ts:144` — `applyHyperliquidSnapshot` calls `mergePosition(snapshot.symbol, snapshot.position)`; only ever merges one symbol per snapshot

---

## Suggested fix

### 1. `src/dashboard_api/services/hl/positions.py` — add `load_all_open_positions`

```python
def load_all_open_positions(ops: RedisOperations | None) -> dict[str, dict[str, Any]]:
    """All executor-managed open positions from hl:executor:positions, keyed by symbol."""
    if ops is None:
        return {}
    raw = safe_json(ops.string_get(hl_executor_positions()))
    return {k: v for k, v in raw.items() if isinstance(v, dict)}
```

### 2. `src/dashboard_api/services/hl/terminal.py:build_snapshot` — shape and include all positions

After the current symbol's position is shaped (line ~172), load all positions and shape the non-current ones using their own feature snapshot's oracle_px / mark_px:

```python
all_raw = positions.load_all_open_positions(ops)
all_positions: dict[str, dict[str, Any]] = {}
for sym, raw_rec in all_raw.items():
    if sym == symbol:
        # current symbol already shaped with the precision display_price
        if position is not None:
            all_positions[sym] = position
    else:
        feat = status.latest_feature_snapshot(ops, sym)
        sym_mark = safe_float(feat.get("oracle_px")) or safe_float(feat.get("mark_px"))
        sym_meta = positions.load_position_meta(ops, raw_rec)
        shaped = snapshot_views.current_position(
            sym, sym_mark, raw_rec, now_ms,
            setup_id=sym_meta.get("setupId"), confidence=sym_meta.get("confidence"),
        )
        if shaped is not None:
            all_positions[sym] = shaped
```

Then add to the response dict: `"allPositions": all_positions`.

### 3. `src/dashboard_api/models/hl_terminal_models.py` — extend `HLSnapshotResponse`

```python
class HLSnapshotResponse(BaseModel):
    ...
    allPositions: dict[str, "HLPositionState"] = {}  # all open positions across symbols
```

Place the field after `position`.

### 4. `frontend/schemas/hyperliquid.ts` — extend snapshot schema

```typescript
export const hlSnapshotResponseSchema = z.object({
  ...
  position: hlPositionStateSchema.nullable(),
  allPositions: z.record(hlPositionStateSchema).optional(),  // ← add this
  ...
})
```

### 5. `frontend/stores/hyperliquid.ts:applyHyperliquidSnapshot` — replace lazy merge with authoritative replace

```typescript
useAccountStore.getState().setAccountState({
  account: snapshot.account,
  position: snapshot.position,
})
// Replace positionsBySymbol entirely from the authoritative all-positions map when available.
// This also evicts stale closed-position entries automatically.
const allPositions = snapshot.allPositions
if (allPositions !== undefined) {
  useAccountStore.setState({ positionsBySymbol: allPositions })
} else {
  // Fallback for snapshots without allPositions (legacy / partial migration)
  useAccountStore.getState().mergePosition(snapshot.symbol, snapshot.position)
}
```

---

## Regression tests

### Backend (`tests/unit/test_hl_positions.py` — new or extend existing)
- `test_load_all_open_positions_returns_all_symbols` — fakeredis with two symbols → function returns both
- `test_load_all_open_positions_returns_empty_when_flat` — `{}` in Redis → empty dict
- `test_build_snapshot_all_positions_includes_non_current_symbol` — snapshot for BTC when ETH also open → `snapshot.allPositions` contains ETH entry

### Frontend (`frontend/stores/hyperliquid.test.ts` — extend)
- `applyHyperliquidSnapshot with allPositions replaces positionsBySymbol entirely` — snapshot with `allPositions: { BTC: pos1, ETH: pos2 }` → store has both
- `applyHyperliquidSnapshot with allPositions evicts stale closed position` — pre-seed `positionsBySymbol` with ETH, apply snapshot with `allPositions: { BTC: pos1 }` → ETH gone from store
- `applyHyperliquidSnapshot without allPositions falls back to mergePosition` — legacy snapshot (no `allPositions`) → existing merge behaviour unchanged

---

## Related concerns

- The right-rail `PositionCommandCenter` vs. `EntryReadinessCard` toggle is also symbol-scoped (`position` from `setAccountState`). This is correct for managing the selected symbol, but there is a brief flash of "no position" on symbol switch while the new snapshot loads. Not a bug — just a loading UX gap (low priority).
- `positionsBySymbol` has no TTL/eviction mechanism for positions that close between snapshots if the user stays on a different symbol. The authoritative-replace approach in step 5 fixes this naturally since every snapshot carries the full current state.
