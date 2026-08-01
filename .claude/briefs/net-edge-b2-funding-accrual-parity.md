# Brief: Funding accrual — one owner, real accrual, live/harness parity

**Spec:** Net-Edge Reset Phase B / story 256  **Track:** HL  **Date:** 2026-07-31
**Notion:** https://app.notion.com/p/3a58d7681ede8101ac00febfd20fb183
**Isolation:** branch  **Slug:** net-edge-b2-funding-accrual-parity
**Phase:** B2 of B  **Depends on:** A2 (journal net columns — **Done**)
**Related:** backtest trap #7 (funding under-marked mid-hold)

## The card's premise is stale — read this first

The Notion card says funding "is unpriced today". It is priced, on both sides,
and has been since Phase A / PR-28:

- **Live:** `compute_paper_funding_usd` (`src/agents/hl_executor_agent.py:109-131`)
  → `_paper_funding_usd` (:1700) → `funding_usd` in `_paper_close_accounting`
  (:1675-1682). `net_pnl_usd = gross − fee − slippage + funding`, and
  `net_realized_R = net_pnl_usd / (r_unit × size)` (:1962). **Funding is already
  inside net_R.**
- **Journal:** the `funding_usd` column exists (`src/exits/trade_journal.py:111`),
  landed by A2 exactly as that story promised.
- **Harness:** `_accrue_funding` (`src/backtest/pipeline_backtester.py:747-786`)
  accrues per bar, pro-rated by *observed* timestamp spacing after PR-28 killed
  the 1440× declared-interval bug.

The card's acceptance criteria "journal rows show non-null `funding_usd`" and
"net includes it" are therefore **already met**. Do not re-do them; assert them
as regressions and move on.

## The actual defect

**Funding is one concept with two independent implementations whose math
disagrees, plus a constant that contradicts itself in four places.** This is
train-serve skew on precisely the cost that only matters for the book we are
keeping — the parity contract this repo guards hardest.

**1. Live and harness compute different things.**

| | Live | Harness |
|---|---|---|
| When | once, at close | every bar |
| Rate | ONE spot `funding_rate` read from the feature snapshot at exit | that bar's rate |
| Span | `now − filled_ts`, the whole hold | the bar's observed gap |

A 3-day hold prices 72 hours at whatever rate happened to sit in the snapshot at
the moment of exit. When the rate flips sign mid-hold — routine on perps — the
two engines disagree **in sign**, not merely in magnitude. Phase E's
reconciliation ("realized fees+funding match modeled within ±20%") cannot pass on
a hold long enough to matter, and cannot tell you which side is wrong.

**2. Neither anchors on real funding events.** HL charges hourly at a funding
timestamp; both implementations pro-rate continuously. `FundingFeed`
(`src/venues/hyperliquid/funding_feed.py`) already ingests **realized hourly
funding rows** and the predicted next rate into `hl:funding_history` /
`hl:funding_predicted`, and surfaces `predicted_funding_rate` /
`cumulative_funding` / `funding_interval_count` as features
(`src/features/online.py:367-386`). **Nothing uses that feed for accounting.**
The true accrual source is already streaming and is being ignored in favour of a
spot estimate.

**3. The interval constant contradicts itself.** `_FUNDING_INTERVAL_HOURS = 8.0`
is redeclared in three modules — `src/agents/hl_executor_agent.py:88`,
`src/backtest/pipeline_backtester.py:92`, `src/strategy/plugins/funding_carry.py:47`
— while `src/config/schema.py:402` declares `funding_interval_hours: float = 1.0`
with the comment *"V3 resolved: hourly accrual = 8h rate / 8"*. Depending on which
a reader trusts, that is an **8× error sitting in plain sight**. Four copies of one
number, one of which says something different, is the textbook single-source-of-
truth violation — and the one that will be silently wrong the day someone tunes it.

## Scope

1. **One shared pure module** (suggest `src/features/funding.py` or
   `src/exits/funding_accrual.py`) owning: sign convention, interval constant, and
   accrual over an elapsed span given `(side, notional, rate, elapsed)`. Live and
   harness both call it. It must be **pure and agent-free** — the harness may not
   import from `src/agents/`, which is where the live copy lives today.
2. **Live accrues incrementally.** Give the live `_OpenPosition` a running
   `funding_usd`, advanced per management cycle exactly as the harness advances it
   per bar, instead of one terminal estimate. A mid-hold sign flip then lands in the
   number. `_paper_close_accounting` reads the accumulated fact rather than
   recomputing a guess.
3. **Prefer realized funding over spot.** Where `hl:funding_history` covers the
   hold, accrue from the realized hourly rows; fall back to the spot rate only for
   the uncovered tail. Failure-safe: no feed → current behaviour, never an
   exception into the executor.
4. **Collapse the constant to one owner** and delete the other three declarations.
   Resolve the 8.0-vs-1.0 contradiction explicitly, with a comment citing which is
   the HL rate's true period and which is the accrual cadence — they are different
   quantities and the current code conflates them.

## Acceptance criteria

1. **Sign + magnitude, parametrized:** synthetic funding schedule, accrual =
   `rate × notional × periods held`, correct sign for LONG vs SHORT and for
   positive vs negative rate. All four combinations.
2. **The sign-flip case:** a hold spanning a rate that changes sign mid-way
   produces the schedule-integrated result, not `final_rate × total_hold`. This is
   the regression that distinguishes the fix from the status quo — it must fail red
   against today's live implementation.
3. **Parity test:** live and harness, given the same funding schedule and the same
   hold, return the same `funding_usd` to the cent. One shared fn, asserted, not
   assumed. Closes trap #7.
4. **One constant:** a test asserts there is exactly one funding-interval
   declaration and that `config/schema.py` agrees with it.
5. **Regressions on what A2 already gave us:** multi-hour holds keep non-null
   `funding_usd`; `net_pnl_usd == gross − fee − slippage + funding`;
   `net_realized_R` derives from that same net.
6. **Failure-safe preserved:** absent/malformed funding feed → `0.0`, never a
   raise into the executor cycle (existing contract, must not regress).
7. `make test-hl` green, `make lint` green, clean tree.

## Explicit non-goals

- Do not change `target_planner`'s **ex-ante** funding screen (`_funding_fraction`,
  `expected_hold_hours: 4`). That is a pre-trade cost *estimate* for the
  net-expectancy gate, a different quantity from realized accrual. If it should
  read the same constant, that is a one-line follow-through, not a redesign.
- Do not touch the `hl_funding_carry` strategy's alpha logic. It may consume the
  new owner for its cost arithmetic; its signal conditions are out of scope.
- Do not add live-exchange funding reconciliation. Paper mode is the target
  (`project_hl_paper_mode_not_live`).

## Files to modify

- `src/features/funding.py` (new) — the owner.
- `src/agents/hl_executor_agent.py` — `_OpenPosition.funding_usd`, per-cycle
  accrual, `_paper_close_accounting` reads the accumulated value; delete the
  module-local constant and `compute_paper_funding_usd`'s duplicate math.
- `src/backtest/pipeline_backtester.py` — `_accrue_funding` delegates; keep the
  PR-28 observed-spacing derivation, it is correct.
- `src/strategy/plugins/funding_carry.py`, `src/config/schema.py` — one constant.
- `tests/unit/test_hl_funding_pnl.py`, `test_backtest_funding.py` — extend.
- `Docs/DOC-010-Snag_List.md` (trap #7), `Docs/DOC-004-Development_Plan.md`.

## Test plan

- **RED first**, on AC2 specifically: today's live implementation must fail the
  sign-flip case before the fix. If it passes, the test is not testing the defect.
- Parity (AC3) is the load-bearing test — it is what makes Phase E's reconciliation
  mean anything. Feed both engines one schedule, assert one number.
- Mutation check on the constant: change the owner's value and confirm both live
  and harness tests move together. If only one moves, a copy survived.

## Verification

- verify: `make test-hl`  ·  extra-gates: `make lint`  ·  retries 0, clean tree.
- E2E (per the Notion card, after merge): hold a paper position across a funding
  timestamp; the accrued amount matches `rate × notional` from the exchange data
  for that hour. The EOD card for that day includes funding in the net figure.
