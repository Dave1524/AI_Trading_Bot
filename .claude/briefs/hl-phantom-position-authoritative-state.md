# HL Dashboard — Position card reflects authoritative executor state (not trade log)

## Problem
The Hyperliquid terminal shows a "current position" with unrealized P&L even when
nothing is open. Observed: a **+8.46% SHORT on BTC** (entry $73,979, mark ~$67,717,
+$2.46) while the bot held no position. The figure is derived from the most recent
row in the trade log, so any leftover / seed / sim fill renders as a live position
forever, and the "PnL %" is just price drift since that fill.

## Root cause
`build_snapshot` builds the position from `fills.scan_trade_logs` →
`snapshot_views.current_position(trades[0])`. It never reads `hl:executor:positions`,
the authoritative open-position state published by `HLExecutorAgent` (and consumed by
`HLRiskAgent`). Dashboard and executor disagree about what is open; the dashboard
fabricates a position from history.

## Expected behavior (Phase 1 — this change)
- The position card reflects `hl:executor:positions` for the selected symbol.
- Flat state (`{}`, key missing, or symbol absent) ⇒ no position; account unrealized
  P&L is $0. No phantom.
- Position present ⇒ entry/side/size come from the executor record; mark = current
  display price; unrealized $ and % computed against that entry (math unchanged),
  1× paper leverage.
- Trade log stays the source for the fills list, chart markers, event log, and the
  "fills on other symbols" hint — unchanged.

## Test scenarios
- Flat (None / `{}` / symbol absent) ⇒ position is None.
- Long present ⇒ side "long", positive % when mark>entry, correct $.
- Short present ⇒ side "short", positive % when mark<entry. Regression: the bug case
  (entry 73,979 → mark 67,717.5, size 0.0004) ≈ +8.46% / ≈ +$2.50.
- Side stored uppercase ("LONG"/"SHORT") handled.
- Mark unavailable ⇒ falls back to entry ⇒ 0 P&L (no divide-by-zero).
- Bootstrap endpoint: executor position seeded ⇒ `position.side` reflects it; only
  trade-log fills with no executor position ⇒ `position` is None.

## Out of scope — Phase 2 (Close button), needs its own pass
The **Close** button (labelled "Close"; was "Flatten") posts an opposite market order
to `/hl/orders`, which lands in an in-process `_MANUAL_ORDERS` dict — it never touches
`hl:executor:positions`, so it cannot actually close a position. After Phase 1 the
button only renders for real positions but still won't close them. A real close is a
**cross-process** action: a close-request channel the `HLExecutorAgent` consumes to
close the position (record realized PnL, write a closing trade-log row, pop from
`_open_positions`, republish state). Resolve before building:
- Honor flatten while data is stale / kill switch active (risk-reduction)? At what price?
- Executor must be running to honor it — define behavior when stopped.
- Reflect the close in the fills list / realized PnL.

Also noted (separate, small): `snapshot_views.account()` hardcodes realized PnL to 0;
could read `hl:executor:realized_pnl`.

## Constraints
- HL track: no `contracts` imports; domain/venue boundaries respected.
- `snapshot_views` stays pure (no I/O); the Redis read lives in the services layer.
- `make test-hl` and `make test-unit` green.
