# M0.2 — Runner ("loper") tranche

> Story: Notion 301.2 · Parent: M0 Exit mechanics · Status: implementing

## What

A final runner tranche that stays open past TP2 to capture extended trends. The
runner is the unpriced remainder of the split scheme (40/40/20 → 20%, 30/30/40 → 40%,
5x20 → final 20%): it is exempt from the TP ladder and rides the trailing/stop logic
until a stop, time stop, reversal, or manual action exits it.

## Acceptance (Notion, verbatim)

- A configurable last tranche is exempt from the TP ladder and rides the
  trailing/stop logic.
- Runner size is part of the split scheme; never auto-closed at TP2.

## Behavior (locks guarantees that emerged from the M0.1 design)

- The runner fraction = 1 − Σ priced fractions of the policy (`runner_last` semantics
  from M0.4). It receives NO priced rung — once the ladder is exhausted, the per-tick
  scale-out loop is a no-op regardless of how far price runs. `target_px` reads 0.0.
- The runner is still a managed position: protective stop covers it, the legacy
  breakeven/Chandelier trail keeps advancing on it (trail style), the time stop still
  applies (bot safety wins over "ride forever" — `time_stop_sec` is the operator knob),
  and manual close / partial close / reversal-close all work, with blended-VWAP
  whole-trade accounting at the final exit.
- DoopieCash framing: the runner is where outsized realized RR originates; exits on
  the ratcheted/trailed stop, never on the ladder.

## Test scenarios (tests/unit/test_hl_runner_tranche.py)

- 40/40/20: many cycles far above TP2 → runner (20% of initial) persists, ladder
  state frozen at tranches_filled=2, no further realized PnL from the ladder;
- runner rides the trail: run to 52 000 (Chandelier lifts stop to 51 700), pull back
  through it → remainder exits at the trailed stop with the correct blended R (≈4.67R);
- time stop still closes a runner;
- manual partial_close composes with a runner (size halves; split scheme untouched);
- 5x20 gap through all four rungs → 20% runner persists (realized = exact rung sum);
- 30/30/40 → runner is 40% of initial after TP2.
