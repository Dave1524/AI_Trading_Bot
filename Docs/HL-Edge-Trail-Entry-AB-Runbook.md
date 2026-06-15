# HL Edge / Trail / Entry Fixes — A/B & Measurement Runbook

Companion to `.claude/briefs/hl-trade-analysis-20260615.md`. How to run e2e and A/B on
the three shipped fixes and how to read whether each is working. All three are
**config-gated and default-ON**; flip a flag to A/B against the prior behaviour.

## What shipped (and the flag to toggle it)

| REC | Change | Config knob (both `scripts/run_hl.py` + `src/risk/hl_default_risk_config.py`) | Default |
|---|---|---|---|
| 1 | Edge-vs-cost gate measures **TP1** (not the ladder mean) and costs **12 bps** round-trip (was 5) → 24-bip TP1 floor | `edge_vs_cost_round_trip_bps`, `edge_vs_cost_min_ratio` | 12.0 / 2.0 |
| 2 | **Runner-only Chandelier trail**: the runner of a ratchet ladder trails once priced rungs fill, instead of riding to `time_stop` | `runner_trail_enabled` | True |
| 3 | **Dynamic confidence** (un-stub): confidence scales with signal strength → marginal trend dips below the 0.58 gate; a confirmed V-Reversal out-ranks a marginal trend (promotes M1) | `confidence_dynamic`, `confidence_floor/ceiling`, `v_reversal_confidence_floor/ceiling` | True / 0.50 / 0.92 / 0.66 / 0.98 |

Strategy-config knobs (REC 3) live only in `run_hl.py._DEFAULT_STRATEGY_CONFIG`; risk-config
knobs (REC 1, REC 2) live in **both** `run_hl.py._DEFAULT_RISK_CONFIG` and
`src/risk/hl_default_risk_config.py` — change them together.

## How we measure each fix

Two instruments, because entry-side and exit-side changes are measured differently. An
entry the gate rejects was never taken (no live counterfactual), so REC 1/REC 3 are
measured by **offline replay over realized fills**; REC 2 changes only the exit of trades
that were taken, so it is measured by the **live shadow A/B journal**.

### A. Entry side (REC 1 + REC 3) — offline replay, the daily leading indicator

```bash
.venv/bin/python scripts/replay_edge_gate.py --db data/hl_trading.db --since-ms <UTC-day-start-ms>
```

Recomputes, over `hl_fills` ($ truth — `net_pnl_usd`; journal `realized_R` is GROSS), what
each candidate gate WOULD have kept and what the surviving book nets. Prints the §4 what-if
table (baseline / ≥15 / ≥20 / shipped-24-bip / RR≥1.5 / drop-trend_continuation) plus a
by-setup breakdown. `--min-tp1-bps X` adds a custom threshold.

**Read it:** the *shipped gate* row is what REC 1's default does to the historical book; the
*by-setup* split is REC 3's target (does `hl_trend_continuation` stay the bleeder?).
**Success (brief §8 T1/T3):** the kept set turns **net-positive** in $ over ≥3 days, and
`hl_trend_continuation` stops dominating the trade count once dynamic confidence suppresses
chop. Run it daily — a net-positive kept set is the only durable proof the entries have edge.

### B. Exit side (REC 2) — live-vs-shadow A/B journal

The executor already journals a `shadow_trail` counterfactual beside every live trade.
After a paper run:

```bash
.venv/bin/python scripts/report_shadow_ab.py --db data/hl_trading.db --since-ms <ts>
```

REC 2's runner-trail exits are journaled with a distinct `exit_reason="runner_trail_stop"`
(visible in the exit-reason mix). **Read it:** the live arm's **MFE-capture ratio** should
rise (runner banks more of its favorable excursion) **without** losing the fat tail — the
shadow_trail arm proves a whole-position trail is worse (it would have killed the +9.48R
banger). **Success (brief §8 T2):** average give-back on trail exits < 0.5R while the >5R
tail survives. Honour the `N < 200` banner the report prints — do not conclude below it.

### C. End-to-end (all three, live path)

```bash
/e2e hl-pipeline          # exercises Data -> TA -> Risk -> Executor with the new defaults
# or a longer paper run:
.venv/bin/python scripts/run_hl.py     # then /monitor hl
```

The fixes are on the live path by default, so any paper run exercises them. Watch for:
fewer entries (REC 1 floor + REC 3 gate = "trade less"), `runner_trail_stop` exits appearing
(REC 2), and `Signal suppressed` / V-Reversal winning arbitration in the TA logs (REC 3).

## Running a clean flag-on vs flag-off A/B

The offline replay (A) already compares gate variants on one dataset — no run needed for
REC 1. For a live behavioural A/B of REC 2 or REC 3, run two paper sessions against
**separate** SQLite DBs (`HL_SQLITE_PATH`) — one with the flag on, one off — then compare with
the scripts above:

```bash
HL_SQLITE_PATH=data/hl_ab_on.db  .venv/bin/python scripts/run_hl.py     # defaults (flags on)
HL_SQLITE_PATH=data/hl_ab_off.db .venv/bin/python scripts/run_hl.py     # after setting the flag False
```

(Single engine at a time — the `hl:engine:lock` singleton + the dual-engine fee-drag incident
mean you never run two engines against the same Redis.)

## Caveats (from the brief)

- `realized_R` is GROSS of fees; for $ truth always use `hl_fills.net_pnl_usd`.
- N = one session-day in the source analysis. Confirm the edge-below-cost conclusion over
  ≥3 days before trusting it; the 24-bip floor is reversible config, the global ATR/sizing
  lever (brief §7 structural notes) is **not** and was deliberately left untouched.
