# PM Roadmap State
**Updated:** 2026-06-27T16:05 (Track-B label-generation SHIPPED; CPCV splitter promoted to #1)  **By:** pm-handoff (/ship)
**Last shipped:** research-001-track-b-label-generation — **commit PENDING** (uncommitted in worktree `infallible-turing-4d9368`; `/ship` does not auto-commit). Notion Feature **Done**; Epic Backtest Harness stays In progress.
**Keystone check:** yes — H2 (does the net-of-fee veto lift cost-aware expectancy OOS?) is the gate, and the **dataset path is now unblocked locally**: the Track-B gates-OFF OHLC label source ships, so H2 needs only the CPCV splitter + the meta-labeler model. No unvalidated strategy promoted; Track-A archive run stays gated behind a positive H2.

## Now (active — at most 1–2)
- **RESEARCH-001 — DEV-B Meta-Labelling** — *Phase 0 merged; S2 labeler merged; the label-generation harness merged; **Track-B dataset path shipped**. DEV-B remaining = CPCV splitter + meta-labeler / H2.*
  - source: [Roadmap NOW→NEXT](https://app.notion.com/p/3878d7681ede81b7aa79dec7bc34765b) · [[Epic] Backtest Harness](https://app.notion.com/p/38a8d7681ede819db80dc83c290d7dc3) · `Docs/Research_Specs/RESEARCH-001-meta-labeling-research-factory.md` §4, §6, §10
  - **State: the H2 instrument is now local + cheap.** `python -m research.generate_labels --source binance --symbols BTC ...` produces a `bt_trackB` net-of-12bps set with no VPS/L2/OOM. The two remaining DEV-B atoms (CPCV, model) are what stand between here and the GO/NO-GO.

## Next (ranked queue)
| # | spec / slug | title | priority | depends-on | blocks | edge-gate? | one-line rationale |
|---|-------------|-------|----------|------------|--------|-----------|--------------------|
| 1 | research-001-cpcv-splitter | Pure Combinatorial Purged CV splitter — S=16/k=8 → C(16,8)=12,870 paths, purge on `[t0,t1]` overlap, embargo 1.1× vertical barrier (§6) | NEXT (DEV-B) | label rows carry `t0_ms`/`t1_ms` — unit-testable on synthetic windows now (dependency-free) | the meta-labeler / H2 (#2) | needs-CPCV (H2 test infra) | **Smallest unblocked atom; the model can't be validated without it.** Brief stub exists: `.claude/briefs/research-001-cpcv-splitter.md`. |
| 2 | research-001-spike-meta-label-veto-model | Price-feature meta-labeler `P(y=1)` under CPCV + net-of-fee veto on `hl_trend_continuation` + **H2 verdict** | NEXT (DEV-B) | #1 CPCV + the shipped Track-B set + `scikit-learn`/`lightgbm` install | DEV-C; **gates the Track-A run** | the keystone test itself | Run on Track-B first → GO/NO-GO. A *NO* kills the direction cheaply; a *YES* triggers the Track-A confirmation. |
| 3 | research-001-track-a-label-generation-run | **GATED:** run the shipped harness on the VPS Track-A archive → faithful (gates-ON, real L2) ≥3k set | GATED behind #2 GO | a *positive* H2 on Track-B + the harness merged + VPS deploy | DEV-D / promotion confidence | confirmation, not the gate | Only worth its cost (rsync/streaming-fix/VPS, or paid Tardis L2) **after** H2 looks promising. The harness + Track-B path already exist; this is the faithful-confirmation step. |
| 4 | research-001-dev-c-sizing-registry | S4 bet sizing + experiment registry + DSR in reports | LATER | DEV-B | DEV-D; real DSR `N` | needs-backtest | DSR `N` is a guess without the trial ledger. |
| 5 | research-001-dev-d-robustness | GARCH(1,1) ensemble + MC trade-shuffle ruin + VPIN gate | LATER | DEV-C | the full §5 gate | needs-backtest | What actually makes DSR>1 / PF≥1.5 / ruin≤1% evaluable (compensates for thin real data). |
| 6 | research-001-dev-e-shadow-live | First config through the §5 gate → shadow live | LATER | DEV-D + a config clearing the gate | North Star M4 advisory allocator | gate-gated | The only path out of `bt_*`. |

## Recently shipped (last 5)
| date | slug | commit | outcome | unblocked |
|------|------|--------|---------|-----------|
| 2026-06-27 | research-001-track-b-label-generation | PENDING (worktree) | Gates-OFF OHLC label source on the source-agnostic `LabelGenerator`: `OHLCCandleSource` (provider-pluggable, paginated, disk-cached) + Binance ($0) default + HL `candleSnapshot` cross-check + `--source` switch → `variant=bt_trackB` + fidelity manifest. 18 tests; stdlib `urllib`, 0 live-file edits, isolation green. | the meta-labeler / H2 (#2) — locally + cheaply (no VPS/L2/OOM) |
| 2026-06-27 | hl-track-a-label-generation | `8759636` | Source-agnostic net-of-fee label-generation **harness** (`LabelGenerator` + `generate_labels` CLI; JSONL `variant=bt_*`); 18 tests, 0 live-file edits. | Track-B generation + CPCV + meta-labeler |
| 2026-06-26 | research-spike-s2-net-of-fee-labeler | `07878b1` (PR #26) | Pure S2 triple-barrier net-of-fee labeler; 15 tests | the labeling stage the harness consumes |
| 2026-06-26 | research-factory-phase0-data-conditioning-parity | `fe0f290` (PR #24) | S0 dedup + `ResearchFeatureBuilder` parity + isolation; 13 tests | DEV-B |
| 2026-06-26 | pm-loop-phase1-handoff | `97961f9` | roadmap state + `pm-handoff` skill | reconciled next-step each ship |

## Drift / off-track flags
- **Two unbroken H2 dependencies remain — #1 CPCV is the only dependency-free one.** Track-B is shipped, so #2 (the model) now waits only on #1 + the `scikit-learn`/`lightgbm` install. Recommend #1 next; #2 follows once CPCV lands. No build-logic inversion.
- **Track-B fidelity caveat (carry into the H2 read).** Gates-OFF labels a **superset** population (entries the live L2 gate would reject). A Track-B H2 **NO is trustworthy; a YES is directional** and needs the Track-A confirmation (#3) before promotion. `l2_imbalance` is never a model feature, so the feature→label physics is identical — the gap is distributional only.
- **AC4 (≥3k rows) is a live run, not CI.** The CLI prints the `≥3000` check; the real months-of-BTC figure needs a network fetch (`--source binance ... --out data/research/labels_trackB.jsonl`). Do this as the first step of #2 to size the training set.
- **Toolchain for #2.** `scikit-learn`/`lightgbm` (`requirements-research.txt`) not installed; budget the install into #2. #1 is dependency-free (pure stdlib + synthetic `[t0,t1]` windows).
- **This ship + the harness ship are local/uncommitted-here.** #1 (CPCV) is independent code and can start without a merge; the Track-A run (#3) needs the harness + Track-B merged + on the VPS.
- No keystone drift: DEV-B is the edge gate; no unvalidated strategy promoted.
