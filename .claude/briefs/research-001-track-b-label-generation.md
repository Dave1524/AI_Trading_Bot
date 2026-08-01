# Brief: Track-B (API/OHLC, gates-OFF) net-of-fee label generation

**Spec:** RESEARCH-001 §3 (S2), §4, §6, §9, §10 (Spike) · backtest epic "Track-B" branch
**Date:** 2026-06-27  **Track:** HL — research-only (`src/research/`). Gate: `make test-hl` then `make test`.
**Slug:** research-001-track-b-label-generation
**Notion:** [Epic] Backtest Harness · feeds [Feature] Spike — Meta-Label Veto
**Depends-on:** the shipped label-generation harness (`research.label_generator.LabelGenerator`, this session) — **source-agnostic**, so this slice is *just a new data source + a `--source` switch*, not a new harness.

## Goal (1–3 sentences)
Generate the meta-labeler training set from a **low-cost OHLC data API** (gates OFF) so the **H2 test runs
locally — no VPS archive, no rsync, no L2 dependency, no OOM**. Reuse `LabelGenerator` verbatim; add a thin
provider-pluggable candle source (default: **Binance public klines, $0**) and a `--source` switch on the
`generate_labels` CLI that selects the gates-OFF preset. The label cost stays the LOCKED 12 bps (the labeler
already applies it) — **only the entry population changes** (gates-OFF superset), not the label or the features.

**Out of scope:** the meta-labeler model, CPCV, sizing, the Track-A archive run (separate, **H2-gated**),
any live-path change, any `requirements.txt` (live) edit, microstructure (L2) features (no API serves them).

## Why this exists (the sprint rationale — see roadmap state)
Exactly one sprint feature needs the dataset *for real*: **the meta-labeler / H2 spike** (does a net-of-fee
veto lift cost-aware expectancy OOS?). That is a **GO/NO-GO**, not a promotable Sharpe (promotion rests on
DEV-D's GARCH ensemble + §5 gate). For a GO/NO-GO, **more data beats faithful-but-thin data**, and
`l2_imbalance` is **never a model feature** (S3 = price-derivable features only) — it only gates *which*
entries get labeled. So a gates-OFF OHLC set is the cheaper, larger, faster instrument to answer H2.
**Track-A archive replay is demoted to a confirmation step, gated behind a positive H2.**

## Acceptance criteria
- **AC1 — OHLC source:** a provider-pluggable candle source yields ascending 1m `Candle` events for a symbol
  over an arbitrary `[start, end]`, paginating the provider's per-request cap, and **disk-caching** raw
  responses (under `data/research/cache/`) so re-runs never re-hit the API. Feeds `LabelGenerator.generate`
  unchanged (it consumes any `events()` source).
- **AC2 — CLI switch:** `generate_labels` gains `--source {archive,binance,hl-candle}` (+ `--provider`/
  `--interval`). For OHLC sources it uses the **gates-OFF** preset (`default_backtest_config`,
  `require_microstructure_gates=False`) and `variant=bt_trackB`. The existing `archive` path is byte-unchanged.
- **AC3 — entries fire gates-OFF:** driving `hl_trend_continuation` over the OHLC source emits labeled rows
  (no L2 needed: `imbalance_confirms` returns True when gates are off). Row schema is **identical** to
  Track-A (`y`, `t0_ms`/`t1_ms`, features, metadata); labels are **net of the LOCKED 12 bps**
  (`LabelGenerator` passes `round_trip_bps=12.0` regardless of source).
- **AC4 — throughput:** a BTC run over a few months clears the **LOCKED ≥3k complete rows** with margin; the
  CLI prints entries / censored / rows-written / label-balance / the `≥3000` check. (Candles only → the
  L2/OOM/streaming problem does not exist on this path; real volatility resolves the synthetic-data censoring.)
- **AC5 — provider cost:** the default provider is **$0, no API key** (public REST). At least one documented
  fallback provider exists. No paid dependency is introduced.
- **AC6 — honest fidelity tag:** each row (and/or a sidecar manifest) records `provider`, `symbol`, and that
  this is the **gates-OFF superset (Track-B)** population — a consumer must never mistake it for as-deployed
  Track-A. (`variant=bt_trackB` is the seam.)
- **AC7 — isolation (HARD §9):** new code in `src/research/`; no `contracts`; not imported by live; no
  `requirements.txt` (live) edit — use **stdlib `urllib`** for the fetch (no `requests`/SDK), so the live
  runtime is untouched and `test_hl_research_isolation` stays green.

## Data providers — scoped at minimal cost (the costed menu)
| Provider | Cost | 1m history depth | Instrument | Use |
|---|---|---|---|---|
| **Binance public `klines`** — *default* | **$0**, no key | **years** | BTCUSDT (perp/spot) | stdlib `urllib`; ≤1000 bars/req, paginated by `startTime`. Deepest free 1m; venue-proxy for HL BTC. |
| **Bybit / OKX public REST** — *fallback* | $0, no key | years | BTC perp | cross-check + Binance-outage fallback; same shape. |
| **HL `candleSnapshot`** — *perp-native* | $0 | shallow (~days–weeks, ~5000/req) | HL BTC perp | already wired (dashboard chart backfill) — the most *faithful* instrument, least history. A perp-native sanity cross-check. |
| yfinance / `YahooDataSource` (exists) | $0 | 1m only ~7d; daily/hourly deep | BTC-USD | reuse for an **HTF re-frame** (North Star 1m→HTF), not for 1m. |
| Tardis.dev / Kaiko / CoinAPI | **paid** | years incl. **historical L2** | many venues | **OUT of scope here.** Relevant only to the *Track-A L2 confirmation* — Tardis is the one provider that serves historical order books and could replace our own archive. Flag for the post-H2 confirmation brief. |

**Recommendation:** ship **Binance klines (free)** as the default for the ≥3k 1m set; wire **HL candleSnapshot**
as the perp-native cross-check. Both $0. The whole Track-B path introduces **no new cost and no new live dep**.

**Fidelity caveat to encode in the brief output (not just here):** Binance BTCUSDT ≈ HL BTC perp for price
action (tiny basis), and gates-OFF labels a **superset** of the live entry set. A Track-B H2 **NO is
trustworthy; a YES is directional** and must be confirmed on Track-A (real L2 population) before promotion.

## Files to create
- `src/research/ohlc_source.py` — `OHLCCandleSource` (provider-agnostic `events() -> Iterator[Candle]`; pagination + cache).
- `src/research/binance_provider.py` — Binance `klines` fetch (stdlib `urllib`) → raw bars. (Add `bybit_provider.py` / HL-candle adapter as siblings later — one concept per file.)
- `src/research/ohlc_cache.py` — on-disk raw-response cache under `data/research/cache/` (skip-if-present).
- `tests/unit/test_hl_research_ohlc_source.py`
- `tests/unit/test_hl_research_track_b_generate.py`

## Files to modify
- `src/research/generate_labels.py` — add `--source`/`--provider`/`--interval`; pick gates-OFF preset +
  `bt_trackB` variant for OHLC sources; keep the `archive` path unchanged.

## New interfaces
- `research.ohlc_source.OHLCCandleSource(*, provider, symbol, start, end, interval="1m", cache_dir=...)` ·
  `.events() -> Iterator[Candle]`
- `research.binance_provider.fetch_klines(symbol, start_ms, end_ms, interval) -> list[Candle]` (paginated)
- `research.ohlc_cache.cached_fetch(key, fetch_fn) -> <raw>` (read-through disk cache)
- `generate_labels.main` extended with `--source {archive,binance,hl-candle}` (`bt_trackB` for OHLC).

## Test plan
- **No live network in tests.** Use a small cached/fixture klines payload; assert the source yields ascending
  `Candle`s, pagination stitches two windows contiguously, and a second run is a **cache hit** (no fetch).
- LabelGenerator over a synthetic OHLC-only source with the **gates-OFF** preset fires `hl_trend_continuation`
  entries and emits net-of-12bps labeled rows (mirror the shipped uptrend test, gates OFF, no books/OI).
- CLI `--source binance` end-to-end against the cached fixture writes `data/research/*.jsonl` with
  `variant=bt_trackB`, `complete` rows, and the printed `≥3000` summary path.
- Isolation: `test_hl_research_isolation` green with the new modules (no `contracts`, stdlib `urllib` only).

## Do not touch
- `src/agents/`, `src/executor/`, `scripts/run_hl.py`, any live path. `requirements.txt`.
- `src/research/labeling.py`, `label_generator.py`, `label_row.py`, `label_writer.py` — consume only
  (`generate_labels.py` is the one research file edited).
- The Track-A `archive` source/preset (leave the gates-ON path byte-unchanged).

## Pre-conditions / notes
- Worktree needs a `.venv` symlink (`ln -sfn …/.venv .venv`). New test FILE `test_hl_*.py` + functions `test_hl_*`.
- The gates-OFF preset already exists (`default_backtest_config`, `require_microstructure_gates=False`); the
  label cost is the labeler's LOCKED 12 bps — **independent of the config's P&L slippage** (the generator
  doesn't use the sim's P&L). So Track-B labels are net-of-12bps exactly like Track-A; only the population differs.
- Candles are small (months of 1m ≈ a few hundred MB in RAM) → **no streaming/OOM fix needed** (that was an
  L2-only problem). This path runs entirely locally.
- **Sprint gate:** Track-A archive label generation does **not** proceed until H2 on this Track-B set is a GO.
