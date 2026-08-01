# The Gauntlet — 12 classic BTC strategies, reviewed against THIS codebase

**Date:** 2026-07-16 · **Source:** external "12 Strategies vs Bitcoin" leaderboard image (single unstated
window, $100k, B&H benchmark +108.5% / −53.1% DD, "11 of 12 lost to doing nothing").
**Status:** review + per-strategy executable briefs. Nothing here is scheduled — ranking happens in the
Notion Roadmap (weekly re-rank), and ALL of this sits behind Lever 2 (`htf-strategy-quality-lift`, the
binding priority) except where a brief explicitly feeds it.

## Why the board itself carries zero evidential weight

1. **Provenance unknown.** Window, fee model, direction (long-only?), and venue (spot, not perps) are all
   unstated. One row is internally inconsistent: Supertrend shows **PF 1.2 with net −$6,838** — PF > 1
   implies net-positive by construction, so the board's numbers do not reconcile.
2. **N = 4–43 trades per cell.** Our own CPCV gate read (2026-07-08) called 63–84 daily trades
   *under-powered*; every Gauntlet cell is worse. Twelve strategies ranked on one window is a
   multiple-testing exercise — the "winner" is what DSR exists to deflate.
3. **No honest costs.** At our floor (12 bps RT documented, 16 bps SME base-tier), the busy rows bleed:
   MACD (43 trades) ≈ −7% of capital in costs alone at 16 bps, VWAP (34) ≈ −5.4%, RSI-2 (32) ≈ −5.1%.
4. **We already ran this movie.** B1 (EWMAC) proved fast EMA pairs (16/64, 48/192) are **bear-negative
   net of 12 bps**; only 64/256 @ 1d survived the bear proxy on both symbols. The board's #1 (EMA 9/21)
   is a *faster* pair crowned in a bull window — exactly the mirage the A2 bear-proxy protocol kills.
5. **B&H is the wrong benchmark for this book.** −53.1% DD trips our 5% circuit breaker ~10×. The bot's
   bar is net-of-fee expectancy under hard DD bounds (promotion gate: DSR-Sharpe >1 @95% · PF ≥1.5 net ·
   MC ruin ≤1%), not out-holding spot. Risk-adjusted, the interesting rows are the low-DD/high-PF ones
   (Stoch+Trend: PF 4.0 @ −18.1% DD), not the absolute winner.

**What the board IS good for:** a menu of classic strategy *families* to check against gaps in the
current book — trend (hl_ewmac, LIVE), reversion (hl_range_reversion, GO'd @1d, in Lever-2 rehab),
pullback-continuation (hl_onderbreking), breakout-retest (hl_abrupte_ontsnapping), carry
(hl_funding_carry). Real gaps the Gauntlet can fill: **a second trend leg with different timing
(Donchian), a differently-triggered trend-pullback, and more SHORT-capable legs.**

## Verdict table

| # | Gauntlet strategy (rank) | Family | Verdict | Brief |
|---|--------------------------|--------|---------|-------|
| 00 | — (enabler, not on the board) | infra | **BUILD FIRST** — also feeds Lever 2's rejection-wick | `hl-gauntlet-00-bar-hlv-snapshot-enabler.md` |
| 04 | Turtle Breakout 20/10 (#4) | breakout | **BUILD P1** — canonical CTA edge, short leg, near-zero feature cost | `hl-gauntlet-04-turtle-donchian-breakout.md` |
| 09 | RSI-2 Dip Buy, Connors (#9) | reversion-in-trend | **BUILD P2** — cheapest plugin, close-only, no enabler | `hl-gauntlet-09-rsi2-connors-dip.md` |
| 06 | Stochastic + Trend Filter (#6) | pullback-continuation | **BUILD P2** (after 00) — best risk profile on the board | `hl-gauntlet-06-stochastic-trend-pullback.md` |
| 02 | Ichimoku Cloud Breakout (#2) | trend/breakout | **BUILD P3** (after 00) — bull-beta suspicion, build last | `hl-gauntlet-02-ichimoku-cloud-breakout.md` |
| 01 | EMA Cross 9/21 (#1) | trend | **SCREEN ONLY** — EWMAC speed-pair cells, no new plugin | `hl-gauntlet-01-ema-cross-fast-pair-screen.md` |
| 05 | MACD Crossover 12/26/9 (#5) | trend | **CONDITIONAL** — must beat hl_ewmac head-to-head or dies | `hl-gauntlet-05-macd-crossover.md` |
| 10 | Bollinger Reversion 20,2 (#10) | reversion | **FOLD INTO LEVER 2** — entry-definition A/B, no standalone | `hl-gauntlet-10-bollinger-band-entry-variant.md` |
| 03 | 52-Week High Momentum (#3) | momentum | **PARK** — N≈4/decade; revive as meta-feature or cross-sectional | `hl-gauntlet-03-52w-high-momentum.md` |
| 08 | VWAP Reversion 20d (#8) | reversion | **PARK** — reversion slot occupied; tail-risk profile | `hl-gauntlet-08-vwap-reversion-20d.md` |
| 07 | Golden Cross 50/200 (#7) | trend | **KILL** — ≈48/192, already bear-negative in B1 | `hl-gauntlet-07-golden-cross-50-200.md` |
| 11 | RSI Mean Reversion 14 (#11) | reversion | **KILL/MERGE** — one variant cell inside brief 09 | `hl-gauntlet-11-rsi14-meanrev.md` |
| 12 | Supertrend 10,3 (#12) | trend | **KILL** — negative on its own fee-free bull board | `hl-gauntlet-12-supertrend.md` |

## Rules every brief in this folder inherits (do not restate per brief)

- **Funnel:** Tier-0 Yahoo gates-OFF screen (THESIS ONLY, zero promotion weight) → survivors join the K
  pre-registration → Tier-2 CPCV/archive verdict → promotion gate (LOCKED: DSR-Sharpe >1 @95% ·
  PF ≥1.5 net of 12 bps · MC ruin ≤1%). No strategy ever goes plugin → live directly.
- **Costs:** run BOTH scenarios — A = 12 bps RT (`--taker-fee-bps 2.5 --slippage-bps 3.5`) and
  B = 16 bps RT (`--taker-fee-bps 4.5 --slippage-bps 3.5`). Kill/keep is judged at **B**.
- **Windows:** `--source yahoo` 1d, deepest reach (BTC-USD ~2015→now, ETH-USD ~2017→now); MUST include
  the B1 bear proxy class window (2021-06 → 2023-01); ETH = OOS symbol. `--source hl` (2023→now) as the
  perp-reality confirm. Per-symbol runs (the harness takes one symbol per run, like the Tier-0 loop).
- **Trial budget:** every tuned variant raises the DSR bar for the whole registry. Pre-register a
  SINGLE parameterisation per brief (plus explicitly listed variant cells); NO grid searches
  (`htf-strategy-quality-lift` AC#4 precedent is a hard constraint).
- **Honesty:** flag every under-powered cell (all of them, at 1d); `--variant bt_gauntlet_*` on every
  run; throwaway `--db data/research/gauntlet/<slug>.db`; canonical `data/hl_trading.db` untouched;
  verdicts recorded in DOC-004 §5-style tables, kills recorded in the registry with zero trials.
- **Plugin hygiene (build briefs):** subclass `BaseStrategy`, register via `@register(StrategyMeta)` in
  `src/strategy/plugins/` + one import in the discovery package; volatility_lockout FIRST; silent
  warmup; never raise; self-contained rolling state off closed bars (one sample per bar bucket,
  snag #47 — the `hl_ewmac` `_EWMA` pattern); stop_px/targets as HINTS (risk agent validates); declare
  `family` honestly so the allocator sees correlated bets. Registration ≠ enablement — nothing enters
  `strategies_enabled` without clearing the funnel.
- **Sequencing:** Lever 2 (`htf-strategy-quality-lift`) stays the binding priority. From this folder,
  only brief 00 (feeds Lever 2) and cheap Tier-0 cells run alongside it; plugin builds are
  pipeline-filler behind it.

## Strategic note — the daily-N problem

Every 1d single-symbol strategy is structurally trade-starved (the board's own N=4–43 proves it; our
CPCV read called 63–84 under-powered). BTC+ETH pooling and long windows help but do not fix it. The
honest long-term N-multiplier is **cross-sectional breadth** (many HL perp symbols per strategy) — the
harness runs one symbol at a time today, so that is a substrate feature, not a strategy brief. Parked
inside brief 03's revive conditions.
