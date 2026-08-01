# PR-25 review follow-ups — working index

Source: full `/review` of the backtest harness, 2026-07-20, against `b671fab`
(gate green: `make test-unit` 4266 passed / 1 skipped, `make lint` clean, clean tree).
Findings produced by five parallel reviewers; every blocker independently reproduced.

**Ranking lives in the Notion Roadmap, not here.** This file is the brief index
plus the residue that is too small to justify its own brief.

## Sequenced briefs (order agreed 2026-07-20 — do not reorder)

| # | Brief | Closes | Status |
|---|---|---|---|
| 1 | ~~`hl-pr-26-gate-test-integrity.md`~~ | Snags #55 + #56 | **DONE** `78eeea1` — 4279/1 green, all 8 named mutants killed, brief archived |
| 2 | ~~`hl-pr-27-exit-policy-v2-ladder-stop.md`~~ | Snag #54 — the conservative policy stops at the bar boundary | **DONE** `1410a11` → merged `af73539` (PR #61); `EXECUTION_MODEL_VERSION` bumped to `ohlc-threshold-v2` |
| 3 | ~~`hl-pr-28-interval-as-derived-fact.md`~~ | Snag #57 — `--interval` means three unreconciled things; 1440× funding bug | **DONE** `74ae073` → merged `5392a21` (PR #62) |
| 4 | `hl-pr-29-rebaseline-candidate-reruns.md` | AC8 — every pre-P0 result is refused; re-run from source | **NEXT** — 27+28 merged, and PR-30 cleared the residue that would have contaminated the re-baseline's MAE columns |

PR-30 (`8c5556f`, this branch) closed the three MEDIUM residue items below out of band —
completion audit trail, exit-bar excursion, exit-timing pins. It was sequenced before PR-29
deliberately: #59 corrupted `mae_R`/`mfe_R` on 90 of 98 rows, and a re-baseline is exactly the
exercise whose output those columns feed.

PR-26 outcome worth carrying forward: the suite is now provably git-independent
(verified by running it with `git` stubbed to exit 127 — 4278/4279 pass), so "run
the gate on a clean tree" is satisfied structurally rather than by ritual.
Mutation evidence gathered from here on is trustworthy; before PR-26 it was not.

Rationale for the order: PR-26 fixes the ruler. PR-27 and PR-28 are the two
measurement defects. PR-29 is the only one that produces a trading answer, and it
is worthless before the other three — a re-baseline on a harness with a known
optimistic path in its highest-value trades has to be redone.

## Residue — real, not blocking, no brief yet

Each is evidence-backed from the review. Promote to a brief when picked up.

| Item | Where | Note |
|---|---|---|
| CLI report is a second aggregation | `reports.py:44-99` via `run_backtest.py:193` | `win_rate`/`expectancy`/`sharpe`/`max_dd` computed from the in-memory `SimResult`, on EVERY run not just `--report`. P3 names "the optional report" as a consumer that must stop doing this. Cannot reach promotion; same underlying dollars. Closing it properly means extending `BacktestRunMetrics`. |
| Experiment registry has no auto-append | `run_backtest.py` (absent), `experiment_registry.append` | Only the two seeder scripts append. Every unlogged run understates DSR's N in the promotion-easier direction. Known and documented in `a1_registry_seed.py`'s own docstring — but manual. N = 16 today. |
| DSR deflation is first-pass by construction | `data/research/experiments.jsonl` | The 16 entries log full-sample per-trade Sharpe as a stand-in for OOS folds. The seeder calls it *"an honest caveat, not a true CPCV OOS fold."* Real CPCV folds would change every DSR verdict. |
| `hl_ewmac` contract case shrinks the spans | `backtest_contract_cases.py:368-379` | 64/256 → 8/32 for fixture size. Entry is never proven at the production `slow_span=256` warmup threshold (`ewmac.py:178` hard-gates on it). Exit side is proven richly. Disclosed, bounded. |
| `hl_trend_continuation` contract case is economically thin | `backtest_contract_cases.py:255-274` | Its sole trade nets +$0.73 on $10k via `end_of_data`. Passes every assertion; magnitude is indistinguishable from zero. Weakest of the nine. |
| Research fee parity is config-level only | `config_adapter.py:170-185` | Research's flat `taker_fee_bps` derives from live's `taker_fee_entry_bps`; the simulator charges the same rate on both legs. An asymmetric live `taker_fee_exit_bps` would be silently ignored on exit. Equal by default today. |
| Inclusive touch is directionally biased | `bar_exit_resolver.py:174-179` | `>=` / `<=` means a bar whose high exactly equals the target books a full limit fill. Conservative for a stop, optimistic for a resting limit. Immaterial on real float prices; visible on round-number fixtures. |

## Verified sound — do not spend effort here

- `_oracle_net_usd` is a genuine independent oracle; mutation-proven to backstop
  the golden file against fee-model laundering.
- `test_backtest_config_parity.py` — strongest file in the series; guards its own
  vacuity explicitly and documents two prior mutation findings.
- `test_backtest_run_manifest.py` — pure state-machine tests, no ambient state.
- P2's state machine, P3's promotion path, P5's parity, P6's registry guard —
  all verified to work as claimed, including that the coverage guard actually fires.
