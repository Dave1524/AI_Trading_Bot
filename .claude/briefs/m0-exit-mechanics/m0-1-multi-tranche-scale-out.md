# M0.1 — Multi-tranche scale-out exits

> Story: Notion 301.1 · Parent: M0 Exit mechanics · Status: implementing

## What

Replace the single all-or-nothing take-profit (`_resolve_target_px` → `targets[0]`,
`hl_executor_agent.py:487`) with an ordered multi-tranche scale-out: the exit engine
takes an ordered list of TP targets with per-tranche sizes, each tranche fills
independently, and partial fills are tracked on the position. Paper-mode end-to-end.

## Acceptance (Notion, verbatim)

- Exit engine takes an ordered list of TP targets with per-tranche size, replacing the
  single `targets[0]`.
- Each tranche fills independently; partial fills tracked on the position.
- Works end-to-end in paper mode.

## Behavior

**Target planner** — `compute_target_plan(..., tp_split=TPSplitPolicy | None)`:
- ladder spacing TPk = entry ± k·d₁ (d₁ = |net_target_1 − entry|; DoopieCash 1·1·2);
- `TargetPlan.targets_px` = priced rungs, `tranche_fractions` = priced fractions;
- `tp_split=None` → both empty → behavior identical to today (legacy).

**Contract** — `ExitPlaybook.tranche_mode: bool = False`, set ONLY by the planner when
a tp_split was applied. Existing signals (legacy single target + dead `partials=[0.5]`)
keep full-close-at-TP1 semantics — no silent flip. Survives the to_dict/from_dict/JSON
round-trip into the executor. Framework completeness count (9 fields) untouched.

**Executor** — per-cycle scale-out (stop check still runs first, on the whole
remaining size):
- tranche state on `_OpenPosition`: `initial_size`, `tp_targets_px`, `tp_fractions`,
  `tranches_filled`, `closed_size`/`closed_notional` (exit VWAP accounting), `setup_id`;
- fractions are of INITIAL size, clamped to remaining (manual partial_close composes);
- a crossed rung fills AT ITS TRIGGER PRICE (PaperSim trigger semantics); a gap
  through multiple rungs fills each in order at its own price, same cycle;
- on fill: realize tranche PnL, shrink size, re-place stop for the reduced size, place
  the next rung's TP (tranche-sized), merge a `tp{k}_fill` partial-exit fact +
  `tranches_filled`/`remaining_size` onto the trade-log hash, bump
  `tranche_fills_total` metric;
- `target_px` (position + payload) always mirrors the NEXT pending rung (0.0 when only
  unpriced size remains) — terminal/legacy readers keep working;
- fractions summing to 1.0 (no runner): the last rung closes the remainder exactly
  (no float dust) with `exit_reason="target_hit"`;
- final close (any reason) journals at the volume-weighted average exit price —
  realized_R is the true blended R; trade log gains `exit_vwap_px`. The reversal-close
  path reuses the same close core (it must not bypass blended accounting);
- manual `ADJUST_TARGET` edits the next pending rung; with the ladder exhausted it
  appends a rung for the remainder (explicit operator override of the runner).
- breakeven/Chandelier trail behavior in this story is UNCHANGED (stop ratchet is
  M0.3); fail-safe parsing — malformed tranche data degrades to legacy single-TP.

## Test scenarios

Planner (`test_hl_target_planner.py`): 40/40/20 LONG ladder px + fractions; SHORT
mirror; 5x20 → 4 rungs; None → empty (legacy); net_target_1 == targets_px[0].

Executor (`test_hl_executor_tranches.py`, fakeredis, zero-cost planner config for round
numbers — entry 50k, stop 49 850, d₁ = 300):
- TP1 cross → 40% of initial closed at 50 300, position persists, `tranches_filled=1`,
  `target_px` → TP2, partial fact `tp1_fill`, realized PnL exact;
- TP2 cross → second 40%, runner 20% persists, `target_px=0`;
- gap to 50 700 in one cycle → both rungs fill at 50 300/50 600 (not at mark);
- 50/50 no-runner → full close at TP2, `target_hit`, journal/trade-log realized_R =
  blended 3.0R, `exit_vwap_px` = 50 450;
- TP1 then stop → remainder closes at stop, blended R correct, position gone;
- legacy context → today's full-close behavior, no tranche state;
- ExitPlaybook tranche_mode JSON round-trip.
