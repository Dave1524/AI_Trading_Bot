# Brief: Interval-aware time stop — bars of the strategy's clock, one owner

**Spec:** Net-Edge Reset Phase B / story 255  **Track:** HL  **Date:** 2026-07-31
**Notion:** https://app.notion.com/p/3a58d7681ede811881ffd9fef119c6a3
**Isolation:** branch  **Slug:** net-edge-b1-interval-aware-time-stop
**Phase:** B1 of B  **Depends on:** Phase A (A1/A2 — shipped)
**Closes:** Snag #67

## The card's premise is stale — read this first

The Notion card says `time_stop_sec: 3600` is applied flat and amputates every 1d
trade. That was true when the root-cause map was written; it is not true now.

- `config/defaults.yaml:314-315` — `time_stop_sec: 0` and `time_stop_sec_range: 0`.
  The time stop was **disabled outright on 2026-07-30** (`42d4f23`), because a 1h
  clock closed 14/14 trades (2026-07-18..29) at a mean |move| of 0.25%.
- `de0bf3e` decoupled the shadow arm so it keeps the 3600 s horizon as a *control*
  (`shadow_time_stop_sec`, `src/risk/hl_default_risk_config.py:120`).
- `tests/unit/test_hl_time_stop_site_coherence.py` already pins the planner and the
  executor to each other.

So the live symptom is closed. **The concept is not.** The time stop is still
expressed in wall-clock seconds with no notion of whose clock it is, it is
enforced at four independent sites, and the harness runs a fifth, differently
named copy that nothing derives from live. Today's `0` makes all five agree by
accident. Phase C's 15m/1h book will want a horizon again, and switching a
flat-seconds knob back on re-imports the exact bug in a new disguise.

**This brief is a mechanism change, not a policy change.** Ship with the horizon
still effectively disabled (see AC5). Whether the 15m/1h book gets a time stop —
and of how many bars — is a Phase C/E decision made on evidence, not here.

## The defect: one concept, five sites, no owner

| # | Site | Unit | Role |
|---|------|------|------|
| 1 | `src/exits/target_planner.py:334-337` (`_time_stop_sec`) | seconds, per-regime | decides, lands on `plan.time_stop_sec` |
| 2 | `src/agents/hl_executor_agent.py:250, 1235-1238` (`_time_stop_elapsed`) | seconds, global | **enforces** (never consults the plan) |
| 3 | `src/backtest/pipeline_backtester.py:215, 565, 647` (`_time_stop_bars`) | **bars** | enforces in the harness |
| 4 | `src/backtest/config_adapter.py:185` | **bars**, hardcoded `0` | feeds site 3; derived from nothing |
| 5 | `src/validation/walk_forward.py:146, 216` | seconds | a fourth enforcement copy |

Plus `src/research/label_generator.py:57-65`, which already computes exactly the
missing conversion — `vertical barrier bars = time_stop_sec / bar_seconds` — for
the research labels. The right primitive exists; it just isn't the owner.

Consequence, per Snag #67: **every backtest result to date was measured under a
clockless exit policy while live ran a 1 h clock.** Any harness-vs-live comparison
over 2026-07-18..29 compared two different exit engines. Phase E's reconciliation
is worthless until one owner drives all consumers.

## What already exists (do not rebuild)

- `src/market_data/candles.py:41` — `bar_interval_seconds("1d") -> 86400.0`, and
  `_BAR_INTERVAL_SECONDS` is the validated set of known intervals.
- `src/strategy/meta.py:58` — `StrategyMeta.bar_interval` (default `"1m"`). This is
  the clock, and it is already the source of truth `hl_ta_agent.py:32-44` reads.
- `src/agents/hl_executor_agent.py` `_OpenPosition.setup_id` — the open position
  already knows which strategy it belongs to, so its clock is resolvable at fill.

## Scope

1. **One owner.** A single pure module (suggest `src/exits/time_stop.py`) that
   converts between a bar count and a horizon in seconds for a given
   `bar_interval`. Sites 1-5 and `label_generator` all call it. No second
   arithmetic anywhere.
2. **Config surface becomes bars.** `time_stop_bars` (global default, e.g. 24;
   `0` = disabled), overridable per strategy. The per-regime split
   (`time_stop_sec_range`) either becomes `time_stop_bars_range` or is dropped —
   decide, don't leave both idioms alive.
3. **Legacy key refuses, never maps silently.** A config still carrying
   `time_stop_sec` fails loudly at load. A silent map is how flat-seconds
   behavior survives a rename.
4. **The position carries its clock.** Resolve `bar_interval` from the strategy
   registry at fill (via `setup_id`), store it on `_OpenPosition`, and journal it,
   so an `exit_reason="time_stop"` row is explicable after the fact and a
   registry edit mid-hold can't retroactively change a live horizon.
5. **The harness derives, it does not declare.** `config_adapter.py:185` stops
   hardcoding `0` and resolves `time_stop_bars` through the same owner. This is
   the Snag #67 fix.

## Acceptance criteria

1. **Parametrized across 1m/15m/1h/1d:** a position is time-stopped at
   `N × bar_interval`, never at a flat 3600 s. One test table, four intervals.
2. **Loud failure on the legacy key:** a config containing `time_stop_sec` raises
   at load; no silent flat-seconds fallback, no default-to-3600 path (test).
3. **Harness/live parity:** a test asserts that for a given strategy, the horizon
   the executor would enforce and the `time_stop_bars` the harness resolves are
   the same duration. Snag #67 moves to Resolved in `Docs/DOC-010`.
4. **The journal explains itself:** a `time_stop` exit row carries the
   `bar_interval` and bar count that produced it.
5. **Behavior-neutral ship:** with `config/defaults.yaml` as shipped, no position
   is time-stopped — a test asserts the default resolves to disabled at every
   interval. The 1d book must not silently regain a clock as a side effect of
   this refactor.
6. **The existing coherence test is extended, not deleted.** It currently pins two
   sites; it must pin all of them after this change (Snag #67's "third site,
   still unpinned").
7. `make test-hl` green, `make lint` green, clean tree.

## Explicit non-goals

- **Do not convert the shadow arm.** `shadow_time_stop_sec` is a frozen historical
  control pinned to the pre-2026-07-30 horizon (`de0bf3e`,
  `src/exits/shadow_exit.py:13-14, 85-98`). Re-expressing it in bars changes the
  measured control and destroys the A/B. Leave it in seconds; add a comment
  saying why it is deliberately the one site not on the new owner.
- Do not decide the 15m/1h horizon. Do not turn the time stop on.
- Do not touch stop / target / trail policy, sizing, or the allocator.

## Files to modify

- `src/exits/time_stop.py` (new) — the owner.
- `src/exits/target_planner.py`, `src/agents/hl_executor_agent.py`,
  `src/validation/walk_forward.py` — consume it.
- `src/backtest/config_adapter.py`, `src/backtest/pipeline_backtester.py` — derive.
- `src/research/label_generator.py` — call the owner instead of its own division.
- `config/defaults.yaml` — the bars surface; keep the "why off" comment block.
- `tests/unit/test_hl_time_stop_site_coherence.py` — extend to all sites.
- `Docs/DOC-010-Snag_List.md` (close #67), `Docs/DOC-004-Development_Plan.md`.

## Test plan

- **RED first.** Mutate one site back to flat seconds and confirm the coherence
  test fails. A refactor whose test suite is green under a one-legged edit has
  pinned nothing — that is the trap the existing coherence test was written for.
- The 1m/15m/1h/1d parametrized horizon table (AC1).
- Legacy-key refusal (AC2).
- Harness-vs-live duration equality for a registered 1d strategy (AC3).
- Default-config no-op at every interval (AC5).

## Verification

- verify: `make test-hl`  ·  extra-gates: `make lint`  ·  retries 0, clean tree.
- E2E (per the Notion card, after merge): paper-trade a 1d strategy, confirm the
  position survives past 1 h with no `time_stop` row; compare the `exit_reason`
  distribution before/after on the 1d book.
