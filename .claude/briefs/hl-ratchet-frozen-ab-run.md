# Brief (stub): Ratchet-vs-frozen exit style A/B — run + report

**Date:** 2026-07-01 (stub drafted by pm-handoff)   **Track:** HL
**Source:** follow-up from `hl-backtest-ratchet-exit-style` (PR #35, merged `dd9d2f9`) — the harness this
brief needs already shipped; this is the run, not a build.

## Goal (1–3 sentences)

Run `scripts/run_backtest.py --exit-style ratchet` and `--exit-style frozen` over the SAME archive window
(BTC + ETH) and report the net R / net USD delta. Answers the research question the original brief posed:
live journal analysis (2026-06-14→07-01, 427 trades) shows ratchet/runner-trail exits (113 of 427, 26.5%)
contribute +119.5R / +$2,446.67 net while the rest of the book is −61.8R / −$2,775.85 — does freezing the
stop at entry-time level actually do better or worse, now that we can replay it instead of guessing?

## Not a code brief

This is a **data run + report**, not a `/ship`-shaped implementation task. No new code is expected (the
`--exit-style` flag and the ladder backtest already exist and are gated green on master). The deliverable is
the two `run_backtest.py` invocations below plus a short written comparison (net R, net USD, win rate,
Sharpe per variant) — post as a PR description / follow-up message, per the original brief's own
"out of scope" note, not as a new unit test.

## Pre-conditions / notes

- Needs the FULL archive window (2026-06-12→today, BTC+ETH). Local `data/raw` only has partial coverage as
  of 2026-07-01 (last date 2026-06-12, gaps before that) — the unbroken window lives on the VPS
  (`root@138.201.88.30:/root/AI_Trading_Bot/data/raw/`). Either rsync it down or run the harness on the VPS
  directly.
- Suggested commands (adjust `--end` to today, tag variants distinctly so both land in `hl_trade_journal`
  without colliding):
  ```
  python scripts/run_backtest.py --strategy hl_mean_reversion --source archive --symbols BTC,ETH \
    --start 2026-06-12 --end <today> --data-dir data/raw --exit-style ratchet --variant bt_trackA_ratchet --report
  python scripts/run_backtest.py --strategy hl_mean_reversion --source archive --symbols BTC,ETH \
    --start 2026-06-12 --end <today> --data-dir data/raw --exit-style frozen --variant bt_trackA_frozen --report
  ```
  Repeat per live-deployed strategy (`hl_range_reversion`, `hl_v_reversal`, etc.) if the first pair is
  informative — the brief only required proving the harness works, not an exhaustive strategy sweep.
- Read both variants back via `journal_repo`/`reports.compute_metrics` (or the printed `--report` summary)
  and diff net R / net USD / win rate / Sharpe.

## Paste-ready start

`/ship hl-ratchet-frozen-ab-run` will treat this as a normal brief and want to write code — since there
isn't any, it's faster to just run the two commands above directly and report back, or ask for a quick
research-analysis pass instead of the full `/ship` pipeline.
