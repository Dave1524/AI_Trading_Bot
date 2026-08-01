# Epic — Track-A confirmation, re-grounded: download history + DSR-sized N (per ADR-007)

**Date:** 2026-06-30   **Decision of record:** `Docs/ADRs/ADR-007-track-a-data-sourcing-and-sample-sufficiency.md`
**Verify (per phase):** `make test-hl` + `make lint` (research-only; canonical `data/hl_trading.db` untouched)

> **What this replaces.** The "wait for the VPS to accrue 3,000 gates-ON L2 trades" framing. ADR-007
> establishes: (1) historical L2 already exists and is a **download** (official `hyperliquid-archive`,
> ~2.75y back), (2) the 3,000-trade floor is a 1m artifact replaced by a **DSR-power** sufficiency rule,
> (3) the edge proof (Q1, deep OHLC) is **decoupled** from the L2-fidelity estimate (Q2). Net effect:
> Track-A goes from weeks-to-years to **a few working days**. The prior brief
> `hl-backtest-harness-phase2-trackA.md` still holds for the `ArchiveDataSource` / stream-naming detail —
> reuse it, do not rebuild it.

## The three questions (do not re-conflate — this is the whole point)

| | Question | Data source | Sample bar | AWS? |
|--|----------|-------------|-----------|------|
| **Q1** | Does the strategy have gross edge at all? | Deep OHLC: HL `candleSnapshot` (~2023→) + spot proxy (yfinance) for the pre-HL bear | CPCV/DSR over years | **No** |
| **Q2** | Does the L2 gate change which trades fire, and by how much? | Downloaded `hyperliquid-archive` L2 | Effect-size estimate **with error bars** (not a 3,000 hurdle) | Yes |
| **Q3** | Promotion (§5 gate) | Q1 distribution **adjusted by** Q2's estimate | DSR>1@95% · PF≥1.5 net · MC ruin≤1% | — |

---

## Phase A0 — Backfill historical L2 from the official archive  *(blocked on one human step)*

**Goal.** Replace the 18-day VPS slice with the full `hyperliquid-archive` history in
`data/raw/{l2book,oi,trade,candle}/{BTC,ETH}/`, so Q2 replays months/years of real gates-ON L2.

**CONFIRMED by probe (2026-06-30, creds live as IAM user `hl-archive-ro`):**
- **Bucket layout — two prefixes matter:**
  - `market_data/{YYYYMMDD}/{H}/l2Book/{coin}.lz4` — L2 depth snapshots, newline-JSON, ~6.6k
    snapshots/hour/coin (~1.8 Hz), record shape
    `{"time":ISO,"raw":{"data":{"coin","time":ms,"levels":[[bids],[asks]]}}}` with `{px,sz,n}` levels.
  - `asset_ctxs/{YYYYMMDD}.csv.lz4` — **daily, per-minute** CSV, header
    `time,coin,funding,open_interest,prev_day_px,day_ntl_vlm,premium,oracle_px,mark_px,mid_px,impact_bid_px,impact_ask_px`.
    **This one file supplies OI + funding + basis (`mark_px−oracle_px`) for all coins** — no separate
    HL-API funding fetch needed, and it is the Mechanism-Edges Phase-0 `oi_delta`/`basis` substrate
    over 3 years.
- **Coverage:** L2 `2023-04-15 → 2026-06-01` (1,128 days, 193 coins, BTC/ETH throughout); asset_ctxs
  `2023-05-20 → 2026-06-01`. The official archive **lags ~1 month** (uploaded ~monthly) → the VPS
  recording covers the recent ~4 weeks; de-dupe on the overlap, VPS authoritative for the tail.
- **Size / cost:** full BTC+ETH L2 ≈ ~25–35 GB; asset_ctxs (all-coin daily) ≈ ~5–6 GB. Total ≈
  ~30–35 GB → **$0 egress** under AWS's 100 GB/month free allowance (worst case ~$3 at $0.09/GB). GET
  requests are cents. Flag: l2Book is hourly-per-coin → ~1,128×24×2 ≈ 54k L2 objects for BTC+ETH;
  paginate/parallelize the pulls.
- **Format transforms the downloader owns:** hourly l2Book JSONL → harness daily
  `data/raw/l2book/{COIN}/{YYYY-MM-DD}.jsonl.gz` (and `{px,sz,n}`→`[px,sz]` for the `L2Book` event);
  asset_ctxs CSV rows → per-coin `oi`/funding stream the engine's `_on_oi` expects. Reconcile to the
  real on-disk dir names the Phase-A brief documents (`l2book`/`oi`/...).

**The one human prerequisite (Dave).** The bucket is **requester-pays** → needs an AWS account +
credentials. Exact setup is in the response that accompanies this brief. Nothing in A0 runs until
creds exist; **A1 (Q1) does not depend on this** and should proceed in parallel.

**WHAT (implementer owns code).**
- A research-only downloader (`scripts/sync_hl_archive.py`) that lists and pulls
  `s3://hyperliquid-archive/market_data/{YYYYMMDD}/{H}/{datatype}/{coin}.lz4` for
  `datatype ∈ {l2Book, trades, candle, ...}` and `coin ∈ {BTC, ETH}` over a date range, decompresses
  (`unlz4`), and normalizes the on-disk layout to the harness's expected
  `data/raw/{l2book,oi,trade,candle}/{COIN}/{YYYY-MM-DD}.jsonl.gz` (mind the dir-name reconciliation
  the Phase-A brief already documents: on-disk `l2book`/`oi`/`trade`/`candle`).
- **First action is a probe, not a bulk pull:** `aws s3 ls --request-payer requester` to record the
  **real earliest date, cadence, per-day byte size, and total egress cost** before downloading
  anything. Report those numbers; only then backfill.
- Gap-tolerant by design (official bucket is "uploaded ~monthly, may be missing"): a missing
  date/hour is logged and skipped, never fatal. For the most-recent weeks the VPS recording stays
  authoritative — de-dupe on overlap.

**Exit criteria.** `data/raw/l2book/{BTC,ETH}/` spans the official archive's true coverage; a recorded
cost figure; `ArchiveDataSource` (from the prior brief) replays the backfilled days end-to-end.

**Fallback (if official cadence is too coarse for the gate features).** Tardis.dev / Kaiko-Amberdata
tick-level book — a paid pull, scoped only if the probe shows the official L2 snapshot frequency is
insufficient to compute `l2_imbalance`/`depth` at the bar boundary.

---

## Phase A1 — Q1 edge proof on deep OHLC  *(fully unblocked — START HERE)*

**Goal.** Answer the keystone ("does any candidate clear ~12 bps net?") on **years** of history, not
18 bull-flattered days. **No AWS, no archive, no waiting.**

**WHAT.**
- An HL-native historical OHLC source (`--source hl`) fetching `candleSnapshot` via the existing
  `HLInfoClient` / `CandleBackfiller` seam, mirroring `YahooDataSource`, reaching back to ~2023 HL
  perp launch. (This is "Phase B" of the prior brief, **promoted to first** because it carries the
  real edge question and has zero external dependency.)
- Run the GO candidates (`hl_range_reversion`, `hl_v_reversal`, `hl_ewmac`) over the full HL OHLC
  window **and** the yfinance spot window (the spot proxy is the only way to touch the 2022 bear),
  honest 12 bps cost, under the §3 CPCV splitter (already shipped) → DSR per candidate.
- Output: per-candidate DSR, PF (net), trade count, and the **DSR-power sample-sufficiency number**
  for each bar cadence (the rule that replaces the 3,000 floor — state N and the power assumption).

**Exit criteria.** A DSR/PF table for each candidate on real multi-year history, gates-OFF, with the
honest "spot-vs-perp seam" and "no-L2-in-this-track" caveats annotated. This alone may settle the
keystone for several candidates **before A0 finishes downloading**.

---

## Phase A2 — Q2 L2-gate effect on the backfilled archive  *(needs A0)*

**Goal.** Measure how much the as-deployed L2 gates (`l2_imbalance`/`ofi`) shift the Q1 firing set —
the *only* thing Track-A's L2 fidelity actually adds.

**WHAT.** Re-run each candidate over the **same** backfilled window twice — gates-OFF (Q1 superset)
vs gates-ON (Track-A preset, `require_microstructure_gates=True`, real funding) — and report the
divergence as an **effect size with a confidence interval** (Δ trades fired, Δ net-$, the
gate-filtered subset), per ADR-007. Where useful, learn `P(survive gate | OHLC-observable features)`
on the L2 days and apply it as a trade-inclusion weight over the longer OHLC history (the bridge that
lets Q2 inform Q1 without full synthetic reconstruction).

**Exit criteria.** A bounded, signed estimate of the gate's effect on each candidate's net edge —
**not** a pass/fail on a trade count.

---

## Phase A3 — Q3 promotion evaluation  *(needs A1 + A2)*

**Goal.** Evaluate the §5 gate (DSR>1@95% · PF≥1.5 net · MC ruin≤1%) on Q1's distribution **adjusted
by** Q2's gate-effect estimate, using the **DSR-power N** from A1 — not the retired 3,000 floor. A
candidate that clears here is the first legitimate §5-gate pass; one that fails kills its direction
cheaply and honestly.

**Exit criteria.** A recorded §5 verdict per candidate in DOC-004 / the RESEARCH-001 registry, with N,
DSR, PF, and MC-ruin stated, and the Q2 adjustment shown explicitly.

---

## Out of scope / do not touch

- **No live-path / engine change.** Research-only: no `strategies_enabled`, allocator, or live-config
  edit until a config clears the §5 gate. No `contracts` import; no Polymarket / shared `config.risk.*`
  change. Canonical `data/hl_trading.db` untouched (tests use `tmp_path`).
- **No bear re-validation with L2** — impossible (no L2 pre-HL); the spot proxy (Q1, gates-OFF) is the
  only bear touchpoint, and it is a documented caveat, not a gap to fill.
- **No maker-fee A/B** — killed (RESEARCH-001 §8: Taker + VPIN is the ratified execution model).
- **No new strategy here** — this epic validates the existing GO candidates; mechanism edges are the
  separate `hl-mechanism-edges-epic.md`.

## Sequencing note

A1 starts now (no dependency). A0's downloader can be written now but only *runs* once Dave provides
AWS creds; its probe step must report real coverage + cost before any bulk pull. A2/A3 follow A0+A1.
Promote each phase to its own `/implement` brief as it comes up.
