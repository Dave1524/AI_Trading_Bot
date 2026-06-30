# ADR-007: Track-A data sourcing and sample sufficiency — download history, size N by DSR power

**Status:** Accepted
**Date:** 2026-06-30
**Deciders:** Dave Hamelink

---

## Context

The RESEARCH-001 Track-A confirmation (re-run the H2 meta-label veto on the live HL archive with L2
microstructure gates **ON**, net of 12 bps) was treated as **blocked on data accrual**: wait for the
VPS to record enough gates-ON L2 to reach the §8 locked floor of **3,000 labeled trades**
(RESEARCH-001 §8, line 175; §12 "Sample sufficiency … locked min = 3,000 trades").

The 2026-06-30 data-gate check showed this is **structurally unsatisfiable for the strategies that
matter**, and rests on two false premises:

- **The HTF set can never reach 3,000 by accrual.** The live, on-thesis candidates
  (`hl_range_reversion`, `hl_v_reversal`, `hl_ewmac`) are all `bar_interval="1d"`. The VPS L2
  recording is ~18 days; 18 days × 2 symbols ≈ **36 bar-observations** → reaching 3,000 1d entries
  on a single live pair takes **years**. The only set that crosses 3,000 soon (~2026-07-21,
  single-symbol BTC at 1m) is `hl_trend_continuation` — which is **PAUSED/HALTED** and is the exact
  strategy H2 already vetoed, so hitting the floor there advances **zero promotable edge** (it only
  re-confirms the veto).
- **"Archive scope = weeks" is wrong** (RESEARCH-001 §12, line 237). The VPS recording (from
  2026-06-12) is a redundant 18-day slice. **Hyperliquid publishes an official requester-pays
  archive** — `s3://hyperliquid-archive/market_data/{date}/{hour}/l2Book/{coin}.lz4` — whose
  documented coverage reaches **2023-09-16 (~2.75 years)**. Tardis.dev and Kaiko/Amberdata sell
  equivalent tick-level book history. Historical L2 is a **download**, not a wait.
- **"3,000 trades is the sufficiency bar" is a 1m artifact.** It was sized for 1m scalping, where
  each trade carries little information. The Deflated Sharpe Ratio (§5) already accounts for sample
  length and trial count; a daily strategy with ~150–300 well-separated trades over multiple years
  is DSR-evaluable. A single fixed count also **conflates three different questions** onto the one
  data source that has no history:
  - **Q1 — does the strategy have gross edge at all?** (needs deep history)
  - **Q2 — does the L2 gate change which trades fire, and by how much?** (needs only enough L2 to
    estimate the effect)
  - **Q3 — promotion** (§5 gate, computed on Q1 adjusted by Q2)

No firm validates an edge by waiting weeks-to-years to re-record data that already exists. The block
is self-inflicted by the conflation plus the assumption that our own recording is the only source.

---

## Decision

1. **Source historical L2 by download, not accrual.** Backfill `data/raw/{l2book,oi,trade,candle}/`
   from the official `hyperliquid-archive` requester-pays bucket back to its earliest coverage
   (~2023-09). The VPS continuous recording remains the live-forward source and authoritative for the
   freshest weeks, but is **no longer the gating input** for the confirmation.

2. **Decouple Q1 / Q2 / Q3 onto the right data and the right sample size:**
   - **Q1 — edge existence** on deep OHLC: HL `candleSnapshot` (~2023→now) plus a spot proxy
     (yfinance) for the pre-HL bear, under CPCV/DSR. **No AWS dependency** — this is the immediate,
     fully-unblocked track.
   - **Q2 — L2-gate effect** on the downloaded archive: the gates-ON vs gates-OFF firing / net-$
     divergence reported as an **effect size with error bars** (the Track-A Phase-A
     "approximation-error" output), **not** a 3,000-trade hurdle.
   - **Q3 — promotion**: the §5 gate (DSR>1@95% · PF≥1.5 net · MC ruin≤1%) evaluated on Q1's
     distribution adjusted by Q2's estimate.

3. **Replace the fixed 3,000-trade floor with a DSR-power sufficiency rule sized to the strategy's
   bar cadence** — CPCV path count + stationary block-bootstrap supply the multiple-testing
   correction, rather than a raw trade count. The **§5 promotion bar is unchanged**; only the
   sample-count gate that feeds it is re-derived. This deliberately amends a §8 **LOCKED** parameter
   (recorded here as the authority for that change).

4. **Accept one permanent limitation:** no L2 exists for the 2022 bear (HL did not exist) — anywhere,
   ever. That regime is testable only on spot OHLC proxy (gates-OFF, Q1). This is a known caveat on
   one regime, not a blocker on the confirmation.

---

## Consequences

**Positive:**

- Track-A confirmation moves from "weeks-to-years of waiting" to **a few working days** (download +
  build + run).
- The edge question gets **years of real history** (multiple drawdowns) instead of 18 bull-flattered
  days.
- Sample sufficiency is sized by statistics, not a cadence-mismatched constant — 1d HTF strategies
  become evaluable instead of structurally stuck.
- Q1 (the actual keystone — "does anything clear fees?") is **fully unblocked today**; it needs no
  AWS and can start immediately.

**Negative / costs:**

- A hard external dependency: an **AWS account + credentials**, since the bucket is requester-pays
  (the requester pays egress). One-time backfill of months of L2 is GB-scale → ballpark single-digit
  to low-tens of USD; quantify exactly on the first `aws s3 ls`. (Tardis/Kaiko are the paid fallback
  if the official cadence is too coarse.)
- Sourcing risk: the official bucket is "uploaded ~monthly, no guarantee of timeliness, data may be
  missing." Backfill must tolerate gaps (the harness already WARN-skips missing stream-days); the VPS
  recording stays authoritative for the most recent weeks.
- A DSR-power sufficiency rule is more nuanced to implement and defend than a round-number floor — the
  chosen N-rule must be written down and reviewed, not left implicit.
- The 2022-bear regime is permanently L2-blind (accepted).

---

## Probe confirmation (2026-06-30)

Credentials provisioned (IAM user `hl-archive-ro`, S3-read) and the bucket probed live — findings
**exceed** the decision's assumptions:

- **Coverage** is wider than the docs example: L2 `2023-04-15 → 2026-06-01` (1,128 days, 193 perps);
  `asset_ctxs` `2023-05-20 → 2026-06-01`. Archive lags ~1 month → VPS recording owns the recent tail.
- **One bucket sources everything:** `market_data/.../l2Book` (depth, ~1.8 Hz) for Q2; `asset_ctxs`
  (per-minute `funding`/`open_interest`/`mark_px`/`oracle_px`/`mid_px`) supplies Q1 OHLC **and** the
  Mechanism-Edges Phase-0 `oi_delta`/`basis` substrate — no separate funding API needed.
- **Cost confirmed:** ~30–35 GB total for BTC+ETH → **$0** under AWS's 100 GB/month free egress (worst
  case ~$3). The "weeks-to-years wait" is fully dissolved; the constraint is now a one-time download.

Execution detail folded into `.claude/briefs/hl-track-a-data-and-confirmation.md` (Phase A0).

## References

- RESEARCH-001 §5 (promotion gate), §8 line 175 (3,000-trade floor — amended here), §12 lines
  237–240 ("Archive scope: weeks" — corrected here) —
  `Docs/Research_Specs/RESEARCH-001-meta-labeling-research-factory.md`
- Execution plan: `.claude/briefs/hl-track-a-data-and-confirmation.md`
- Prior Phase-A detail (ArchiveDataSource, stream-naming fix):
  `.claude/briefs/hl-backtest-harness-phase2-trackA.md`
- Memory: `project_track_a_floor_vs_htf_pivot` (the 06-30 data-gate check this ADR resolves)
- Hyperliquid historical data docs (bucket spec, requester-pays, `unlz4`); Tardis.dev Hyperliquid
  coverage; Amberdata Hyperliquid futures data.
