# PM Roadmap State
**Updated:** 2026-06-26T00:00 (first seed — pm-handoff dry-run)  **By:** pm-handoff (/ship)
**Last shipped:** pm-loop-phase1-handoff (tooling, this run) · trading HEAD at `e821086`
**Keystone check:** yes — the ranked Next (RESEARCH-001 Phase 0 + HTF calibration) directly advances the edge-validation gate. At-risk: Notion still files the harness epic as "M5.2, last" though the NOW section corrects it — the underlying epic ordering may lag the page.

## Now (active — at most 1–2)
- **RESEARCH-001 — meta-labeling research factory** — *ratification just landed; no story mid-implementation*
  - source: [Roadmap NOW](https://app.notion.com/p/3878d7681ede81b7aa79dec7bc34765b) · `Docs/Research_Specs/RESEARCH-001-meta-labeling-research-factory.md` · status: spec ratified, Phase 0 not started
  - rationale: spec + PF≥1.5 promotion bar + K-trial pre-registration all committed (`7291846`, `e821086`); Track-A data unlock shipped (`1c8792d`). The next concrete build is Phase 0.

## Next (ranked queue)
| # | spec / slug | title | priority | depends-on | blocks | edge-gate? | one-line rationale |
|---|-------------|-------|----------|------------|--------|-----------|--------------------|
| 1 | RESEARCH-001 Phase 0 | Scaffold `src/research/` + shared-feature parity contract + isolation test | NOW (ratified direction) | — (spec ratified, Track-A data shipped) | all later RESEARCH-001 phases (spike → labeling → promotion) | n-a (infra *for* the gate) | Foundation of the factory; the CLAUDE.md research-isolation boundary only comes into force once this lands. Clean, unblocked next step. |
| 2 | hl-htf-calibration | Interval-aware threshold calibration so HTF results are trustworthy | NEXT (A) | partial — interval-aware stop/cost-floor already landed (`2026-06-22-fix-hl-interval-aware-stop-cost-floor`) | trustworthy HTF re-base numbers | needs-backtest | Notion flags as "blocker for trustworthy results"; reconcile what already shipped before treating as fully blocking |
| 3 | hl-htf-rebase-setups | Lift structural setups off 1m onto 15m/1h/4h | NEXT (A) | #2 calibration | fee-surviving edge candidates | needs-backtest | cheapest path to a fee-surviving edge (gross move clears 12 bps) |
| 4 | hl-funding-carry-go | Re-validate dormant Funding Carry on Track-A funding archive | NEXT (B) | Track-A Phase B funding archive | enable the dormant carry plugin | needs-backtest | plugin ships dormant with cost geometry; flip on a recorded GO |
| 5 | hl-prune-live-book | Retire setups that don't survive fees at any timeframe | NEXT | edge verdicts from #2/#3 | cleaner net book | needs-backtest | depends on harness verdicts existing |

## Recently shipped (last 5)
| date | slug | commit | outcome | unblocked |
|------|------|--------|---------|-----------|
| 2026-06-25 | research-001-spec + PF bar + K-trial | `7291846` / `e821086` | ratified meta-labeling direction + PF≥1.5 promotion bar + K-trial pre-reg stub | RESEARCH-001 Phase 0 |
| 2026-06-25 | track-A archive replay | `1c8792d` | ArchiveDataSource + microstructure-gated preset | gates-ON fidelity measurement; Track-A funding archive path |
| 2026-06-24 | HTF candle backfill | `9f69901` | warm 1d/4h strategies on startup (403 bars, deployed) | HTF strategies can emit signals |
| 2026-06-23 | funding feed + carry (dormant) | n/a | funding accounting in pipeline + backtest; dormant carry plugin | carry ready to validate on Track-A |
| 2026-06-22 | backtest harness Phase 1 | n/a | Yahoo/OHLC validation suite (5 strats × 2 sym × 1d+1h) | the edge-measurement tool itself |

## Drift / off-track flags
- **Notion stale since 2026-06-22.** Track-A replay + RESEARCH-001 spec/PF-bar/K-trial shipped after the last weekly review — the roadmap's "Recently shipped" doesn't list them. Recommend a `/weekly-review` to re-rank Now/Next.
- **#2 calibration may be partly done.** HTF re-base (A) names "per-timeframe threshold calibration" as a blocker, but `fix-hl-interval-aware-stop-cost-floor` + `fix-hl-timeframe-aware-strategy-params` archived 2026-06-22. Reconcile remaining calibration scope before treating #2 as fully blocking #3.
- (Both are weekly-review items, not build blockers for #1.)
