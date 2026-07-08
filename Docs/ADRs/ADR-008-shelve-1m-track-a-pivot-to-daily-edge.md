# ADR-008: Shelve the 1m Track-A candle backfill; pivot the keystone to daily-strategy edge validation

**Status:** Accepted
**Date:** 2026-07-08
**Deciders:** Dave Hamelink
**Supersedes (partially):** ADR-007's "gates-ON Track-A confirmation" as the named next unlock — the
sample-sufficiency reasoning in ADR-007 stands; only the *next action* it pointed to is redirected.

---

## Context

RESEARCH-001 named the "gates-ON Track-A confirmation" as the unlock for the keystone (*does any
strategy clear ~12 bps net?*). Concretely that required: take the 1-minute `hl_trend_continuation`
strategy — whose entry gate reads real order-book (L2) imbalance — and replay it over years of real
Hyperliquid L2 history, net of fees, to see whether real microstructure sharpens the thin H2
meta-label lift (+0.007 R, within noise) into a promotable edge.

Executing that needed **1-minute candles aligned to the L2 archive** (the label generator only emits a
row on a `Candle` event; the AWS `hyperliquid-archive` carries L2 + `asset_ctxs` but **no candles**).
Two probes on 2026-07-08 reframed the whole effort:

1. **HL `candleSnapshot` is capped at ~5000 bars per interval** (probed live against `api.hyperliquid.xyz`):

   | interval | oldest servable | reach |
   |---|---|---|
   | **1m** | **~3.5 days back** | ~5000 min |
   | 5m | ~17 days | ~5000 bars |
   | 15m | ~52 days | ~5000 bars |
   | 1h | ~208 days | ~5000 bars |
   | 1d | **back to 2020** | ~2125 bars |

   The gates-ON primary is **1m**. `candleSnapshot` serves 1m for only ~3.5 days — **zero overlap**
   with the L2 archive (2023-04-15 → 2026-06-01). Real 1m bars over the archive years are
   **structurally impossible to fetch**; the only way to get them is to **synthesize** 1m OHLC from the
   L2 mid-price stream (volume/trades = 0). Verified parity-clean *for this strategy*
   (`trend.py` gates only on 5m EMAs, ADX, and real L2 imbalance — no volume), but it is a build-it
   substrate, not real bars.

2. **The daily promotion-gate read already ran (2026-07-08) and its binding constraint is strategy
   quality, not data.** On the A1 real-perp daily journal, all four candidates are NOT promotable —
   and the gate that fails is **DSR, not PF**:

   | Candidate | Sym | n | sr/trade | DSR bar | PF | Verdict |
   |---|---|---|---|---|---|---|
   | `hl_range_reversion` | BTC | 84 | 0.143 | ~0.56 | **2.16** | DSR FAIL |
   | `hl_range_reversion` | ETH | 63 | 0.271 | ~0.58 | **2.69** | DSR FAIL |

   `range_reversion` clears the profit-factor floor comfortably; its **per-trade risk-adjusted return
   (Sharpe 0.14–0.27) is far below the deflated benchmark (~0.56).** More order-book microstructure on
   a *different, paused* strategy does not address that gap.

### Why the 1m Track-A path is low-value, not just expensive

- **It targets a dead strategy.** 1m `hl_trend_continuation` is paused, H2-vetoed, and structurally
  buys tops. Even a "pass" there only un-vetoes a strategy we chose to leave on 2026-06-20.
- **Microstructure matters most for the style we are leaving.** Order-book imbalance is a
  second-scale scalping signal. The strategies we actually believe in are **daily**, where the
  entry-second book lean is largely irrelevant.
- **The on-thesis book is already testable over years with no new data work.** Daily candles are free
  from `candleSnapshot` back to 2020 (+ a yfinance spot proxy for the pre-HL bear). No AWS, no ~30 GB
  pull, no L2 synthesis, no streaming-replay/OOM fix.
- **The infrastructure is done and strategy-agnostic.** The label generator, CPCV splitter, Deflated
  Sharpe, experiment registry, and promotion gate are built and merged. Nothing about shelving the 1m
  confirmation loses that; it applies to any strategy.

---

## Decision

1. **Shelve the 1m Track-A candle backfill** (the L2→1m-candle synthesizer + AWS pull + gates-ON label
   run). It is not built. The design analysis is preserved in this ADR and in the un-written
   `hl-track-a-candle-backfill` planning notes; it can be revived if a fast/scalping strategy ever
   returns to the front of the roadmap.

2. **Re-point the keystone at the daily book.** The three forward levers all attack the binding
   constraint the gate exposed — per-trade Sharpe below the DSR bar — and none require L2/AWS:
   - **Lever 1 — deepen & finalize the daily gate read** (`daily-strategy-cpcv-gate-read`): extend the
     window to the deepest free data (2020→2026 via the yfinance pre-HL proxy) and replace the
     full-sample per-trade Sharpe proxy with **real CPCV out-of-sample fold Sharpes**, so the DSR
     verdict is definitive rather than directional.
   - **Lever 2 — lift strategy quality** (`htf-strategy-quality-lift`): raise the daily candidates'
     per-trade Sharpe (entries/exits/filters) and/or add complementary daily strategies. This is the
     *binding* lever — no amount of rigor promotes a 0.14-vs-0.56 gap.
   - **Lever 3 — apply the OHLC meta-label veto to the daily book** (`ohlc-meta-veto-on-daily-strategies`):
     re-run the existing H2 meta-labeler against the daily strategies (OHLC features only, gates OFF)
     to test whether vetoing predicted losers lifts per-trade Sharpe over the DSR bar.

3. **Keep the L2 microstructure meta-labeler as dormant, revivable infra** — not deleted, not next.

---

## Consequences

**Positive**
- The keystone question gets answered on the strategies we believe in, over years, **immediately** —
  no AWS account, no 30 GB egress, no streaming-replay/OOM rework.
- Ends the multi-session spiral of investing in the 1m strategy that the 2026-06-20 pivot already
  decided against.
- Effort concentrates on the binding constraint (strategy Sharpe), where a "no edge, stop" verdict is
  as valuable as a GO — either way the keystone loop closes honestly.

**Negative / accepted**
- The L2-microstructure-veto hypothesis stays formally untested. Accepted: the base H2 signal was
  noise, and the hypothesis is most relevant to a scalping style we are not pursuing. Revivable.
- Daily strategies generate few trades (~150–300/yr), so DSR remains statistically demanding — but
  ADR-007's cadence-sized sufficiency rule already accounts for this; the answer is better strategies,
  not more microstructure.

---

## References
- ADR-007 (data sourcing & sample sufficiency — sample logic retained; next-action redirected here)
- DOC-004 "[2026-07-08] — RESEARCH-001 §5: first formal promotion-gate read" (the DSR-binding verdict)
- Live probes (2026-07-08): `candleSnapshot` 5000-bar/interval cap; `l2_imbalance` populates from
  archive L2; local daily labels reproduce entries — recorded in this session's DOC-004 entry.
- Briefs: `daily-strategy-cpcv-gate-read.md`, `htf-strategy-quality-lift.md`,
  `ohlc-meta-veto-on-daily-strategies.md`
- Memory: `project_hl_strategy_pivot_doopiecash` (the 06-20 pivot off 1m), `project_hl_track_a_a1_result`
