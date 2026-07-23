# PM Roadmap State
**Updated:** 2026-07-23 — A1+A2+A3 ALL MERGED to master (#68 landed A1+A2, #70 landed A3). Phase A now 3 of 4 stories on master.  **By:** pm-handoff (/finish)
**Last shipped:** A1+A2 (#68 merge) + A3 (#70 merge) — all on `origin/master`. Stack collapsed: #69 folded A2 into the A1 branch, so #68 delivered A1+A2 together; #70 delivered A3. Doc-tail conflicts resolved as chronological union (VP entries before A1/A2/A3).
**Keystone check:** Net-Edge Reset IS keystone-consistent — honest gauges + honest allocation are prerequisites to trusting ANY future edge read. A3 makes the allocator *act* on net (A2's gauge) instead of the harmful gross signal — it removes the last actively-harmful defect in the book. Does not itself measure edge; it stops capital being steered to the biggest net loser.

## Now (active — at most 1–2)
- **Net-Edge Reset · Phase A — Honest gauges** (Notion feature `3a58d768…f848a6a`, Status: In progress). Story-by-story per Dave (2026-07-23):
  - ✅ **A1 (251)** honest paper-fill costs — **MERGED** to master (#68). Notion: **Done**.
  - ✅ **A2 (252)** journal net truth — **MERGED** to master (#68). Notion: **Done** (write returned success).
  - ✅ **A3 (253)** allocator tilts on NET R — **MERGED** to master (#70). Removes the last actively-harmful defect. Notion: **Done** (confirmed).
  - ▶ **A4 (254)** dashboard/EOD net — **the next thing to do**; unblocked by A2 (reads its net columns); frontend gate (typecheck + npm test:ui). Independent of A3 → fresh `/ship` off master.
  - **POST-MERGE OPS (not yet run):** `python scripts/backfill_hl_journal_net.py --db data/hl_trading.db --yes` on the VPS — restates historical live rows so A3's net tilt has data to act on. Until then the allocator sees mostly-NULL net → neutral tilt (safe).
  - Why: measurement-first is Dave's locked decision. A1–A3 built + acted on the net gauge; A4 makes it *visible* to the human daily read, closing Phase A.

## Next (ranked queue)
| # | spec / slug | title | priority | depends-on | blocks | edge-gate? | one-line rationale |
|---|-------------|-------|----------|------------|--------|-----------|--------------------|
| 1 | hl-a4-dashboard-eod-net | A4 — net on dashboard + EOD, no unlabeled gross | P3 (Now — last Phase A piece) | ✅ A2 | — | n/a | Closes daily-read blindness: the human still reads unlabeled gross on the dashboard/EOD card. Frontend gate (make typecheck + npm test:ui). Independent of A3 — can even land before A3 merges. Smallest scope that finishes Phase A. |
| 2 | hl-b2-funding-accrual | B2 — funding priced into held positions (fills the A2 `funding_usd` column) | Next | A2 (column shipped) | — | n/a | A2 created `funding_usd` (currently 0/estimated); B2 makes it real. Phase B, not blocking Phase A. |
| — | htf-strategy-quality-lift | Lift daily per-trade Sharpe above the DSR bar | keystone (standing) | ✅ harness trust-hardening; Phase A landed | §5 PASS; allocator M4 | **binding keystone lever** | Returns to Now once Phase A (A4) lands — can't trust a Sharpe lift on gauges that were lying, and now they don't. THE strategic lever. |
| — | ohlc-meta-veto-on-daily-strategies | H2 OHLC meta-veto on the daily book | Next | a Lever-2 survivor | §5 re-read | needs-backtest | Same Sharpe wall via trade-selection; after the keystone lever resumes. |

## Recently shipped (last 5)
| date | slug | commit | outcome | unblocked |
|------|------|--------|---------|-----------|
| 2026-07-23 | hl-a3-allocator-net-tilt | branch (uncommitted, stacked on A2) | Allocator tilts on `net_realized_R` not gross: a gross-positive/net-negative setup now tilts <1.0 instead of being up-weighted (the one actively-harmful defect). 25-line diff — allocator was already a generic tilt engine; switched gross→net at the agent feed site + additive `AVG(net_realized_R)` column. Fail-safe: None net → neutral, never boosted. Net tilt auto live-only (shadow rows NULL). test-hl 4398/1 · test 4514/1 · lint clean. | A4 independent; completes Phase A's harmful-defect trio |
| 2026-07-23 | hl-a2-journal-net-truth | `69751f5` (branch, stacked on A1) | Live journal rows carry fee_usd/funding_usd/net_pnl_usd/net_realized_R + accounting_source='estimated', reusing A1's cost owner (fee = Σ per-leg ladder fees by linearity, no double-charge). Backfill restates history (dry-run 425/~570). Promotion stays run-scoped. test-hl 4390/1 · test 4506/1. | A3 (allocator net tilt), A4 (dashboard/EOD net), B2 (funding_usd column) |
| 2026-07-23 | hl-a1-honest-paper-costs | `0b6e6d2` (branch, unpushed) | Paper fills cost the honest 12 bps RT (2.5 fee/leg + 3.5 slip/leg; half-live-spread when present); drawdown guard nets slippage. paper↔harness parity @12 bps. test-hl 4374/1 · test 4490/1. | A2 (journal net truth) |
| 2026-07-21 | hl-kelly-sizing-estimator | PR #64 `e532e62` | SPEC-009 S4.3 rolling-Kelly estimator, wired behind `kelly_estimation_enabled` (off). Zero live change. | Nothing (orthogonal to keystone) |
| 2026-07-21 | HL PR-30 (completion audit, excursion timing, exit pins) | `0e56dcb` | Closed Snags #58/#59/#60; harness trustworthy for the Lever-2 measurement. | htf-strategy-quality-lift |

## Drift / off-track flags
- **A1 → A2 → A3 are a 3-deep stacked, unmerged chain.** A1 `0b6e6d2`, A2 `69751f5` committed; A3 uncommitted — all on feature branches, nothing pushed. When `/finish` runs, PR bases must chain: **A1 base master, A2 base A1-branch, A3 base A2-branch**, and they must merge A1→A2→A3 in order. Do NOT open any of them against master (would show the whole stack's diff / merge out of order).
- **Notion Task Inbox: A3 (253) NOT closed** — same rule that (correctly) held A1/A2: no external-tracker "Done" write on uncommitted/unmerged code. Close 251+252+253 together at merge/post-merge. Feature parent correctly "In progress".
- **Backfill is a post-merge OPS action.** `scripts/backfill_hl_journal_net.py --db data/hl_trading.db --yes` on the LIVE VPS DB after the A1+A2+A3 merge. Until it runs, historical rows stay NULL-net → A3's allocator tilt sees mostly-NULL net → neutral tilt (safe, but no correction until fresh net rows accrue). A3's benefit is gated on this backfill + fresh live closes.
- **Keystone lever `htf-strategy-quality-lift` still consciously paused** behind Net-Edge Reset — now only A4 stands between it and Now. After A4 lands, it returns to Now. Don't let the interposed feature make it vanish.
- **Notion drift (pre-existing, carried):** "Phase 4 — Promotion Gate" feature still states PF≥1.3 vs shipped PF≥1.5; RESEARCH-001 Epic mis-marked "Done"; Roadmap page "Last reviewed 2026-07-09" is ~2 weeks stale (a `/weekly-review` is overdue).
