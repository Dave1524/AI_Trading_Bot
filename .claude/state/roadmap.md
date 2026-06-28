# PM Roadmap State
**Updated:** 2026-06-27T20:15 (CPCV splitter shipped — DEV-B's last dependency-free atom; the meta-labeler/H2 model is now #1)  **By:** pm-handoff (/ship)
**Last shipped:** research-001-cpcv-splitter — `src/research/cpcv.py` (not committed; PASS, 19 tests). The S3 leakage-guard splitter (S=16/k=8 → 12,870 paths, purge + 1.1× embargo). Notion Task Inbox Story 121 + parent Feature → **In progress**.
**Keystone check:** yes — the H2 instrument is now fully assembled *except the model itself*. Track-B dataset path + the net-of-fee labeler + the CPCV validator all exist; the only thing between here and the GO/NO-GO is fitting `P(y=1)` under CPCV and reading the OOS net-of-fee lift. No unvalidated strategy promoted; the Track-A run stays gated behind a positive H2.

## Now (active — at most 1–2)
- **RESEARCH-001 — DEV-B Meta-Labelling** — *Phase 0, S2 labeler, label-gen harness, Track-B dataset path, **and now the CPCV splitter** all merged/shipped. DEV-B remaining = the meta-labeler model + the H2 verdict (Story 122).*
  - source: [Roadmap NOW→NEXT](https://app.notion.com/p/3878d7681ede81b7aa79dec7bc34765b) · [Spike Story 121](https://app.notion.com/p/38a8d7681ede81b384f0f9c6ba521107) · `Docs/Research_Specs/RESEARCH-001-meta-labeling-research-factory.md` §4, §6, §10
  - **State: every piece of the H2 harness is in place but the model.** Label set (`bt_trackB`, local + cheap) ✓, net-of-fee labels ✓, CPCV folds (`research/cpcv.py`) ✓. Next is `research-001-spike-meta-label-veto-model`: fit a price-feature meta-labeler over the CPCV folds, apply the net-of-fee veto, read the H2 GO/NO-GO.

## Next (ranked queue)
| # | spec / slug | title | priority | depends-on | blocks | edge-gate? | one-line rationale |
|---|-------------|-------|----------|------------|--------|-----------|--------------------|
| 1 | research-001-spike-meta-label-veto-model | Price-feature meta-labeler `P(y=1)` trained/validated over the CPCV folds + net-of-fee veto on `hl_trend_continuation` + **H2 verdict** | NEXT (DEV-B) | ✅ CPCV (#shipped) + ✅ Track-B set + `scikit-learn`/`lightgbm` install (`requirements-research.txt`) | DEV-C; **gates the Track-A run** | the keystone test itself | **All build-deps now shipped — only the toolchain install remains.** Run on Track-B first → GO/NO-GO. A *NO* kills the direction cheaply; a *YES* triggers Track-A confirmation. |
| 2 | research-001-track-a-label-generation-run | **GATED:** run the shipped harness on the VPS Track-A archive → faithful (gates-ON, real L2) ≥3k set | GATED behind #1 GO | a *positive* H2 on Track-B + harness merged + VPS deploy | DEV-D / promotion confidence | confirmation, not the gate | Only worth its cost (rsync/streaming-fix/VPS, or paid Tardis L2) **after** H2 looks promising. Harness + Track-B path already exist; this is faithful confirmation. |
| 3 | research-001-dev-c-sizing-registry | S4 bet sizing + experiment registry + DSR in reports | LATER | DEV-B | DEV-D; real DSR `N` | needs-backtest | DSR `N` is a guess without the trial ledger; CPCV folds now feed it. |
| 4 | research-001-dev-d-robustness | GARCH(1,1) ensemble + MC trade-shuffle ruin + VPIN gate | LATER | DEV-C | the full §5 gate | needs-backtest | What makes DSR>1 / PF≥1.5 / ruin≤1% evaluable (compensates for thin real data). |
| 5 | research-001-dev-e-shadow-live | First config through the §5 gate → shadow live | LATER | DEV-D + a config clearing the gate | North Star M4 advisory allocator | gate-gated | The only path out of `bt_*`. |

## Recently shipped (last 5)
| date | slug | commit | outcome | unblocked |
|------|------|--------|---------|-----------|
| 2026-06-27 | research-001-cpcv-splitter | uncommitted (`src/research/cpcv.py`) | Pure stdlib Combinatorial Purged CV splitter: S=16/k=8 → C(16,8)=12,870 lazy folds, purge on `[t0,t1]` overlap, forward embargo 1.1× vertical barrier. 19 `test_hl_*` tests; `/review` PASS (7/7 AC, 0 blockers); 0 live-file edits, isolation green. | the meta-labeler / H2 model (#1) — the last build-dep before the GO/NO-GO |
| 2026-06-27 | research-001-track-b-baselines (BL-0) | `247e230` (PR #28) | Dated anchor: live Binance USD-M perp feed, 4mo BTC 1m, all 9 strategies. **Every firing strategy net-negative after 12 bps** (best `range_reversion` −0.047 R/trade). | sharpens the H2 bar; anchors all DEV-B progress |
| 2026-06-27 | research-001-track-b-label-generation | `615a04d` (PR #27) | Gates-OFF OHLC label source on `LabelGenerator`: `OHLCCandleSource` + Binance USD-M ($0) + HL cross-check + `--source` → `variant=bt_trackB` + manifest. 18 tests, stdlib urllib, isolation green. | the meta-labeler / H2 — locally + cheaply (no VPS/L2/OOM) |
| 2026-06-27 | hl-track-a-label-generation | `8759636` | Source-agnostic net-of-fee label-generation **harness** (`LabelGenerator` + CLI; JSONL `variant=bt_*`); 18 tests. | Track-B generation + CPCV + meta-labeler |
| 2026-06-26 | research-spike-s2-net-of-fee-labeler | `07878b1` (PR #26) | Pure S2 triple-barrier net-of-fee labeler; 15 tests. | the labeling stage the harness consumes |

## Drift / off-track flags
- **No build-logic inversion — #1 is now genuinely unblocked.** With CPCV shipped, the meta-labeler model's only remaining dependency is the toolchain install. Order is `#1 (model+H2) → #2 (Track-A confirm, gated on a GO)`.
- **Toolchain for #1 — the one open action, now due.** `scikit-learn`/`lightgbm` (`requirements-research.txt`) not installed; budget `pip install -r requirements-research.txt` into #1. Everything upstream of it (labels, folds) is pure stdlib and already shipped.
- **Track-B fidelity caveat (carry into the H2 read) — anchored in BL-0.** Gates-OFF labels a **superset** population. A Track-B H2 **NO is trustworthy; a YES is directional** and needs the Track-A confirmation (#2) before promotion. `l2_imbalance` is never a model feature, so the feature→label physics is identical — the gap is distributional only.
- **BL-0 finding — the bar H2 must clear.** Every firing strategy is net-negative per trade after 12 bps (expectancy −0.047 … −0.148 R; `range_reversion`/`mean_reversion` least-negative, most headroom). H2 succeeds iff a net-of-fee veto lifts at least one `net_r(exp)` above 0 on held-out CPCV folds.
- **Commit pending:** CPCV ship is uncommitted (`/ship` does not auto-commit). Commit `src/research/cpcv.py` + tests + docs before / alongside starting #1, or it merges with the model slice.
- No keystone drift: DEV-B is the edge gate; no unvalidated strategy promoted.

> Resolved 2026-06-27 (kept for trail): CPCV (#1 prior) — DONE this session. "AC4 ≥3k is a live run" — DONE, BL-0 produced 63k-row sets. "Ship/harness uncommitted" (label-gen) — DONE, merged PR #27/#28.
