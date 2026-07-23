# PM Roadmap State
**Updated:** 2026-07-23 — A4 (dashboard/EOD net) SHIPPED on branch `hl-a4-dashboard-eod-net` (uncommitted, awaiting review/merge). Completes Phase A's four stories once merged.  **By:** pm-handoff (/ship)
**Last shipped:** A4 (hl-a4-dashboard-eod-net) — net-of-fee headline on the EOD card + Strategy Leaderboard (net Avg R / net Sharpe / per-strategy Fee-R), gross explicitly labeled, NULL-net → "net n/a". Branch, not yet committed. Also bundled a baseline repair (10 pre-existing frontend test fails + vitest worktree-exclude) per Dave → DOC-010 #66.
**Keystone check:** Phase A (honest gauges — measured/acted/**visible**) is now code-complete. A4 makes net the number the human reads daily, closing the "daily-read blindness" that let the month-long loss hide. Does not itself measure edge — it removes the last way the gauges could lie on the surfaces Dave looks at. On merge+backfill, the binding keystone lever `htf-strategy-quality-lift` returns to **Now**.

## Now (active — at most 1–2)
- **MERGE A4** (`hl-a4-dashboard-eod-net`) — review the diff, commit, `/finish` (opens PR), merge, `/deploy`. Two post-merge OPS actions gate the payoff:
  - `python scripts/backfill_hl_journal_net.py --db data/hl_trading.db --yes` on the VPS (carried from A2) — restates historical rows so net is non-NULL; until then the surfaces correctly show "net n/a".
  - Rebuild the **dashboard_api** Docker image (no source mount); engine image untouched.
- **Then → keystone lever returns to Now:** `htf-strategy-quality-lift` (lift daily per-trade Sharpe above the DSR bar) — the binding strategic lever, consciously paused behind Net-Edge Reset.

## Next (ranked queue)
| # | spec / slug | title | priority | depends-on | blocks | edge-gate? | one-line rationale |
|---|-------------|-------|----------|------------|--------|-----------|--------------------|
| 1 | htf-strategy-quality-lift | Lift daily per-trade Sharpe above the DSR bar | **keystone (returns to Now on A4 merge)** | Phase A landed (A1–A4 merged) + harness trust-hardening ✅ | §5 PASS; allocator M4 | **binding keystone lever** | THE strategic lever. Can't trust a Sharpe lift on gauges that lied — now they don't. Brief already written (`.claude/briefs/htf-strategy-quality-lift.md`). |
| 2 | hl-b2-funding-accrual | B2 — funding priced into held positions (fills A2's `funding_usd` column) | Next (Phase B) | A2 (column shipped) | — | n/a | Makes A2's currently-0 `funding_usd` real. Phase B, ranks below the keystone lever per keystone-alignment. |
| 3 | ohlc-meta-veto-on-daily-strategies | H2 OHLC meta-veto on the daily book | Next | a Lever-2 survivor | §5 re-read | needs-backtest | Same Sharpe wall via trade-selection; after the keystone lever resumes. |

## Recently shipped (last 5)
| date | slug | commit | outcome | unblocked |
|------|------|--------|---------|-----------|
| 2026-07-23 | hl-a4-dashboard-eod-net | branch (uncommitted) | EOD card + Strategy Leaderboard lead with net (net Avg R / net Sharpe / per-strategy Fee-R drag); gross kept but explicitly labeled; NULL-net → "net n/a" fail-safe (never silent gross-as-net). Deliberately did NOT net-ify the scorecard Sharpe/MaxDD series (would blank the pre-backfill historical book). Bundled baseline repair (DOC-010 #66). test-hl 4473/1 · test 4589/1 · test:ui 509 · typecheck clean. | Closes Phase A → unpauses keystone lever `htf-strategy-quality-lift` (on merge) |
| 2026-07-23 | hl-a3-allocator-net-tilt | `0f78e81` (#70) | Allocator tilts on `net_realized_R` not gross — a gross-positive/net-negative setup tilts <1.0 instead of up-weighted. Last actively-harmful defect removed. | A4 (independent); Phase A harmful-defect trio complete |
| 2026-07-23 | hl-a2-journal-net-truth | `69751f5` (#68) | Live journal rows carry fee/funding/net_pnl/net_R + accounting_source='estimated'. Backfill restates history. | A3, A4, B2 (funding column) |
| 2026-07-23 | hl-a1-honest-paper-costs | `0b6e6d2` (#68) | Paper fills cost the honest 12 bps RT; drawdown guard nets slippage; paper↔harness parity. | A2 |
| 2026-07-21 | hl-kelly-sizing-estimator | PR #64 `e532e62` | SPEC-009 S4.3 rolling-Kelly estimator behind `kelly_estimation_enabled` (off). Zero live change. | Nothing (orthogonal to keystone) |

## Drift / off-track flags
- **A4 is uncommitted on a branch.** Notion Task Inbox story 254 (A4) NOT closed — same rule that held A1/A2/A3: no external-tracker "Done" write on uncommitted/unmerged code. Close 254 (and confirm 251/252/253) at A4 merge/post-merge, and flip the Net-Edge Reset feature parent's remaining Phase-A state then. Feature stays "In progress".
- **Recommended next (`htf-strategy-quality-lift`) is gated on A4 actually landing.** It "returns to Now once Phase A lands" — A4 is shipped but not merged, and its payoff is gated on the post-merge backfill. Do NOT start the keystone lever on a tree where the gauges are still NULL-net; merge + backfill A4 first, else the Sharpe read is on the same lying gauges the whole Phase existed to fix.
- **Two post-merge OPS actions still pending across Phase A** (carried A1→A4): the VPS `backfill_hl_journal_net.py --yes` (net has no data until it runs) and the dashboard_api Docker image rebuild (A4's UI won't appear without it). Neither is a build action; both block the human payoff.
- **Notion drift (pre-existing, carried):** "Phase 4 — Promotion Gate" feature still states PF≥1.3 vs shipped PF≥1.5; RESEARCH-001 Epic mis-marked "Done"; Roadmap page "Last reviewed 2026-07-09" is ~2 weeks stale (a `/weekly-review` is overdue).
