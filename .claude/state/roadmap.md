# PM Roadmap State
**Updated:** 2026-07-23 — A1 (honest paper costs) shipped on branch; Dave has interposed the **Net-Edge Reset** feature (P1-Critical, Dev-Order 250) ahead of the standing keystone lever. Phase A now in progress (1 of 4 stories done).  **By:** pm-handoff (/ship)
**Last shipped:** hl-a1-honest-paper-costs (branch `hl-a1-honest-paper-costs`, **not yet committed/merged**)
**Keystone check:** Net-Edge Reset IS keystone-consistent — honest gauges are a prerequisite to trusting ANY future edge read (incl. the Lever-2 Sharpe lift). A1 made paper fills cost the honest 12 bps RT (fee+slippage) matching the harness; it does not itself measure edge, but it removes a ~2.4× cost understatement that would have corrupted every downstream read.

## Now (active — at most 1–2)
- **Net-Edge Reset · Phase A — Honest gauges** (Notion feature `3a58d768…f848a6a`, Status: In progress). Sequenced story-by-story per Dave (2026-07-23):
  - ✅ **A1 (251)** honest paper-fill costs — shipped, branch `hl-a1-honest-paper-costs`, awaiting commit/merge.
  - ▶ **A2 (252)** journal net truth — **the next thing to do**; unblocked by A1; A3+A4 depend on it.
  - **A3 (253)** allocator on net R · **A4 (254)** dashboard/EOD net — both blocked on A2.
  - Why now: measurement-first is Dave's locked decision — "fix measurement before touching any strategy; the allocator-on-gross is actively harmful today."

## Next (ranked queue)
| # | spec / slug | title | priority | depends-on | blocks | edge-gate? | one-line rationale |
|---|-------------|-------|----------|------------|--------|-----------|--------------------|
| 1 | hl-a2-journal-net-truth | A2 — journal writes net_pnl/net_R/fees (+570 backfill) | P1 (Now) | ✅ A1 (merge first) | A3, A4 | n/a | Build-logic: every downstream net surface (allocator, dashboard, EOD) reads these fields; nothing in Phase A proceeds without it. |
| 2 | hl-a3-allocator-net-tilt | A3 — allocator tilts on NET R (kill gross tilt) | P1 | A2 | — | n/a | The one actively-harmful defect: gross tilt up-weighted the biggest net loser. Ship right after A2. |
| 3 | hl-a4-dashboard-eod-net | A4 — net on dashboard + EOD, no unlabeled gross | P3 | A2 | — | n/a | Closes the daily-read blindness; frontend gate (typecheck + npm test:ui). |
| — | htf-strategy-quality-lift | Lift daily per-trade Sharpe above the DSR bar | keystone (standing) | ✅ harness trust-hardening | §5 PASS; allocator M4 | **binding keystone lever** | Still THE strategic lever, but consciously deferred behind Net-Edge Reset — you can't trust a Sharpe lift measured on gauges that were lying. Resume after Phase A honest gauges land. |
| — | ohlc-meta-veto-on-daily-strategies | H2 OHLC meta-veto on the daily book | Next | a Lever-2 survivor | §5 re-read | needs-backtest | Same Sharpe wall via trade-selection; after the keystone lever resumes. |

## Recently shipped (last 5)
| date | slug | commit | outcome | unblocked |
|------|------|--------|---------|-----------|
| 2026-07-23 | hl-a1-honest-paper-costs | branch (uncommitted) | Paper fills now cost the honest 12 bps RT (2.5 fee/leg from the one owner + 3.5 slip/leg; half-live-spread when present); ended zero-slippage mark fills; paper↔harness parity test @12 bps; drawdown guard nets slippage too. test-hl 4374/1 · test 4490/1 · lint clean. | A2 (journal net truth) — the whole Phase A chain reads honest fill costs |
| 2026-07-21 | hl-kelly-sizing-estimator | PR #64 `e532e62` | SPEC-009 S4.3 rolling-Kelly estimator, wired behind `kelly_estimation_enabled` (off). Zero live change. | Nothing (orthogonal to keystone) |
| 2026-07-21 | HL PR-30 (completion audit, excursion timing, exit pins) | `0e56dcb` | Closed Snags #58/#59/#60; harness now trustworthy for the Lever-2 measurement. | htf-strategy-quality-lift |
| 2026-07-20 | HL PR-28 (bar interval as derived fact) | `5392a21` | `bar_interval` measured from timestamp spacing, not asserted. | Harness trust-hardening |
| 2026-07-20 | HL PR-27 (exit policy v2, ladder stop) | `af73539` | A stop the bar creates resolves against that bar (was one bar late). | Harness trust-hardening |

## Drift / off-track flags
- **A1 is uncommitted** — `/ship` never commits. The Notion A1 story (251) is still "Planned"; closing it to Done was correctly **denied** (external-tracker write on uncommitted code). Close it in `/finish`/post-merge, not now. The Feature parent WAS moved to "In progress" (accurate — Phase A has begun).
- **Keystone lever `htf-strategy-quality-lift` is now consciously paused** behind Net-Edge Reset. This is correct (honest gauges first) but track it: after Phase A lands, it returns to Now. Don't let the interposed feature make it vanish.
- **Notion Task Inbox: A1 (251) NOT closed** (write denied, code uncommitted) — reconcile at merge. A2/A3/A4 remain "Planned".
- **Notion drift (pre-existing, carried, not corrected unilaterally):** "Phase 4 — Promotion Gate" feature still states PF≥1.3 vs shipped PF≥1.5; RESEARCH-001 Epic mis-marked "Done" while phases remain; Roadmap page "Last reviewed 2026-07-09" is ~2 weeks stale (a `/weekly-review` is overdue).
