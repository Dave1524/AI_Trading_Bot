# Brief: Backtest harness Phase 2 / Track A — faithful HL-archive replay (Phase A: microstructure-fidelity)

**Date:** 2026-06-25   **Verify:** `make test-hl` (working gate) — `make test` + `make lint` must stay green before finish

> **Epic:** Track A = two gated phases. **THIS BRIEF = Phase A** (microstructure-fidelity replay over the
> recorded HL archive, implementable now). **Phase B** (HL-native `candleSnapshot` historical OHLC source
> to replace yfinance) is scoped at the bottom and gets its **own brief after A lands** — do not build B here.
> Decision recorded 2026-06-25 (session): the HL archive can never reach a historical bear (L2 books exist
> only from when archiving started; HL perps launched ~2023), so Track A is **fidelity + approximation-error
> quantification**, explicitly NOT a multi-regime / bear re-validation of the GO verdicts.

## Why (context — confirmed against code this session, do not re-derive)

The HTF GO verdicts (`hl_range_reversion`, `hl_v_reversal`, `hl_ewmac` @ 1d) were earned on **Track B**
(yfinance OHLC, `require_microstructure_gates=False` — no order book). The as-deployed live path runs with
gates **ON** (`l2_imbalance` from real L2 books). Phase A closes the only fidelity question the archive can
answer today: **does feeding the as-deployed microstructure-gated pipeline real recorded L2 + funding change
which trades fire vs Track B's gates-OFF approximation, and by how much?** That bounds how much to trust the
existing verdicts. It does **not** add regime coverage (the archive is weeks, not years).

## Acceptance criteria

1. **`ArchiveDataSource`** implements `BacktestDataSource` (`src/backtest/data_source.py`: `events() ->
   Iterator[Candle|L2Book|OI]`, strict ascending `exchange_ts`) by replaying the recorded HL archive at
   `{data_dir}/{stream}/{symbol}/{YYYY-MM-DD}.jsonl.gz`, and feeds straight into the existing
   `PipelineBacktester.run(strategy_id, source, db=...)` with **no change to the backtester's event loop**.
2. **Stream-naming bug fixed.** `ReplayRunner` (`src/backtest/replay.py`) reads the REAL archive dir names.
   Today its `STREAM_PRIORITY`/`STREAM_EVENT_CLASS` use `trades` / `l2Book` / `activeAssetCtx`, but the
   RawWriter writes `type(event).__name__.lower()` → the on-disk dirs are **`trade` / `l2book` / `candle` /
   `oi`**. Three of four differ; pointed at `data/raw/` today, ReplayRunner finds only `candle` and skips the
   rest with warnings. Reconcile to the archive (the archive is ground truth) — either remap the constants
   (and update `test_hl_replay.py` fixtures) or give `ArchiveDataSource` a correct dir/class/priority map.
   Event→class: `trade`→`Trade`, `l2book`→`L2Book`, `candle`→`Candle`, `oi`→`OI`.
3. **Microstructure gates ON + real funding, for free.** A Track-A config preset (e.g.
   `default_archive_config()` in `pipeline_backtester.py`, or an `archive=True` branch of
   `default_backtest_config`) that is the honest-cost preset **minus** the `require_microstructure_gates:
   False` override (default is `True` in `base.py:98` / `regimes.py:30`). Confirmed: the engine's
   `get_snapshot` exposes `l2_imbalance` (from `_on_l2book` → `features.microstructure.l2_imbalance`) and
   `funding_rate` (from `OI` events); `PipelineBacktester._accrue_funding` already reads snapshot
   `funding_rate`; all candidate strategies consume `imbalance_confirms`. So feeding the full stream through
   the preset gives gates-ON + real funding with no new wiring.
4. **Approximation-error measurement is the headline output.** `scripts/run_backtest.py` grows
   `--source {yahoo,archive}` + `--data-dir` (+ archive default `--variant bt_trackA`). Running a strategy
   over the SAME archive window in gates-OFF (Track-B/OHLC-only) vs gates-ON (Track-A/full-stream) produces a
   **deterministic, materially different firing set**, and the divergence (trades fired, net $, the
   gate-filtered trades) is recorded in DOC-004. A thin compare helper is optional; two documented runs suffice.
5. **Archive-retention plan** recorded in DOC-004 (and a small `scripts/` rsync helper if warranted): the
   live VPS archives continuously since ~2026-06-14; local is ~17 gappy days (2026-03-22..06-12). State the
   sync procedure (rsync `root@138.201.88.30:/root/AI_Trading_Bot/data/raw/` → local) and that **the 1d GO
   verdicts can only be re-run once the archive accrues months of daily bars** (range levels need 60+ bars;
   ~weeks of M1 candles warm to only ~17 daily bars — too few). Phase A measures firing/gate fidelity, not 1d verdicts.
6. **Research isolation + honest cost + HL-isolation.** Every archive trade `variant=bt_trackA_*`, never
   `variant='live'`; honest cost (2.5 fee + 3.5 slip per leg = 12 bps round trip); no `contracts` import, no
   Polymarket/shared change. Canonical journal `data/hl_trading.db` untouched by tests (use `tmp_path`).
7. **Gate green:** `make test-hl` passes (new tests included); `make test` + `make lint` stay green.

## Files to modify

- `src/backtest/replay.py` — reconcile stream dir names to the real archive (`trade`/`l2book`/`oi`), or make
  the dir/class/priority mapping injectable so `ArchiveDataSource` supplies the correct one. Keep heap-merge
  ordering + missing-file-WARNING behavior.
- `src/backtest/pipeline_backtester.py` — add the Track-A preset (`require_microstructure_gates=True`,
  honest cost, `bar_interval`); reuse `_STOP_PARAMS_BY_INTERVAL` / `_TIMEFRAME_PARAMS`.
- `scripts/run_backtest.py` — `--source {yahoo,archive}`, `--data-dir` (default `data/raw`), instantiate
  `ArchiveDataSource` for `archive`; archive default `--variant bt_trackA`.
- `tests/unit/test_hl_replay.py` — update fixture dir names IF the `ReplayRunner` constants are remapped.
- `Docs/DOC-004-Development_Plan.md` — Phase A dev-log entry: approximation-error result, retention plan,
  the "archive can't reach a bear / can't warm 1d yet" honest scope, window reality.

## Files to create

- `src/backtest/archive_source.py` — `ArchiveDataSource(data_dir, symbols, start_date, end_date)`
  implementing `BacktestDataSource.events()`. Wraps `ReplayRunner` (callback → buffered list → yield, since
  the heap-merge already sorts). **Memory note in the docstring:** L2 is ~15 MB gz/day (~100s MB
  uncompressed); buffering a wide window can OOM — Phase A scopes runs to a few days; per-day streaming is a
  follow-up if needed.
- `tests/unit/test_backtest_archive_source.py` — the test plan below.
- (optional) `scripts/sync_archive_from_vps.sh` — documented rsync of the VPS `data/raw/` (read-only pull).

## Test plan (`make test-hl`)

- **Event ordering + real naming:** `ArchiveDataSource.events()` over a `tmp_path` fixture tree using the
  REAL dirs (`trade`/`l2book`/`candle`/`oi`) yields domain events in strict ascending `exchange_ts`
  (regression vs the old `trades`/`l2Book`/`activeAssetCtx` naming — pointing at real dirs must resolve).
- **Missing-file tolerance:** an absent stream dir/day is skipped (WARNING), the rest still replay.
- **Gate has real input:** feeding a fixture `L2Book` + `OI` through `PipelineBacktester` with the Track-A
  preset populates `l2_imbalance` and `funding_rate` in the snapshot (assert non-None at the entry gate).
- **The gate bites:** the SAME fixture window run gates-ON vs gates-OFF yields a deterministic and
  **different** firing/closed-trade set (proves the approximation error is real and measurable).
- **Variant isolation:** archive runs write `variant=bt_trackA_*`; a `variant='live'` query returns none.
- **Determinism:** fixed fixture + fixed preset → identical net-$/N tuple across two runs (auditable).

## Out of scope / do not touch

- **No bear / multi-regime re-validation; no 1d GO-verdict re-run** — data-bound impossible now (archive is
  weeks; 1d strategies need months of daily bars). Say so; don't fake it.
- **Phase B** (HL `candleSnapshot` historical OHLC `--source hl`) — separate follow-on brief after A lands.
- **No live-path / engine change** — research-only. No `strategies_enabled` / allocator / live-config edits.
- **No Polymarket / `contracts` import**; no shared `config.risk.*` change.
- Live HL risk/strategy knobs are unchanged here; IF any new LIVE knob is introduced it must land in BOTH
  config homes (`src/risk/hl_default_risk_config.py` + `scripts/run_hl.py`) — but Phase A's preset lives in
  the backtest module, so expect none.

## Notes / preconditions (confirmed this session)

- `BacktestDataSource` seam is pre-designed for this (`data_source.py` docstring: "Phase 2 adds an archive
  replay source … microstructure gates on").
- `PipelineBacktester.run()` feeds `Candle`→`_on_candle` (strategy fires) and every other event→
  `engine.on_event` (feature update only) — so L2Book/OI inform features; the strategy still evaluates on
  candle closes, exactly as live.
- Archive present locally: `data/raw/{candle,l2book,oi,trade}/{BTC,ETH}/` — 17 files each, 2026-03-22..06-12
  (gappy dev-run days). VPS continuous since ~06-14.
- `require_microstructure_gates` default `True`; Track-B preset explicitly set it `False`. Track-A just omits
  that override.
- ReplayRunner buffers ALL events into a heap (loads every file up front) — the memory ceiling above is real.

## Phase B — HL-native historical OHLC source (FOLLOW-ON, scoped only — its own brief after A)

- **Acceptance (sketch):** `run_backtest.py --source hl` fetches historical OHLC via
  `HLInfoClient.get_candle_snapshot` (extend `CandleBackfiller` in `src/venues/hyperliquid/backfill.py` or a
  new `HLCandleSource` mirroring `YahooDataSource`) for symbol/interval/window; re-run the GO candidates on
  HL's own perp OHLC; compare to yfinance to quantify the spot-vs-perp seam. Still OHLC-only (gates OFF),
  reaches back to ~2023 HL perp launch (no 2022 bear). Closes the instrument-mismatch, not the bull-flattery.
