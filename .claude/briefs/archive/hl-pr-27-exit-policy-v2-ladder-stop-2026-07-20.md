# Brief: Exit policy v2 — resolve every stop the bar itself creates
**Spec:** RESEARCH-001 §5 / HL PR-25 P1+P7 review  **Track:** HL  **Date:** 2026-07-20
**Notion:** N/A  **Isolation:** worktree  **Slug:** hl-pr-27-exit-policy-v2-ladder-stop
**Phase:** 2 of 4  **Depends on:** PR-26 (do not start until its suite is green)

## The defect

`ohlc-threshold-v1` resolves intrabar ambiguity AGAINST the trade — but only for
the stop as it stood at bar OPEN. `_manage_ladder` (`pipeline_backtester.py:539-540`)
calls `resolve_bar_ladder_exit` ONCE, then banks every crossed rung, and
`_fill_ladder_tranche` ratchets the stop after each fill (`:588`). **The stop the
bar itself created is never tested against that same bar's low/high.** The same
hole exists for `_advance_breakeven` (`:672`) and `_advance_trail` (`:681`),
which arm off the current bar's extreme and only bind from the next bar.

Reproduced on identical price levels (entry 50000, initial stop 49850, rungs
50300/50600 @ 40/40, bar `open 50100 / high 50700 / low 49900 / close 50650`):

| intrabar reading | net R | flags |
|---|---|---|
| harness today — rungs and dip in ONE bar | **2.865** | `gaps=0 ambiguities=0` |
| same dip one bar later (harness's own semantics) | 2.398 | `gaps=0 ambiguities=0` |
| strictest — dip right after TP1, runner out at entry | 0.400 | `gaps=0 ambiguities=0` |

+0.47R to +2.47R on one trade purely from WHICH BAR the dip falls in, with P7's
counters reporting the run clean in every case — the ambiguity never reaches the
resolver, so `same_bar_ambiguities` is structurally blind to it.

**This is a live-vs-harness divergence, not an internal inconsistency.** Live
re-evaluates the stop every ~1s cycle on a fresh mark
(`hl_executor_agent.py:1057-1078`: `_exit_on_stop_or_target` runs first, then
scale-out, then the NEXT cycle re-checks the ratcheted level). On a 1d bar live
gets ~86,400 looks at the path; the harness gets one, resolved favourably. It
contradicts the stated purpose of `default_management_profiles.py:5`
("Centralised so the backtest harness cannot silently drift from live's exit
behaviour") and the divergence GROWS WITH BAR WIDTH — worst on exactly the
HTF/daily re-basing the strategy pivot depends on.

**Blast radius is total and lands on the edge.** All 9 registered strategies
carry `stop_style: ratchet` + a `tp_split`. A 98-trade daily `hl_range_reversion`
run decomposes to −$3,441 across 90 non-ladder trades and +$4,027 across the 8
laddered ones — the entire positive result sits in the affected population.

## Acceptance criteria

1. **Any stop movement within a bar is re-resolved against that same bar.**
   After a ratchet, breakeven advance, or trail advance, the new level must be
   tested against the bar's remaining adverse extreme before the position is
   allowed to survive the bar. Resolve unknown ordering AGAINST the trade, per
   the existing R3 doctrine — extend the rule, do not invent a second one.

2. **A banked rung is not retroactively unbanked.** A tranche that filled at its
   own limit stays filled (`realized_tranche_net` is already correct). What
   changes is whether the REMAINDER survives the bar. Both LONG and SHORT, and
   the case where the stop moved more than once in one bar.

3. **`EXECUTION_MODEL_VERSION` becomes `ohlc-threshold-v2`** and
   `ACCEPTED_EXECUTION_MODEL_VERSIONS` accepts v2 only. v1 joins v0 as
   auditable-but-unpromotable. Do NOT patch v1 in place: a v1 run must not
   retroactively become "conservative" — the version-refusal mechanism exists
   for exactly this, and the v0→v1 refusal set the precedent.

4. **P7's counters can see this class.** `same_bar_ambiguities` must increment
   when a mid-bar stop move creates an unresolvable ordering question. Today it
   cannot, which is why a fully-affected run reports clean.

5. **`adverse_stop_gaps` is partitioned by stop nature.** It read **74 of 75
   trades** on a 97%-winner archive run because it counts a profit-locking
   trailing stop identically to a catastrophic protective gap. A counter that is
   on for ~99% of trades carries no information and cannot do P7's job.
   `bar_exit.exit_reason` already distinguishes them at the counting site
   (`_count_exit_assumptions`, `:624`). Report protective gaps separately;
   keep the total for continuity.

6. **Golden traces cover the multi-rung-in-one-bar case.** The current ladder
   scenario walks TP1 and TP2 on SEPARATE bars with lows safely above the
   ratcheted stop, and keeps the trail dormant (`atr_1m=None`) — which is why
   this shipped. Add: both rungs plus an adverse dip in one bar; a gap after one
   partial; a breakeven armed and breached in the same bar; both directions.

7. **Documented as a re-baseline.** DOC-004 records that v1 results are
   superseded, with the measured magnitude. Any v1 `bt_*` run is re-run, not
   re-interpreted.

## Files to modify

- `src/backtest/bar_exit_resolver.py` — the v2 rule; keep it pure.
- `src/backtest/pipeline_backtester.py` — `_manage_ladder`, `_fill_ladder_tranche`,
  `_advance_breakeven`, `_advance_trail`, `_advance_ladder_runner`,
  `_count_exit_assumptions`.
- `src/backtest/run_manifest.py` — version constants.
- `src/research/labeling.py` — docstring only IF logic is untouched. It uses
  static barriers with no ratchet, so it does NOT inherit this defect; note that
  labels and harness now agree again post-fix.
- `tests/unit/backtest_golden_traces.py` + `golden/backtest_exit_traces.json`,
  `tests/unit/test_backtest_exit_trace_conformance.py`.
- `Docs/DOC-004`, `Docs/DOC-009`.

## Design note (read before choosing an approach)

The tempting fix — loop `resolve → fill → re-resolve` until stable — is probably
right, but it must terminate and must not double-count flags. The alternative
(resolve the stop against the bar's extreme BEFORE banking rungs, and refuse to
bank rungs beyond a level the stop would have caught) is simpler but changes
which rungs bank, not just whether the remainder survives. Prefer whichever makes
the live parity claim TRUE rather than whichever is smaller; state the choice and
its live-cadence justification in the module docstring.

## Test plan

- RED first per criterion; then mutate v2 back to the v1 behaviour (skip the
  re-resolve) and confirm the suite goes red LOUDLY.
- Assert the disputed scenario above lands on the conservative number, and that
  the flags are non-zero for it.
- Verify the golden regeneration escape hatch cannot launder this: regenerate
  under the v1-behaviour mutant and confirm a semantic guard trips.
- A parametrized case across ALL 9 registered strategies' management profiles, so
  a future profile change cannot reopen the hole for one strategy.

## Verification

- verify: `make test-unit`  ·  extra-gates: `make lint`  ·  clean tree, retries 0
- harness: re-run `hl_range_reversion` daily and record the net-R delta v1→v2.
  Expect the measured edge to SHRINK. That is the point, not a regression.

## Do not touch

- Live executor behaviour. This is the SIMULATOR's fill model.
- Strategy alpha, thresholds, allocator weights, risk limits.
- The interval defects (PR-28) — separate root cause, separate PR.
