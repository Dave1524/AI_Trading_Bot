# Fix — HTF candle backfill (warm the 1d strategies on startup)

> **Follow-up to:** the HTF re-basing epic (`.claude/briefs/hl-htf-rebasing-epic.md`, merged `69f2530`,
> deployed to VPS). A3 bound `hl_range_reversion` + `hl_v_reversal` to `bar_interval="1d"` and B1 added
> `hl_ewmac` (GO @ 1d, 64/256). They are live but **inert** — they have no daily history to compute on.

## Why (context)

The engine's startup backfill (`CandleBackfiller`) fetches **only ~6h of 1m candles** and replays them
through the feature engine to warm 5m/15m indicators. The `hl:closed_candles:{symbol}:{tf}` sorted sets
persist in Redis across restarts, so 1h accreted to ~229 bars over many restarts — but **1d was added in
this deploy, so it starts from zero and accrues one bar per day from the live stream**. Live evidence
from the VPS right after the deploy (2026-06-23):

| TF | bars present |
|---|---|
| 1m / 5m / 15m | 500 each (backfilled) |
| 1h | 229 (persisted) |
| 4h | 3 |
| **1d** | **1** |

`hl:features:{sym}:1d:latest` does **not exist**. Consequences:

- **`hl_ewmac` (slow span 256 @ 1d)** needs ~256 daily bars → at 1 bar/day that is **~8–9 months to warm**.
- **`hl_v_reversal` @ 1d** and **`hl_range_reversion` @ 1d** likewise have no daily history.

So the entire HTF re-basing epic is live but cannot emit a single signal in any practical horizon. The
fix is to seed the HTF history on startup from the **same `candleSnapshot` REST endpoint the 1m backfill
already uses** (`HLInfoClient.get_candle_snapshot`), just with HTF intervals and a long lookback.

## Approach (WHAT — implementer owns the code)

- **Backfill the HTF closed-candle history directly.** On startup, for each symbol, fetch enough HTF
  history from `get_candle_snapshot` to warm the slowest live HTF strategy — at least the EWMAC slow span
  (**≥ 256 daily bars**; fetch with headroom, e.g. ~300–400) for **1d**, and a sensible depth for **4h**
  (and top **1h** up to its retention cap while you are there). HL `candleSnapshot` returns up to a few
  thousand rows per request, so a single call per (symbol, interval) suffices.
- **Route HTF candles through the per-interval warmup path** so that after backfill: (a)
  `hl:closed_candles:{symbol}:{4h,1d}` hold the seeded bars; (b) that interval's TA is warm; (c)
  `hl:features:{symbol}:{interval}:latest` is written. Reuse the A1/A3 per-interval snapshot machinery —
  do **not** invent a second routing path. (The existing 1m backfill replays 1m candles through
  `feature_engine.on_event`; HTF candles are already-closed bars at their own interval, so they need the
  per-interval close/persist/snapshot path, not the 1m aggregator.)
- **No phantom signals on replay (critical).** Seeding the 1d snapshot must NOT cause the bound strategies
  to fire 256× on backfilled history. Mirror the A3 / executor **skip-backlog** pattern: after seeding,
  set each `(symbol, interval)` change-detect cursor (`HLTAAgent._last_processed_ts_htf`) to the latest
  backfilled bar's ts so the first live evaluation happens on the **next live HTF close**, not on the
  replayed history.
- **Drop the still-forming HTF bar.** As the 1m backfiller already does (`_is_closed`), exclude the
  in-progress HTF bar so the live WS feed owns the current period (no duplicate / partial daily bar).
- **Raise the 1d closed-candle retention cap if needed** so it holds ≥ the EWMAC slow span (the 1m/5m/15m
  caps are 500; confirm the 1d cap is ≥ ~300, raise it if the seeded history would be trimmed below the
  warmup requirement).
- **Failure-safe, isolated — preserve the existing guarantees.** A REST fetch failure for any (symbol,
  interval) logs and degrades to cold warmup, never halts the pipeline (mirror `_backfill_symbol`).
  Backfilled HTF candles are replayed **only** through the feature/warmup path — never the stream writer,
  raw writer, clock-skew gate, bar-close pub/sub, or staleness flag — so they cannot emit phantom signals,
  write to live streams, or trip the halt.
- **Knob in both config homes (if you add one).** Any HTF-backfill lookback/depth knob → BOTH
  `src/risk/hl_default_risk_config.py` AND `scripts/run_hl.py` (must not drift). A static "≥ slowest HTF
  warmup" default needs no knob; prefer deriving the depth from the registered HTF strategies' warmup
  needs over a magic constant.

## Files to modify

- `src/venues/hyperliquid/backfill.py` (`CandleBackfiller` — HTF interval support: a method/param to fetch
  a given interval at a given depth, oldest-first, in-progress bar dropped)
- `src/agents/hl_data_pipeline.py` (`_backfill_features` / `_backfill_symbol` — also seed the HTF
  intervals the live strategies are bound to)
- `src/features/online.py` (a warmup-seed entry that updates per-interval TA + writes
  `hl:closed_candles:{sym}:{tf}` + the per-interval snapshot, without emitting through live channels — if
  the A1/A3 close path is not already callable for a backfilled bar)
- `src/agents/hl_ta_agent.py` (seed `_last_processed_ts_htf[(sym, interval)]` after backfill so no phantom
  fire — if the seam is not already exposed)
- `src/risk/hl_default_risk_config.py` AND `scripts/run_hl.py` (only if a backfill-depth knob is added —
  both homes)

## Files to create

- Co-located unit test(s) for the HTF backfill (extend `tests/unit/test_hl_data_pipeline.py` and/or a new
  `tests/unit/test_hl_htf_backfill.py`).

## TDD (`make test`)

- **HTF backfill seeds daily history:** with a mocked `get_candle_snapshot` returning N≥256 daily rows,
  `hl:closed_candles:{sym}:1d` holds the seeded bars (oldest-first, in-progress bar excluded) and the 1d
  TA/feature snapshot is populated.
- **EWMAC is warm after backfill:** given the seeded 1d history, `hl_ewmac` can compute a non-None forecast
  (its slow EWMA is populated) — proves the warmup actually reaches the strategy.
- **No phantom signals on replay:** seeding the 1d history does NOT cause a bound 1d strategy to emit a
  signal during backfill; the change-detect cursor is seeded so the first evaluation is on the next live
  1d close.
- **In-progress HTF bar dropped:** the still-forming daily bar (close time in the future) is excluded.
- **Failure-safe:** a `get_candle_snapshot` exception/empty for an interval logs and degrades to cold
  warmup; the pipeline keeps running and does not set `system:data_stale`.
- **Lower-TF + live path unchanged (regression):** the existing 1m→5m/15m backfill is byte-identical; the
  live 1m strategies' call count/signals are unchanged; Polymarket untouched.
- New data-pipeline behaviour touches the integration e2e → run **`make test`** (full) + `make lint`.

## Exit criteria

- After a cold start, `hl:closed_candles:{sym}:1d` holds ≥ the EWMAC slow span, `hl:features:{sym}:1d:latest`
  exists, and **`hl_ewmac` + `hl_v_reversal` are warm enough to evaluate on the next live 1d close** — no
  multi-month warmup.
- Backfilled history emits **zero** phantom signals.
- Failure-safe + live-stream isolation preserved (no phantom signals, no stream writes, no halt on REST
  failure).
- `make test` (full) + `make lint` green. **Deploy is the standard engine path** (VPS systemd
  `hl-trading-bot`, `git pull` + restart, no docker rebuild) — left as a separate gated step (tomorrow's
  plan), not part of this implementation.

## Constraints (epic cross-cutting rules — honour verbatim)

- **HL-isolated:** no `contracts` import, no Polymarket / shared `config.risk.*` change.
- **Both config homes:** any HL knob → `src/risk/hl_default_risk_config.py` AND `scripts/run_hl.py`.
- **Failure-safe:** REST failure / absent history → cold warmup, never a halt; backfill never emits live
  signals or writes live streams.
- **Research isolation** is N/A here (no backtest writes), but do not introduce any `variant='live'`
  trade writes from the backfill path.
