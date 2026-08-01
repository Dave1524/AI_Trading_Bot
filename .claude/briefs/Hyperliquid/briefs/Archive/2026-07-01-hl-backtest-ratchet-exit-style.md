# Brief: Port live ratchet/runner-trail exit logic into the backtest harness + frozen-stop A/B
**Date:** 2026-07-01   **Verify:** `make test-hl` && `make lint`
**Isolation:** branch

## Context (why)

Research question: what is the net R / net USD effect of disabling the live executor's
tranche-ratchet stop management (stop advances to breakeven after TP1, to TP(k−1) after
TPk, then Chandelier-trails the surviving runner) and instead freezing the stop at its
original entry-time level for the life of the trade?

Live journal analysis (2026-06-14→07-01, 427 trades) shows trades that exit via
`ratchet_stop`/`runner_trail_stop` (113 of 427, 26.5%) contribute +119.5R / +$2,446.67 net —
the rest of the book is −61.8R / −$2,775.85. None of these 113 trades ever traded within
0.99R of their original stop (`mae_R` never breached −1.0), so a pure historical replay
can't tell us what would have happened if the stop had stayed frozen — the position would
still have been open at the point it was actually closed. Answering this rigorously
requires re-running the actual signal + exit engine over the archived market data with the
stop-management mode swapped, not reconstructing it from the journal.

**Data is available**: the VPS runs a continuous raw recorder —
`data/raw/{candle,l2book,oi,trade}/{BTC,ETH}/{date}.jsonl.gz`, unbroken 2026-06-12→today —
already read by `src/backtest/archive_source.py` via `scripts/run_backtest.py --source
archive --data-dir data/raw`.

**The gap**: `src/backtest/pipeline_backtester.py` already computes the SAME multi-rung TP
ladder as live (`exits/target_planner.py::compute_target_plan` returns `targets_px` +
`tranche_fractions` when a `tp_split` policy is passed — same pure function live uses, no
train-serve skew on the *pricing*). But the backtester's position-management loop
(`_manage_open`, `_exit_style`, lines ~371-465) **discards** `targets_px`/`tranche_fractions`
and only ever tracks a single `target_px` (fixed) OR a whole-position Chandelier `trail` —
never both a ladder AND a per-rung ratchet. The live ratchet mechanism
(`_maybe_ratchet_stop`, `_maybe_advance_runner_trail` in
`src/agents/hl_executor_agent.py:1117,1259`) has no counterpart in the backtest at all.

## Acceptance criteria

1. A new pure module holds the ratchet rung-selection + runner-phase logic, called by
   BOTH the live executor and the backtest (single source of truth — no duplicated "same
   thing" per repo debugging standard). Existing live behavior is unchanged (a pure
   refactor): `make test-hl` stays green with zero diff in `test_hl_executor_tranches.py`,
   `test_hl_executor_agent.py`, `test_hl_executor_lifecycle.py`.
2. The backtester tracks a multi-rung ladder position exactly like live: when
   `target_plan.targets_px` is non-empty, every rung crossed within a single bar fills at
   its OWN rung price (a gap through TP1+TP2 banks both, not at the bar's mark) — mirrors
   live `_scale_out_crossed_tranches`/`_is_final_full_close_rung`/`_fill_tranche`. The
   no-ladder path (existing single-target-or-trail-only behavior) is byte-for-byte
   unchanged — this only activates when a ladder is present.
3. A new backtest config key controls stop management once tranches exist:
   `"exit_style"`: `"ratchet"` (default — matches current live behavior: stop → entry
   after TP1, → TP(k−1) after TPk, then Chandelier-trail the runner once the ladder is
   exhausted, same as `_maybe_advance_runner_trail`) or `"frozen"` (the stop never moves
   from `initial_stop_px` — no breakeven, no ratchet, no trail; tranches still bank on
   their own schedule since that's a separate mechanism; the position only fully closes via
   the frozen stop, `time_stop`, `reversal_signal`-equivalent, or the final rung).
4. Running `scripts/run_backtest.py --strategy hl_mean_reversion --source archive --symbols
   BTC,ETH --start 2026-06-12 --end <today> --data-dir data/raw --exit-style ratchet` and
   the same with `--exit-style frozen` (new CLI flag, plumbed to config) produces two
   comparable `SimResult` runs (separate `--variant` tags) with net R / net USD each,
   diffed and reported.
5. No new import of `src/backtest/` or `src/exits/` from `src/research/`, and no import of
   `src/agents/hl_executor_agent.py` from `src/backtest/` (layering stays clean — the shared
   logic lives in `src/exits/`, imported by both, never agent→backtest or backtest→agent).

## Files to modify

- `src/agents/hl_executor_agent.py` — replace the rung-selection body of
  `_maybe_ratchet_stop` (~line 1117-1131) and `_is_runner_phase` (~line 1274-1279) with
  calls into the new shared pure module; keep `_is_more_favorable_stop`/order-replace/state
  mutation local (that's agent-side plumbing, not pure calc).
- `src/backtest/bar_exit_resolver.py` — add a ladder-aware resolver (e.g.
  `resolve_bar_ladder_exit`) that, given a bar's high/low and the position's remaining
  rungs + stop, returns every rung crossed (in order, at its own price) plus whether the
  stop or final rung also closed the remainder in the same bar. Keep the existing
  `resolve_bar_exit`/`ExitContext`/`BarExit` untouched for the no-ladder path (existing
  tests must stay green).
- `src/backtest/pipeline_backtester.py` — extend `_OpenPosition` with `initial_size`,
  `tp_targets_px: tuple[float, ...] = ()`, `tp_fractions: tuple[float, ...] = ()`,
  `tranches_filled: int = 0`, `closed_size: float = 0.0`, `closed_notional: float = 0.0`,
  `runner_trailing: bool = False`, `exit_style: str = "ratchet"`; `_open_position` populates
  the ladder from `target_plan.targets_px`/`tranche_fractions` when non-empty and reads
  `exit_style` from config; `_manage_open` branches to the new tranche-scale-out path when
  `pos.tp_targets_px` is non-empty (fill crossed rungs, ratchet the stop via the shared pure
  module unless `exit_style=="frozen"`, advance the runner trail once the ladder is
  exhausted unless frozen), else keeps the existing single-target/trail-only path
  unchanged; `_close`/`_write_journal` pass the accumulated `n_exits` (`tranches_filled +
  1` when a runner remainder also closes, matching live semantics) to
  `journal_bridge.build_closed_trade` (already accepts `n_exits`, no schema change needed).
  Add `"exit_style": "ratchet"` to `default_backtest_config()` and
  `default_archive_config()`.
- `scripts/run_backtest.py` — add `--exit-style {ratchet,frozen}` (default `ratchet`),
  plumbed into the config dict before constructing `PipelineBacktester`.

## Files to create

- `src/exits/ratchet.py` — pure functions extracted from the live executor:
  `next_ratchet_stop_px(entry_px, tp_targets_px, tranches_filled, side) -> float | None`
  (the TP1→entry, TPk→TP(k−1) rung selection) and
  `is_runner_phase(tp_targets_px, tranches_filled, size, dust_threshold) -> bool`. No Redis,
  no domain-event imports beyond `Side` — same purity bar as `exits/stop_engine.py`.
- `tests/unit/test_exits_ratchet.py` — direct unit tests for the two pure functions
  (rung selection at tranches_filled=1..N, runner-phase boundary conditions).
- `tests/unit/test_backtest_ratchet_exit.py` — backtest-level tests: a bar that gaps
  through two rungs banks both at their own prices; `exit_style="ratchet"` advances the
  stop after each tranche and Chandelier-trails the runner once the ladder is exhausted;
  `exit_style="frozen"` never moves the stop regardless of tranche fills, and the position
  only closes via the original stop, `time_stop`, or the final rung; journal rows carry the
  correct `n_exits`.

## Test plan

- `tests/unit/test_exits_ratchet.py` — new, pure-function unit tests (the core of this
  brief's TDD loop).
- `tests/unit/test_backtest_ratchet_exit.py` — new, backtest-level ladder + exit_style
  tests (multi-rung same-bar fill, ratchet-vs-frozen divergence, journal `n_exits`).
- `tests/unit/test_hl_executor_tranches.py`, `test_hl_executor_agent.py`,
  `test_hl_executor_lifecycle.py` — must stay green unchanged (regression guard on the
  live-code refactor).
- `tests/unit/test_backtest_bar_exit_resolver.py`, `test_backtest_pipeline_e2e.py`,
  `test_backtest_price_action_toggle.py`, `test_hl_backtest_archive_source.py` — must stay
  green unchanged (no-ladder path regression guard).
- `make test-hl` is the gate; `make lint` for import/syntax hygiene.

## Out of scope / do not touch

- `src/research/` — untouched; this is backtest/exits/live-executor code only.
- Any change to what a strategy's `tp_split` policy prices (the ladder pricing itself,
  `exits/target_planner.py`, is already correct and shared — do not touch).
- The actual A/B *result* (net R / net USD delta) is a deliverable of running the harness
  post-implementation, not a unit test assertion — report it in the PR description /
  follow-up message, not as a new test.
- Polymarket code, `src/contracts/` — no HL/Polymarket boundary crossing introduced.

## Notes / preconditions

- Confirmed: `data/raw/{candle,l2book,oi}/{BTC,ETH}/*.jsonl.gz` exists on the VPS
  (`root@138.201.88.30:/root/AI_Trading_Bot/data/raw/`) with unbroken daily coverage
  2026-06-12→today. Pull or rsync to local before running the harness locally, or run the
  harness on the VPS directly.
- Confirmed: `journal_bridge.build_closed_trade` already accepts `n_exits` — no journal
  schema change needed.
- Confirmed: `target_planner.compute_target_plan` already returns `targets_px` +
  `tranche_fractions` when passed a `tp_split` — the backtest's `_target_plan` call
  (`pipeline_backtester.py:319-327`) already passes `tp_split=profile.tp_split`, so no
  upstream signal-side change is needed, only the position-management side.
- The `"legacy"` no-ladder path (fixed single target OR whole-position Chandelier, no
  tranches) must remain byte-for-byte unchanged — it's what today's passing backtest tests
  exercise.
