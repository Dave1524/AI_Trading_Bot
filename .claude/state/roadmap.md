# PM Roadmap State
**Updated:** 2026-06-27T18:30 (Track-B MERGED PR #27; BL-0 baselines captured PR #28; CPCV splitter is #1)  **By:** pm-handoff (manual — post-merge cleanup)
**Last shipped:** research-001-track-b-label-generation — **merged** PR #27 (`615a04d`); harness `8759636` on master. BL-0 strategy baselines in PR #28 (`247e230`). Notion Feature **Done**; Epic Backtest Harness In progress.
**Keystone check:** yes — H2 (does the net-of-fee veto lift cost-aware expectancy OOS?) is the gate, the dataset path is unblocked locally, and **BL-0 now quantifies the bar**: every raw strategy is net-negative after 12 bps (best `range_reversion` −0.047 R/trade), so the meta-labeler must lift at least one `net_r(exp)` above 0 OOS. No unvalidated strategy promoted; Track-A run stays gated behind a positive H2.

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
| 2026-06-27 | research-001-track-b-baselines (BL-0) | `247e230` (PR #28) | Dated performance anchor: live Binance USD-M perp feed, 4mo BTC 1m, all 9 strategies. **Every firing strategy net-negative after 12 bps** (best `range_reversion` −0.047 R/trade). LOCKED methodology + reproduce + append rule in `Docs/Research_Specs/RESEARCH-001-Track-B-Baselines.md`. | sharpens the H2 bar; anchors all DEV-B progress |
| 2026-06-27 | research-001-track-b-label-generation | `615a04d` (PR #27) | Gates-OFF OHLC label source on the source-agnostic `LabelGenerator`: `OHLCCandleSource` (provider-pluggable, paginated, disk-cached) + Binance USD-M perp ($0) default + HL `candleSnapshot` cross-check + `--source` switch → `variant=bt_trackB` + fidelity manifest. 18 tests; stdlib `urllib`, 0 live-file edits, isolation green. | the meta-labeler / H2 (#2) — locally + cheaply (no VPS/L2/OOM) |
| 2026-06-27 | hl-track-a-label-generation | `8759636` | Source-agnostic net-of-fee label-generation **harness** (`LabelGenerator` + `generate_labels` CLI; JSONL `variant=bt_*`); 18 tests, 0 live-file edits. | Track-B generation + CPCV + meta-labeler |
| 2026-06-26 | research-spike-s2-net-of-fee-labeler | `07878b1` (PR #26) | Pure S2 triple-barrier net-of-fee labeler; 15 tests | the labeling stage the harness consumes |
| 2026-06-26 | research-factory-phase0-data-conditioning-parity | `fe0f290` (PR #24) | S0 dedup + `ResearchFeatureBuilder` parity + isolation; 13 tests | DEV-B |

## Drift / off-track flags
- **Sequencing (not drift): #1 CPCV is the only dependency-free remaining H2 atom.** Track-B + harness are merged, so #2 (the model) waits only on #1 + the toolchain install. Order is `#1 → #2`. No build-logic inversion.
- **Toolchain for #2 — the one open action, due at #2, not now.** `scikit-learn`/`lightgbm` (`requirements-research.txt`) not installed; budget `pip install -r requirements-research.txt` into #2. #1 (CPCV) is pure stdlib + synthetic `[t0,t1]` windows and needs none of it.
- **Track-B fidelity caveat (carry into the H2 read) — now anchored in BL-0.** Gates-OFF labels a **superset** population. A Track-B H2 **NO is trustworthy; a YES is directional** and needs the Track-A confirmation (#3) before promotion. `l2_imbalance` is never a model feature, so the feature→label physics is identical — the gap is distributional only. Recorded in `Docs/Research_Specs/RESEARCH-001-Track-B-Baselines.md`.
- **BL-0 finding — the bar H2 must clear.** Every firing strategy is net-negative per trade after 12 bps (expectancy −0.047 … −0.148 R; `range_reversion`/`mean_reversion` least-negative, most headroom). This **confirms the keystone thesis** and sets H2's target: lift at least one `net_r(exp)` above 0 on held-out CPCV data.
- No keystone drift: DEV-B is the edge gate; no unvalidated strategy promoted.

> Resolved 2026-06-27 (kept for trail): "AC4 ≥3k is a live run, not CI" — DONE, BL-0 produced 63k-row sets. "Ship/harness uncommitted" — DONE, merged PR #27/#28.
