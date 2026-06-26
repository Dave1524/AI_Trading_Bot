# PM Roadmap State
**Updated:** 2026-06-26T14:10 (post-/ship RESEARCH-001 Meta-Label Veto spike, slice 1)  **By:** pm-handoff (/ship)
**Last shipped:** research-spike-s2-net-of-fee-labeler — **commit PENDING** (uncommitted in worktree `laughing-lamarr-76a7c5`; `/ship` leaves the commit to Dave). Phase 0 is now MERGED to master (`fe0f290` via PR #24 `ae91fdf`).
**Keystone check:** yes — the S2 net-of-fee labeler is the supervised target the whole H2 test rests on (`y=1` iff a trade clears 12 bps net). The ranked Next (Track-A label generation → meta-labeler under CPCV) is the **direct H2 test** of whether the veto lifts cost-aware expectancy OOS. This IS the edge gate.

## Now (active — at most 1–2)
- **RESEARCH-001 — DEV-B Meta-Labelling** — *Phase 0 (DEV-A) merged; the S2 labeling primitive just shipped; DEV-B label generation + model is the active batch*
  - source: [Roadmap NOW→NEXT](https://app.notion.com/p/3878d7681ede81b7aa79dec7bc34765b) · [RESEARCH-001 epic](https://app.notion.com/p/38a8d7681ede81b3b491e8a245b5f16e) · `Docs/Research_Specs/RESEARCH-001-meta-labeling-research-factory.md` §4, §10 (Spike row)
  - rationale: clean S0 events + bit-identical research features (Phase 0) + the net-of-fee labeling primitive (this ship) are now in place. DEV-B generates the ≥3–5k labeled dataset and trains the price-feature meta-labeler under CPCV → tests H2.

## Next (ranked queue)
| # | spec / slug | title | priority | depends-on | blocks | edge-gate? | one-line rationale |
|---|-------------|-------|----------|------------|--------|-----------|--------------------|
| 1 | research-001-track-a-label-generation | Replay Track-A archive × `hl_trend_continuation` → feed each entry through `label_triple_barrier` → write ≥3–5k labeled rows (features + `y` + `t1`) under `data/research/` | NEXT (DEV-B) | this ship (labeler, **pending commit**) + Track-A replay (`1c8792d` ✓) + Phase 0 (`fe0f290` ✓ merged) | the meta-labeler model (#2) | n-a (data infra *for* the gate) | Build-logic-first half of DEV-B: the model can't train without the labeled matrix. The labeler now exists + is tested — this wires it to real replayed signals. Reuses `ResearchFeatureBuilder` for the feature columns. (May want pandas/pyarrow for a parquet store — research deps, not yet installed; JSONL keeps it dependency-free.) |
| 2 | research-001-spike-meta-label-veto-model | Price-feature meta-labeler `P(y=1)` under CPCV (S=16/k=8, purge on `t1`, 1.1× embargo) + net-of-fee veto on `hl_trend_continuation` + H2 verdict | NEXT (DEV-B) | #1 labeled dataset | DEV-C sizing/registry | needs-CPCV (the H2 test itself) | The keystone test — does the veto lift cost-aware expectancy OOS? **Requires installing `scikit-learn`/`lightgbm`** (`requirements-research.txt`). The pure CPCV splitter (combinatorics over `t1` windows) is a clean dependency-free sub-slice that can land first/in parallel. |
| 3 | research-001-dev-c-sizing-registry | S4 López de Prado bet sizing + experiment registry + DSR wired into reports | LATER | DEV-B | DEV-D robustness; real DSR `N` | needs-backtest | DSR's `N` is a guess without the append-only trial ledger. |
| 4 | research-001-dev-d-robustness | GARCH(1,1) ensemble + MC trade-shuffle ruin + VPIN toxicity gate | LATER | DEV-C | the full §5 promotion gate | needs-backtest | Makes the DSR>1 / PF≥1.5 / ruin≤1% gate evaluable end-to-end. |
| 5 | research-001-dev-e-shadow-live | First config through the §5 gate → shadow live | LATER | DEV-D + a config that clears the gate | North Star M4 advisory allocator | gate-gated | The only path out of `bt_*`; nothing promotes until DSR>1@95% · PF≥1.5 net · ruin≤1%. |

## Recently shipped (last 5)
| date | slug | commit | outcome | unblocked |
|------|------|--------|---------|-----------|
| 2026-06-26 | research-spike-s2-net-of-fee-labeler | PENDING (worktree) | Pure S2 triple-barrier net-of-fee labeler (`label_triple_barrier` + `barriers_from_plans`); `y=1` iff net R after 12 bps > 0; `t1` purge window; censoring; reuses `resolve_bar_exit`; 15 tests, 0 live-file edits | the shared labeling stage for Track-A label gen (#1) + the meta-labeler spike (#2) |
| 2026-06-26 | research-factory-phase0-data-conditioning-parity | `fe0f290` (merged PR #24) | S0 dedup conditioning + `ResearchFeatureBuilder` bit-identical (`==`) to live engine + isolation guard; 13 tests | DEV-B label generation + meta-labeler spike |
| 2026-06-26 | pm-loop-phase1-handoff | `97961f9` | shared roadmap state + `pm-handoff` baton skill | a reconciled next-step recommendation each ship |
| 2026-06-25 | research-001-spec + PF bar + K-trial | `7291846` / `e821086` | ratified meta-labeling direction + PF≥1.5 promotion bar + K-trial pre-reg | RESEARCH-001 Phase 0 |
| 2026-06-25 | track-A archive replay | `1c8792d` | ArchiveDataSource + microstructure-gated preset | gates-ON fidelity; the label-generation data source |

## Drift / off-track flags
- **This slice is uncommitted (build-logic blocker for DEV-B #1).** `src/research/labeling.py` lives only in worktree `laughing-lamarr-76a7c5`. Track-A label generation (#1) imports `research.labeling`, so **commit + merge this ship before starting #1** — otherwise the next build starts on a base that lacks the labeler. Recommend Dave review + commit this ship first.
- **Toolchain prerequisite for #2 (not a blocker for #1).** The meta-labeler model needs `scikit-learn`/`lightgbm` from `requirements-research.txt`, which are **not installed** in the venv. Budget an install step into the #2 brief; #1 can stay dependency-free (JSONL label store) if it avoids parquet.
- **Notion ordering refinement.** The Notion DEV-B list shows "Spike — Meta-Label Veto" and "Track-A Label Generation" without internal order; build-logic ranks **Track-A label generation first** (the model can't train without its dataset). Notion last reviewed 2026-06-26 (fresh) — no staleness drift.
- **Prior "Phase 0 uncommitted" flag RESOLVED** — Phase 0 merged to master via PR #24 (`ae91fdf`).
- No keystone drift: DEV-B is the edge gate, correctly ranked into Now; no unvalidated strategy promoted.
