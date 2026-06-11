# M0.3 — Stop ratchet state machine

> Story: Notion 301.3 · Parent: M0 Exit mechanics · Status: implementing

## What

The stop ratchets automatically as TPs fill — SL → entry (breakeven) after TP1 →
TP1 after TP2 (generalized: TPk fill → stop = TP(k−1)) — so every trade becomes
risk-free once it works. Manual ratchet only, no continuous auto-trailing (per
DoopieCash §3.3: "a trailing stop ignores price action"). State survives restarts.

## Acceptance (Notion, verbatim)

- On TP1 fill move stop to entry; on TP2 fill move stop to TP1.
- Manual ratchet only — no continuous auto-trailing (per DoopieCash).
- State survives restarts.

## Behavior

**Stop style** — `ExitPlaybook.stop_style` ("" = legacy): `"ratchet"` selects this
story's behavior; anything else keeps today's MFE-breakeven → Chandelier trail.
Constants live in `src/exits/stop_styles.py`; M0.5 routes the management profile's
choice into the playbook. Under ratchet:
- stop moves ONLY on tranche fills: rung 1 → exactly `entry_px` (Notion is explicit;
  the 0.1·ATR buffer remains exclusive to the MFE-breakeven path), rung k ≥ 2 →
  `tp_targets_px[k−2]`;
- tighten-only: a manually tightened stop is never loosened back to a rung;
- the MFE-breakeven and Chandelier trail are fully disabled for the position
  (lifecycle stays ACTIVE — TRAILING is the trail-style state);
- one `_replace_stop` per tranche fill covers both the reduced size and the new px.

**Exit attribution** — a stop-out after ≥ 1 filled tranche under ratchet is a
profit-protective exit, NOT a regime failure: `exit_reason="ratchet_stop"`, and it
does NOT feed the anomalous-stop-hit monitor (same reasoning as the existing
breakeven exemption). Rung-0 stops stay genuine `stop_hit` + monitor feed.

**Restart survival** — the executor rehydrates its position book from
`hl:executor:positions` during `_initialize` (SPEC-009 S9.1 restart-recovery row;
paper positions are virtual, so the published payload IS the position):
- full tranche + ratchet state restores (ladder, fractions, tranches_filled,
  stop px/style, VWAP accumulators, initial_size, setup_id, trade_id, lifecycle);
- journal entries are reopened so MAE/MFE/R accounting continues (follow-up shipped:
  the payload now carries raw `mae_px`/`mfe_px`/`sample_count` and the reopened
  entry is seeded from them, so excursions survive the restart instead of
  restarting from zero — the original accepted M0 limitation is closed);
- paper mode re-issues synthetic stop order ids; a live client re-places the
  protective stop and FLATTENS on failure (no stop, no position); the journal
  entry reopens before the stop restore, so a rehydrate-flatten still writes
  its hl_trade_journal row with the seeded excursions;
- fail-safe: malformed entries are skipped, an unreadable key leaves the book empty,
  terminal-lifecycle and unconfigured-symbol entries are ignored;
- `rehydrate_positions` risk-config knob (default true) for an explicit opt-out.

## Test scenarios (tests/unit/test_hl_stop_ratchet.py)

- TP1 fill → stop == entry exactly, lifecycle stays ACTIVE;
- TP2 fill → stop == TP1; 5x20 gap through 3 rungs → stop == TP2, then TP4 → TP3;
- no trail between fills: marks rising below the next rung never move the stop;
- tighten-only: manual stop above the next rung survives the rung's fill;
- stop-out after TP1 → `ratchet_stop`, monitor NOT fed, kill switch quiet;
  rung-0 stop-out → `stop_hit`, monitor window count = 1;
- restart: agent A fills TP1 (ratchet at entry) → fresh agent B on the same Redis
  rehydrates (size, stop, ladder, tranches_filled, trade_id, stop_style), TP2 then
  ratchets to TP1 on B, close accounts the blended VWAP across the restart;
- rehydrate skips terminal/malformed/unconfigured entries; knob off → empty book.
