# PM Roadmap State
**Updated:** 2026-07-08 — **PIVOT (ADR-008):** first §5 read landed (all 4 A1 candidates NOT promotable, DSR-bound) **and** the gates-ON 1m Track-A run is **SHELVED**. Keystone redirected to daily-strategy edge on free 1d data.  **By:** pivot decision (this session) atop pm-handoff
**Last shipped:** research-001-a1-promotion-gate-read (this commit) · research-001-dev-c-experiment-registry + dsr-in-reports (**PR #39** `747a4f7`) · hl-track-a-a1-hl-ohlc-edge-proof (**PR #40** `d3253cb`)
**Keystone check:** advanced + redirected. The §5 gate returned an honest **NOT promotable** for every A1 candidate — `hl_range_reversion` clears PF (2.16/2.69) but fails **DSR** (per-trade Sharpe 0.14/0.27 ≪ deflated benchmark ~0.56–0.58), robust under N-sensitivity. **ADR-008** shelves the gates-ON 1m Track-A run (candleSnapshot capped ~5000 bars → 1m can't reach the archive years; L2 microstructure is a scalping signal irrelevant to the daily book we believe in). The binding constraint is per-trade Sharpe — a **strategy-quality** gap — so the keystone now runs on the daily candidates, which are testable over years for free (1d candles to 2020 + yfinance pre-HL proxy).

## Now (active — at most 1–2)
- **htf-strategy-quality-lift** (ADR-008 Lever 2 — the binding lever). Raise the daily candidates' per-trade Sharpe (entries/exits/filters) and/or add complementary daily strategies until one clears the ~0.56 DSR bar net of 12 bps. Brief: `.claude/briefs/htf-strategy-quality-lift.md`. This — not more data or rigor — is what can move a 0.14→0.56 gap.
  - Why now: the §5 read proved the wall is strategy quality; the daily harness is free and unblocked; a negative result here is itself the keystone's answer ("no daily edge clears fees").

## Next (ranked queue)
| # | spec / slug | title | priority | depends-on | blocks | edge-gate? | one-line rationale |
|---|-------------|-------|----------|------------|--------|-----------|--------------------|
| 1 | htf-strategy-quality-lift | Lift daily per-trade Sharpe above the DSR bar (binding lever) | NOW | ✅ free 1d harness | a defensible §5 PASS; allocator M4 | **binding keystone lever** | Only better trades move a 0.14-vs-0.56 gap; more data/rigor can't. |
| 2 | ohlc-meta-veto-on-daily-strategies | Re-point the H2 OHLC meta-veto at the daily book (does vetoing losers lift Sharpe?) | NEXT | a Lever-2 survivor to veto (or run on range_reversion baseline) | a §5 re-read | needs-backtest | Attacks the same Sharpe wall via trade-selection; reuses existing infra, no L2. |
| 3 | daily-strategy-cpcv-gate-read | Definitive §5 read with real CPCV OOS folds over the deepest window | LATER | a candidate that's actually *close* to the bar | a promotion verdict | needs-backtest | Rigor upgrade of the first-pass read; decision-relevant only once a candidate is marginal. |
| — | research-001-track-a-label-generation-run (gates-ON 1m Track-A) | ~~Gates-ON archive run → real OOS folds~~ | **SHELVED (ADR-008)** | — | — | dormant | 1m/L2 path shelved: candleSnapshot 1m can't reach the archive; microstructure irrelevant to daily. Revivable if a scalping strategy returns. |
| — | research-001-dev-c-bet-sizing | S4 bet sizing `g(P)` Normal-CDF (brief exists) | LATER | **a POSITIVE §5 read** | DEV-D | needs-backtest | Still gated — no positive read yet. |

## Recently shipped (last 5)
| date | slug | commit | outcome | unblocked |
|------|------|--------|---------|-----------|
| 2026-07-08 | research-001-a1-promotion-gate-read | branch (uncommitted) | First formal §5 read: seeded §7 registry from A1 journal (N=12, 8 trial Sharpes) via reproducible `a1_registry_seed.py`; gate reads → **all 4 HL candidates NOT promotable** (range_reversion PF 2.16/2.69 PASS but DSR 0.0%/0.01% FAIL; robust under N=6 & naive holding). Reproducible seed script committed; `data/research/*` gitignored. test-hl 2504 · test 4097/1 · lint green · /review PASS. | Confirms keystone thesis; scopes the next lever to gates-ON Track-A (real OOS folds) |
| 2026-07-08 | research-001-dev-c-experiment-registry + dsr-in-reports | `f3fd5ac`+`fd6715e` (**PR #39** `747a4f7`) | §7 append-only ledger + §5 gate report (pinned DSR, PF≥1.5, empirical trade-shuffle ruin) + CLI. | The §5 read just shipped (Next #1 → done); sizing substrate exists |
| 2026-07-08 | hl-track-a-a1-hl-ohlc-edge-proof | `c63f0f5` (**PR #40** `d3253cb`) | `HLCandleSource` + `--source hl`; 6 edge runs @12 bps over 2023→2026. range_reversion standout gross; ewmac 0-trades = window property. | The §5 read on a real-perp candidate (now done) |
| 2026-07-08 | hl-htf-b1-ewmac (residual) | `8ccbe76` (master) | ewmac.py docstring drift fixed. Zero behaviour change. | Removes a false "safe to modify" signal on a live strategy file |
| 2026-07-03 | research-001-adr007-dsr-power-rule | `5c84e92` (PR #37) | Cadence-sized DSR-power MinTRL replaces the 3,000-trade floor. | Track-A label-generation run (Now) |

## Drift / off-track flags
- **A1 §5 read is a FIRST-PASS, not a deflated verdict — do not over-read it either way.** The registry `trial_sharpes` are full-sample proxies (A1 had no CPCV folds), so the DSR is directional. It correctly gates OUT (nothing promoted), but a *positive* verdict could never come from this proxy either — a definitive read needs real CPCV OOS folds (`daily-strategy-cpcv-gate-read`, queue #3), relevant only once a candidate is close to the bar.
- **Direction pivot (ADR-008):** the roadmap's prior "gates-ON 1m Track-A run = the unlock" framing is retired. Do not re-open it without a scalping strategy in play — the daily book is the keystone path now. See `Docs/ADRs/ADR-008-shelve-1m-track-a-pivot-to-daily-edge.md`.
- **DEV-C bet sizing stays gated (reinforced).** The roadmap's "do NOT start sizing before a positive Track-A/§5 read" gate holds — this read was NOT positive. Keep sizing at LATER.
- **Notion Task Inbox: no exact match for `research-001-a1-promotion-gate-read` — closed nothing** (brief noted no dedicated story exists). The gate *machinery* feature ("[Feature] Phase 4 — Promotion Gate", `38a8d768…`) was already satisfied by PR #39 DEV-C, not this read — did not touch it (ambiguous; won't guess).
- **Notion drift for /weekly-review (pre-existing, not corrected unilaterally):** (1) the "Phase 4 — Promotion Gate" feature still states **PF≥1.3** while the shipped code raised the floor to **1.5** (2026-06-26); (2) the Roadmap page highlight still frames A1 as *awaiting* the §5 read — now done (NOT promotable); (3) RESEARCH-001 Epic mis-marked "Done" while phases remain.
