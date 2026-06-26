# PM Roadmap State
**Updated:** 2026-06-26T10:00 (post-/ship RESEARCH-001 Phase 0)  **By:** pm-handoff (/ship)
**Last shipped:** research-factory-phase0-data-conditioning-parity — **commit PENDING** (uncommitted in worktree `cranky-mayer-4c0aa3`; `/ship` leaves the commit to Dave) · trading master HEAD still at `97961f9`
**Keystone check:** yes — Phase 0 lands the parity-proven feature foundation (train-serve skew = #1 prod risk); the ranked Next (DEV-B: net-of-fee labels → meta-labeler) is the **direct H2 test** of whether meta-labeling lifts net-of-fee expectancy. This IS the edge gate, not a detour.

## Now (active — at most 1–2)
- **RESEARCH-001 — DEV-B Meta-Labelling** — *Phase 0 (DEV-A Foundation) just shipped; DEV-B is the active batch*
  - source: [Roadmap NOW→NEXT](https://app.notion.com/p/3878d7681ede81b7aa79dec7bc34765b) · [RESEARCH-001 epic](https://app.notion.com/p/38a8d7681ede81b3b491e8a245b5f16e) · `Docs/Research_Specs/RESEARCH-001-meta-labeling-research-factory.md` §10 (Spike row)
  - rationale: Phase 0 gives clean S0 events + bit-identical research features. DEV-B generates the net-of-fee labeled dataset and trains the price-feature meta-labeler under CPCV → tests H2.

## Next (ranked queue)
| # | spec / slug | title | priority | depends-on | blocks | edge-gate? | one-line rationale |
|---|-------------|-------|----------|------------|--------|-----------|--------------------|
| 1 | research-001-track-a-label-generation | S2 net-of-fee triple-barrier labels on `hl_trend_continuation` via Track-A replay → ≥3–5k labeled trades | NEXT (DEV-B) | Phase 0 (**pending commit**) + Track-A replay (`1c8792d` ✓) | the meta-labeler spike (#2) | n-a (data infra *for* the gate) | Build-logic-first half of DEV-B: the meta-labeler can't train without the labeled matrix. Smallest concrete next build; reuses S0 + parity features. |
| 2 | research-001-spike-meta-label-veto | Price-feature meta-labeler under CPCV; net-of-fee veto on `hl_trend_continuation` | NEXT (DEV-B) | #1 labeled dataset | DEV-C sizing/registry | needs-CPCV (the H2 test itself) | The keystone test — does the veto lift cost-aware expectancy OOS? Reject H2 if not. |
| 3 | research-001-dev-c-sizing-registry | S4 López de Prado bet sizing + experiment registry + DSR wired into reports | LATER | DEV-B | DEV-D robustness; real DSR `N` | needs-backtest | DSR's `N` is a guess without the append-only trial ledger. |
| 4 | research-001-dev-d-robustness | GARCH(1,1) ensemble + MC trade-shuffle ruin + VPIN toxicity gate | LATER | DEV-C | the full §5 promotion gate | needs-backtest | Makes the DSR>1 / PF≥1.5 / ruin≤1% gate evaluable end-to-end. |
| 5 | research-001-dev-e-shadow-live | First config through the §5 gate → shadow live | LATER | DEV-D + a config that clears the gate | North Star M4 advisory allocator | gate-gated | The only path out of `bt_*`; nothing promotes until DSR>1@95% · PF≥1.5 net · ruin≤1%. |

## Recently shipped (last 5)
| date | slug | commit | outcome | unblocked |
|------|------|--------|---------|-----------|
| 2026-06-26 | research-factory-phase0-data-conditioning-parity | PENDING (worktree) | S0 dedup conditioning + `ResearchFeatureBuilder` bit-identical (`==`) to live engine + isolation guard; 13 tests, 0 live-file edits | DEV-B label generation + meta-labeler spike |
| 2026-06-26 | pm-loop-phase1-handoff | `97961f9` | shared roadmap state + `pm-handoff` baton skill | a reconciled next-step recommendation each ship |
| 2026-06-25 | research-001-spec + PF bar + K-trial | `7291846` / `e821086` | ratified meta-labeling direction + PF≥1.5 promotion bar + K-trial pre-reg | RESEARCH-001 Phase 0 |
| 2026-06-25 | track-A archive replay | `1c8792d` | ArchiveDataSource + microstructure-gated preset | gates-ON fidelity; the label-generation data source |
| 2026-06-25 | HTF re-basing epic (A1–A2–A3–P–B1–B2) | `69f2530` merge | interval-aware stops + per-tf calibration; GO @1d; EWMAC GO@1d; prune | closes the entire NEXT (A) prong + its calibration backlog |

## Drift / off-track flags
- **Phase 0 is uncommitted (build-logic blocker for DEV-B).** `src/research/` lives only in worktree `cranky-mayer-4c0aa3`; trading master HEAD is still `97961f9`. DEV-B #1 imports `src/research/` (S0 + features), so **commit + merge Phase 0 before starting DEV-B** — otherwise the next build starts on a base that lacks the package. Recommend Dave review + commit this ship first.
- **Prior two drift flags RESOLVED:** Notion re-reviewed 2026-06-26 (no longer stale); the HTF per-timeframe calibration backlog is explicitly CLOSED on the roadmap (epic done 06-25) — no longer a blocker for anything.
- No keystone drift: DEV-B is the edge gate, correctly ranked into Now.
