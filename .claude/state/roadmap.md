# PM Roadmap State
**Updated:** 2026-07-23 — A2 (journal net truth) shipped on a stacked branch. Phase A now 2 of 4 stories done.  **By:** pm-handoff (/ship)
**Last shipped:** hl-a2-journal-net-truth (branch `hl-a2-journal-net-truth`, stacked on `hl-a1-honest-paper-costs`; **both uncommitted-past-A1/unmerged** — A1 committed `0b6e6d2`, A2 changes uncommitted).
**Keystone check:** Net-Edge Reset IS keystone-consistent — honest gauges are a prerequisite to trusting ANY future edge read (incl. the Lever-2 Sharpe lift). A2 gives every live journal row net_pnl/net_R/fee_usd; without it A3 (allocator on net) is impossible. Does not itself measure edge; it builds the gauge the edge decision reads.

## Now (active — at most 1–2)
- **Net-Edge Reset · Phase A — Honest gauges** (Notion feature `3a58d768…f848a6a`, Status: In progress). Story-by-story per Dave (2026-07-23):
  - ✅ **A1 (251)** honest paper-fill costs — committed `0b6e6d2` on branch, awaiting push/merge.
  - ✅ **A2 (252)** journal net truth — shipped on stacked branch (uncommitted), awaiting commit → PR (base = A1 branch) → merge.
  - ▶ **A3 (253)** allocator tilts on NET R — **the next thing to do**; unblocked by A2; the one actively-harmful defect (gross tilt up-weights the biggest net loser).
  - **A4 (254)** dashboard/EOD net — blocked on A2 (frontend gate).
  - Why now: measurement-first is Dave's locked decision. A2 built the net gauge; A3 makes the allocator *act* on it instead of the harmful gross signal.

## Next (ranked queue)
| # | spec / slug | title | priority | depends-on | blocks | edge-gate? | one-line rationale |
|---|-------------|-------|----------|------------|--------|-----------|--------------------|
| 1 | hl-a3-allocator-net-tilt | A3 — allocator tilts on NET R (kill gross tilt) | P1 (Now) | ✅ A2 (merge A1→A2 first) | — | n/a | The one *actively-harmful* defect: gross tilt up-weighted the biggest net loser. A2 now supplies net_realized_R per live row for it to read. Smallest scope that removes live harm — ship next. |
| 2 | hl-a4-dashboard-eod-net | A4 — net on dashboard + EOD, no unlabeled gross | P3 | ✅ A2 | — | n/a | Closes daily-read blindness; frontend gate (typecheck + npm test:ui). After A3. |
| 3 | hl-b2-funding-accrual | B2 — funding priced into held positions (fills the A2 funding_usd column) | Next | A2 (column shipped) | — | n/a | A2 created `funding_usd` (currently 0/estimated); B2 makes it real. Not blocking A3/A4. |
| — | htf-strategy-quality-lift | Lift daily per-trade Sharpe above the DSR bar | keystone (standing) | ✅ harness trust-hardening | §5 PASS; allocator M4 | **binding keystone lever** | Still THE strategic lever, consciously deferred behind Net-Edge Reset — can't trust a Sharpe lift on gauges that were lying. Resume after Phase A lands. |
| — | ohlc-meta-veto-on-daily-strategies | H2 OHLC meta-veto on the daily book | Next | a Lever-2 survivor | §5 re-read | needs-backtest | Same Sharpe wall via trade-selection; after the keystone lever resumes. |

## Recently shipped (last 5)
| date | slug | commit | outcome | unblocked |
|------|------|--------|---------|-----------|
| 2026-07-23 | hl-a2-journal-net-truth | branch (uncommitted, stacked on A1) | Live journal rows now carry fee_usd/funding_usd/net_pnl_usd/net_realized_R + accounting_source='estimated', reusing A1's cost owner (fee = Σ per-leg ladder fees by linearity, no double-charge). Backfill script restates history (dry-run 425/~570). Promotion stays run-scoped so live rows never leak. test-hl 4390/1 · test 4506/1 · lint clean. | A3 (allocator net tilt), A4 (dashboard/EOD net), B2 (funding_usd column) |
| 2026-07-23 | hl-a1-honest-paper-costs | `0b6e6d2` (branch, unpushed) | Paper fills cost the honest 12 bps RT (2.5 fee/leg + 3.5 slip/leg; half-live-spread when present); drawdown guard nets slippage. paper↔harness parity @12 bps. test-hl 4374/1 · test 4490/1. | A2 (journal net truth) |
| 2026-07-21 | hl-kelly-sizing-estimator | PR #64 `e532e62` | SPEC-009 S4.3 rolling-Kelly estimator, wired behind `kelly_estimation_enabled` (off). Zero live change. | Nothing (orthogonal to keystone) |
| 2026-07-21 | HL PR-30 (completion audit, excursion timing, exit pins) | `0e56dcb` | Closed Snags #58/#59/#60; harness trustworthy for the Lever-2 measurement. | htf-strategy-quality-lift |
| 2026-07-20 | HL PR-28 (bar interval as derived fact) | `5392a21` | `bar_interval` measured from timestamp spacing, not asserted. | Harness trust-hardening |

## Drift / off-track flags
- **A1 + A2 are a stacked, unmerged pair.** A1 committed (`0b6e6d2`), A2 changes uncommitted — both on feature branches, nothing pushed. When `/finish` runs, the **A2 PR base must be the A1 branch, not master**, and A1's PR must merge first. Do not open A2 against master (it would show A1's diff too / merge out of order).
- **Notion Task Inbox: A2 (252) NOT closed** — same rule that (correctly) blocked closing A1 (251): no external-tracker "Done" write on uncommitted/unmerged code. Close A1 (251) + A2 (252) at merge/post-merge, not now. Feature parent correctly "In progress".
- **Backfill is a post-merge OPS action, not shipped state.** `scripts/backfill_hl_journal_net.py --db data/hl_trading.db --yes` must run on the LIVE VPS DB after A1+A2 merge to restate history. Until then the historical rows stay NULL-net (only newly-closed live trades get net).
- **Keystone lever `htf-strategy-quality-lift` still consciously paused** behind Net-Edge Reset. Correct, but track it: after Phase A (A3+A4) lands, it returns to Now. Don't let the interposed feature make it vanish.
- **Notion drift (pre-existing, carried):** "Phase 4 — Promotion Gate" feature still states PF≥1.3 vs shipped PF≥1.5; RESEARCH-001 Epic mis-marked "Done"; Roadmap page "Last reviewed 2026-07-09" is ~2 weeks stale (a `/weekly-review` is overdue).
