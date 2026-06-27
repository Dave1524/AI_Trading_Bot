# PM Roadmap State
**Updated:** 2026-06-27T13:10 (Track-B dataset path added; Track-A archive run gated behind a positive H2)  **By:** pm-handoff (manual — sprint re-rank)
**Last shipped:** hl-track-a-label-generation (`research-001-track-a-label-generation`) — **commit PENDING** (uncommitted in worktree `magical-mclean-7c89ed`). Slice-1 labeler MERGED to master (`07878b1` via PR #26 `5dd0e95`). The harness is **source-agnostic**, so Track-B is just a new data source on it.
**Keystone check:** yes — H2 (does the net-of-fee veto lift cost-aware expectancy OOS?) is the gate. The dataset path is now **Track-B-first** (low-cost OHLC API, gates-OFF) because H2 is a GO/NO-GO, not a promotable Sharpe, and `l2_imbalance` is never a model feature. **Track-A archive replay is gated behind a positive H2.** No unvalidated strategy promoted.

## Now (active — at most 1–2)
- **RESEARCH-001 — DEV-B Meta-Labelling** — *Phase 0 merged; S2 labeler merged; the label-generation harness shipped. DEV-B remaining = Track-B dataset (cheap, local) + CPCV splitter + meta-labeler / H2.*
  - source: [Roadmap NOW→NEXT](https://app.notion.com/p/3878d7681ede81b7aa79dec7bc34765b) · [[Epic] Backtest Harness](https://app.notion.com/p/38a8d7681ede819db80dc83c290d7dc3) · `Docs/Research_Specs/RESEARCH-001-meta-labeling-research-factory.md` §4, §6, §10
  - **Decision (2026-06-27): build the dataset Track-B first** (API/OHLC, gates-OFF) to answer H2 locally — no VPS/rsync/L2/OOM. Track-A archive run becomes a *confirmation step gated behind a positive H2*. Rationale in `.claude/briefs/research-001-track-b-label-generation.md`.

## Next (ranked queue)
| # | spec / slug | title | priority | depends-on | blocks | edge-gate? | one-line rationale |
|---|-------------|-------|----------|------------|--------|-----------|--------------------|
| 1 | research-001-track-b-label-generation | Gates-OFF OHLC label set via a low-cost API (default **Binance klines, $0**) on the shipped `LabelGenerator` + a `--source` switch | NEXT (DEV-B) | shipped harness (source-agnostic) | the meta-labeler / H2 (#3) | data infra *for* the H2 gate | **Unblocks H2 locally + cheaply** — no VPS/rsync/L2/OOM, years of data → ≥3k trivially. Brief ready (incl. costed providers). The smartest first instrument for a GO/NO-GO. |
| 2 | research-001-cpcv-splitter | Pure Combinatorial Purged CV splitter — S=16/k=8, purge on `[t0,t1]` overlap, embargo 1.1× vertical barrier (§6) | NEXT (DEV-B) | label rows carry `t0_ms`/`t1_ms` — unit-testable on synthetic windows now | the meta-labeler / H2 (#3) | needs-CPCV (H2 test infra) | Dependency-free; can land in parallel with #1. The model can't be validated without it. |
| 3 | research-001-spike-meta-label-veto-model | Price-feature meta-labeler `P(y=1)` under CPCV + net-of-fee veto on `hl_trend_continuation` + **H2 verdict** | NEXT (DEV-B) | #1 Track-B set + #2 CPCV + `scikit-learn`/`lightgbm` install | DEV-C; **gates the Track-A run** | the keystone test itself | Run on Track-B first → GO/NO-GO. A *NO* kills the direction cheaply; a *YES* triggers the Track-A confirmation. |
| 4 | research-001-track-a-label-generation-run | **GATED:** run the shipped harness on the VPS Track-A archive → faithful (gates-ON, real L2) ≥3k set | GATED behind #3 GO | a *positive* H2 on Track-B + this ship merged + VPS deploy | DEV-D / promotion confidence | confirmation, not the gate | Only worth its cost (rsync/streaming-fix/VPS care, or paid Tardis L2) **after** H2 looks promising. The harness already exists; this is the operational + faithful-confirmation step. |
| 5 | research-001-dev-c-sizing-registry | S4 bet sizing + experiment registry + DSR in reports | LATER | DEV-B | DEV-D; real DSR `N` | needs-backtest | DSR `N` is a guess without the trial ledger. |
| 6 | research-001-dev-d-robustness | GARCH(1,1) ensemble + MC trade-shuffle ruin + VPIN gate | LATER | DEV-C | the full §5 gate | needs-backtest | What actually makes DSR>1 / PF≥1.5 / ruin≤1% evaluable (compensates for thin real data). |
| 7 | research-001-dev-e-shadow-live | First config through the §5 gate → shadow live | LATER | DEV-D + a config clearing the gate | North Star M4 advisory allocator | gate-gated | The only path out of `bt_*`. |

## Recently shipped (last 5)
| date | slug | commit | outcome | unblocked |
|------|------|--------|---------|-----------|
| 2026-06-27 | hl-track-a-label-generation | PENDING (worktree) | Source-agnostic net-of-fee label-generation **harness** (`LabelGenerator` + `generate_labels` CLI; JSONL `variant=bt_*` under `data/research/`); 18 tests, 0 live-file edits. Dataset run pending (now Track-B-first). | Track-B generation (#1) + CPCV (#2) + meta-labeler (#3) |
| 2026-06-26 | research-spike-s2-net-of-fee-labeler | `07878b1` (PR #26) | Pure S2 triple-barrier net-of-fee labeler; 15 tests | the labeling stage the harness consumes |
| 2026-06-26 | research-factory-phase0-data-conditioning-parity | `fe0f290` (PR #24) | S0 dedup + `ResearchFeatureBuilder` parity + isolation; 13 tests | DEV-B |
| 2026-06-26 | pm-loop-phase1-handoff | `97961f9` | roadmap state + `pm-handoff` skill | reconciled next-step each ship |
| 2026-06-25 | track-A archive replay | `1c8792d` | ArchiveDataSource + microstructure preset | the (now H2-gated) Track-A label data source |

## Drift / off-track flags
- **Track-A archive run is now GATED behind a positive H2 (deliberate).** It is no longer the immediate critical path — building the faithful (heavy: rsync/streaming-fix/VPS, or paid Tardis L2) set before H2 is validated would be effort-ahead-of-evidence. The harness already exists; the *run* waits for H2 GO. Notion Feature stays "In progress" (harness shipped) with a gate note.
- **Track-B fidelity caveat (carry into the H2 read).** Gates-OFF labels a **superset** population (entries the live L2 gate would reject). A Track-B H2 **NO is trustworthy; a YES is directional** and needs the Track-A confirmation (#4) before promotion. `l2_imbalance` is never a model feature, so the feature→label physics is identical — the gap is distributional only.
- **Providers: $0, no new live dep.** Default Binance public `klines` (stdlib `urllib`, years of 1m); HL `candleSnapshot` perp-native cross-check; Tardis/Kaiko (paid) flagged ONLY for the eventual Track-A L2 confirmation.
- **Toolchain for #3.** `scikit-learn`/`lightgbm` (`requirements-research.txt`) not installed; budget the install into #3. #1 and #2 are dependency-free.
- **This ship uncommitted.** Track-B (#1) + CPCV (#2) are independent code and can start without the merge; the Track-A run (#4) needs it merged + on the VPS.
- No keystone drift: DEV-B is the edge gate; no unvalidated strategy promoted.
