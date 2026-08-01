# Brief: Track-A A1 — HL-native `--source hl` OHLC + multi-year gross-edge proof
**Spec:** `hl-track-a-data-and-confirmation.md` Phase A1 · Phase-B sketch of `hl-backtest-harness-phase2-trackA.md` (lines 117–124) · RESEARCH-001 keystone
**Track:** HL — research-only in effect (no live-path change); code lives in `src/backtest/` + `scripts/` (NOT `src/research/`)
**Isolation:** branch  **Slug:** hl-track-a-a1-hl-ohlc-edge-proof
**Date:** 2026-07-08
**Verify:** `make test-hl` + `make lint`  ·  **Harness (this IS a STRATEGY/EDGE brief):** the `--source hl` runs below

> **Why this is the #1 keystone piece.** The one project question — *does any strategy clear
> ~12 bps net?* — is still unanswered on real data, and the live edge-gate replay is deteriorating
> (`shipped_net_usd` −279 → −1158 over 06-30→07-07; 07-07 paper day gross +$185 wiped by $253 fees =
> net −$67.63). A1 is the explicitly-unblocked, zero-external-dependency path: it runs the GO
> candidates over **years** of real HL perp OHLC (not 18 bull-flattered days, no AWS, no waiting).
> It unlocks the entire gated DEV-C stack ([[research-001-dev-c-experiment-registry]] →
> [[research-001-dev-c-dsr-in-reports]]) and may settle the keystone for several candidates before
> the A0 archive matters.

## Context confirmed against the repo (2026-07-08 — do not re-derive)

- `scripts/run_backtest.py` supports `--source {yahoo,archive}` only. **`--source hl` does not exist.**
- The candleSnapshot fetch machinery exists, but **only in `src/research/`** (`hl_candle_provider.py`
  `fetch_page`/`to_candle`; `ohlc_source.py` `OHLCCandleSource`). `tests/unit/test_hl_research_isolation.py`
  bans **all of `src/` (minus `src/research/`) plus `scripts/`** from importing `src/research/`
  (`_live_files()`). **So the backtest source may NOT import `hl_candle_provider`.** Build on the
  **venue seam** instead.
- Venue seam, importable by `src/backtest/` (precedent: `archive_sync.py` imports `venues.hyperliquid.normalize`):
  `HLInfoClient.get_candle_snapshot(symbol, interval, start_ms, end_ms) -> list[dict]`
  (`src/venues/hyperliquid/info_client.py:46`; rows `t/T/o/h/l/c/v/n`, `t` = epoch **ms**), and
  `CandleBackfiller.fetch_interval(...)` (`src/venues/hyperliquid/backfill.py:65`, `-> list[Candle]`).
  HL caps ~5000 bars/call (`MAX_BARS=4500`).
- `YahooDataSource` (`src/backtest/yahoo_source.py:30`) is the template: it maps **every** OHLC bar to a
  base `Timeframe.M1` candle with **synthetic uniform timestamps** (`base + i*60_000`); the
  `CandleAggregator` then derives the "5-bar/15-bar" HTF features. The GO 1d verdicts were earned this
  way — so the HL source must feed HL **1d** candles the same synthetic-M1 way for an apples-to-apples
  spot-vs-perp comparison.
- GO candidates (all `bar_interval="1d"`): `hl_ewmac` (trend, `plugins/ewmac.py`), `hl_v_reversal`
  (apa, `plugins/v_reversal.py`), `hl_range_reversion` (reversion, RANGE-only, `plugins/hl_range_reversion.py`).
- **`make test-hl` = `pytest tests/unit/ -k "test_hl" -n auto -q -m "not hl_net"`.** The gate only
  collects nodes matching `test_hl` and **excludes** `hl_net`. → the new test file must be named
  `test_hl_*` (the sibling `test_backtest_yahoo_source.py` is NOT caught by this gate), and any
  real-network fetch test must be marked `@pytest.mark.hl_net`.

## Acceptance criteria

1. **`HLCandleSource` implements `BacktestDataSource`** (`data_source.py`: `events() ->
   Iterator[Candle|L2Book|OI]`, strict ascending `exchange_ts`), mirroring `YahooDataSource`:
   constructor `(symbol, start, end, interval="1d")`, HL coin normalisation (`BTC`/`ETH`, plain
   upper-cased — not `BTC-USD`), each fetched bar → one base `Timeframe.M1` `Candle` with synthetic
   uniform `exchange_ts` (identical spacing convention to `yahoo_source`, incl. the non-zero base
   epoch so `v_reversal`'s `if not ts` guard doesn't drop bar 0).
2. **Pure row→Candle mapper** (`candles_from_hl_rows(rows, symbol, *, base_ts_ms=…) -> list[Candle]`),
   no network, mirroring `candles_from_frame`: malformed/NaN rows skipped, timestamps stay strictly
   monotonic over retained bars, `trades` = `int(row["n"])`, `volume` = `float(row["v"])`.
3. **Fetch via the venue seam only** — `HLInfoClient.get_candle_snapshot` (or `CandleBackfiller`).
   **No import of `src/research/`; no import of `contracts`.** Network is behind an **injectable seam**
   (constructor-injected `HLInfoClient` / a `post`-style callable, following `hl_candle_provider.fetch_page`
   and `HLInfoClient`'s own injectable poster) so tests run offline.
4. **Pagination** across the window in ≤`MAX_BARS` chunks (1d over ~2023→now ≈ ~1200 bars fits one
   call, but paginate so shorter intervals / longer windows don't silently truncate); de-dup on the
   page boundary; preserve ascending order.
5. **`scripts/run_backtest.py` grows `--source hl`**: add `"hl"` to the `--source` choices;
   `_DEFAULT_INTERVAL["hl"]="1d"`; `_DEFAULT_VARIANT["hl"]="bt_hl"`; `_build_source` `hl` branch →
   `HLCandleSource(...)`; `_build_config` `hl` → `default_backtest_config` (gates **OFF** — OHLC-only,
   like yahoo). No preset change; **cost honesty comes from the documented run flag** `--slippage-bps 3.5`
   (→ `2*(2.5+3.5) = 12 bps` round trip, the live floor).
6. **Edge run recorded in DOC-004** — each GO candidate (`hl_ewmac`, `hl_v_reversal`,
   `hl_range_reversion`) over the full HL 1d history for **BTC and ETH**, honest 12 bps, gates OFF:
   per-candidate **net P&L / Sharpe / trade count / total R** (what `run_backtest.py` prints), **plus a
   spot-vs-perp delta** against the existing `--source yahoo` GO table (DOC-004:1161–1189). Honest
   caveats annotated: HL perp reaches only ~2023 (no 2022 bear — the yahoo spot proxy is the sole bear
   touchpoint), no L2 in this track (that's A2), gates OFF.
7. **Isolation + variant hygiene:** all A1 trades `variant=bt_hl_*`, never `variant='live'`. Canonical
   `data/hl_trading.db` untouched by tests (`tmp_path` / injected fetch). `make test-hl` + `make test`
   + `make lint` green.

## Files to modify
- `scripts/run_backtest.py` — `--source hl` (choice + `_DEFAULT_INTERVAL`/`_DEFAULT_VARIANT` keys +
  `_build_source`/`_build_config` branches). Keep the change surgical; mirror the yahoo branch.
- `Docs/DOC-004-Development_Plan.md` — A1 dev-log entry: the per-candidate HL-OHLC edge table, the
  spot-vs-perp delta vs the yahoo GO verdicts, and the honest scope caveats.

## Files to create
- `src/backtest/hl_source.py` — `HLCandleSource` + the pure `candles_from_hl_rows` mapper (one concept
  per file; venue-seam fetch, no research import). Docstring states: mirrors `YahooDataSource`; the
  research `hl_candle_provider`/`ohlc_source` duplication is known debt owned by the boundary (do not
  "fix" it here by importing across the wall).
- `tests/unit/test_hl_backtest_source.py` — named `test_hl_*` so the gate collects it (see test plan).

## Test plan (`make test-hl`)
- **Pure mapper:** fabricated HL rows → ordered `Candle`s; synthetic `exchange_ts` strictly monotonic;
  malformed/NaN/missing-field rows skipped; `Timeframe.M1`; `market`/`trades`/`volume` set correctly.
- **Injected fetch + pagination:** a fake poster returning two pages across the `MAX_BARS` boundary →
  `HLCandleSource.events()` yields the concatenated, ascending, de-duped candle stream (no dup/gap at
  the seam).
- **Empty/malformed payload:** non-list / empty response → `events()` yields nothing, no exception.
- **Determinism:** same injected rows → identical event sequence across two runs.
- **`@pytest.mark.hl_net` (excluded from the gate):** optional real-network smoke — fetch a few recent
  BTC 1d bars, assert non-empty + row shape. Kept out of `make test-hl` by the `-m "not hl_net"` filter.

## Out of scope / do not touch
- **No DSR/PF/§5 verdict here.** The harness prints Sharpe/expectancy only, and it **cannot** import
  `src/research/` for DSR. The formal DSR-implied-Sharpe / PF / MC-ruin read is **downstream**: feed the
  resulting `variant=bt_hl_*` journal through the promotion-gate report
  ([[research-001-dev-c-dsr-in-reports]]) once it lands. A1 delivers the source + runs + raw edge
  metrics + caveats — nothing more.
- **No L2 / microstructure gates** — OHLC-only, gates OFF. The L2-gate effect size is **A2**
  (needs the A0 archive), a separate brief.
- **No live-path / engine change:** no `strategies_enabled`, allocator, or `src/risk/*` / risk-config
  edit; no `scripts/run_hl.py` change. No `contracts` import (HL track). No `src/research/` import
  (isolation). No Polymarket / shared `config.risk.*` change.

## Notes / preconditions
- The `--source yahoo` GO runs already exist (DOC-004:1161–1189) — A1 does **not** re-run them; it adds
  the HL-perp counterpart and computes the delta. The yahoo path remains the only pre-2023 bear proxy.
- Sequencing: A1 is independent and starts now. Its output is *scored* by
  [[research-001-dev-c-dsr-in-reports]] (which needs [[research-001-dev-c-experiment-registry]] first) —
  build those in parallel; they don't block A1's runs, only the formal §5 verdict on A1's journal.
- If a real-network fetch is flaky in CI, the gate never depends on it (`hl_net` excluded) — the pure
  mapper + injected-fetch tests carry the correctness proof, exactly as `yahoo_source` /
  `hl_candle_provider` do.
