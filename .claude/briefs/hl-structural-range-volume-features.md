# Brief: HL structural range levels + volume features (DoopieCash "5 levels")
**Spec:** N/A (snag-driven; feeds North Star M1 / DoopieCash APA setups)  **Date:** 2026-06-16

> **Why this brief exists.** It is the *shared unlock* for three snag items that all
> block on the same missing primitive — the HL feature engine exposes neither
> **volume** nor any **structural range** concept:
> - **#48 De Abrupte Ontsnapping** (high-vol range breakout) — needs volume + range levels.
> - **#49 De Onderbreking** (mid-move stutter) — needs range levels; depends on #48.
> - **#50 structural no-trade-zone veto** — the shipped `hl_no_trade_zone.py` is an
>   *interim Bollinger %B proxy*; its docstring says so explicitly: "the interim proxy
>   for the true daily-range 5-levels until a session-range feature lands."
>
> This brief builds **only the feature layer** (volume + the DoopieCash "5 levels" in
> `OnlineFeatureEngine`). The three consumers above become thin follow-up briefs that
> read the new snapshot keys. (#47 `hl_v_reversal`-missing-from-P&L is a separate
> `/diagnose` pass, not part of this brief.)

## Acceptance criteria
(Authored — no formal spec. Each is a testable behavior.)

1. After ≥ `range_min_bars` (default 60) closed **1m** bars for a symbol,
   `OnlineFeatureEngine.get_snapshot(symbol)` returns non-None `range_high`,
   `range_low`, `range_mid`, `range_key_upper`, `range_key_lower`, `range_pct`,
   `range_span_bps`. Before that threshold they are `None`.
2. `range_high` = max `bar.high` and `range_low` = min `bar.low` over the trailing
   `range_window_bars` (default 1440 ≈ 24h) closed 1m bars. Bars older than the window
   are evicted: a spike that scrolls out of the window no longer affects the levels.
3. The five levels satisfy `range_low < range_key_lower < range_mid < range_key_upper
   < range_high` whenever span > 0, with:
   `range_mid = (range_high + range_low)/2`,
   `range_key_upper = (range_high + range_mid)/2`,
   `range_key_lower = (range_mid + range_low)/2`.
4. `range_pct = (bar.close − range_low) / (range_high − range_low)` at the most recent
   1m close; `None` when span ≤ 0 (degenerate / warmup). In `[0,1]` for in-range price.
5. `range_span_bps = (range_high − range_low) / range_mid × 10_000`.
6. `volume_1m` = the most recent closed 1m bar's volume (set once any 1m bar closes).
7. `rel_volume_1m = volume_1m / SMA(volume, volume_sma_window=20)`; `None` until the SMA
   window fills; never raises on a zero/degenerate SMA (→ `None`).
8. All **nine** new keys appear in `FEATURE_NAMES` (`src/features/registry.py`) **and**
   in the `get_snapshot()` base dict. The existing completeness test
   (`test_hl_features.py:489`, "all FEATURE_NAMES present in snapshot") stays green.
9. The engine remains pure/streaming: **no wall-clock / calendar-day / timezone**
   dependency. Identical behavior in the live path (`HLDataPipelineAgent`) and the
   backtest path (`backtest/simulator.py`). Pre-existing snapshot keys/values are
   byte-identical while the new features are in warmup (`None`) — no regression to
   current consumers (TA agent, no-trade-zone veto, dashboard).
10. Fail-safe: missing / degenerate inputs never raise; they yield `None` — consistent
    with `strategy/regimes.py` and `risk/hl_no_trade_zone.py`.

## Design decision — rolling window, NOT calendar-day (locked)
The DoopieCash "5 levels" are drawn on the **daily range**. Two ways to compute it:
- **Rolling window (CHOSEN):** trailing N×1m bars (default 1440 ≈ 24h). TZ-free,
  always warm after `range_min_bars`, no engine re-architecture.
- Calendar-day (Amsterdam canonical trading day): faithful fixed daily lines, but adds
  TZ logic to a currently TZ-free streaming engine and has an early-session warmup hole.

**Rationale for rolling:** (a) keeps `OnlineFeatureEngine` pure/streaming/TZ-free —
consistent with its current design and the project decision "process TZ stays UTC";
(b) the first consumers (no-trade-zone veto, breakout strategy) only need "where is
price within the recent range," which a rolling window serves perfectly; (c) avoids the
just-after-midnight warmup hole a daily reset creates. **Documented upgrade path (NOT in
this brief):** a `range_mode` knob (`rolling` | `session_day`) where `session_day`
anchors to the Amsterdam canonical trading day for fixed daily reference lines (ties to
the clock/TZ work). Do not build `session_day` now.

## Files to create
- **`src/features/range_levels.py`** — the new "structural range" concept (own file per
  one-concept-per-file).
  - Module constants: `RANGE_WINDOW_BARS_DEFAULT = 1440`, `RANGE_MIN_BARS_DEFAULT = 60`.
  - `@dataclass(frozen=True) RangeLevels(high, low, mid, key_upper, key_lower, span_bps)`
    with method `.pct(price: float) -> float | None` = `(price-low)/(high-low)`, `None`
    if `span <= 0`. (Lets a consumer compute live position from its own ref price.)
  - `RollingRangeLevels(window_bars=RANGE_WINDOW_BARS_DEFAULT, min_bars=RANGE_MIN_BARS_DEFAULT)`
    with `.update(high: float, low: float) -> RangeLevels | None`. Backed by two
    `deque(maxlen=window_bars)` (highs, lows); returns `None` until `>= min_bars`
    samples; else builds `RangeLevels` from `max(highs)`/`min(lows)` (O(window) per bar
    is fine at 1m cadence — mirror `StreamingBBands`' simple-window style, no monotonic
    deque needed). Never raises.
- **`tests/unit/test_range_levels.py`** — unit tests for `RollingRangeLevels` /
  `RangeLevels` (see Test plan).

## Files to modify
- **`src/features/ta.py`** — add a generic `StreamingSMA(period)` streaming indicator
  (it belongs with the other streaming indicators here). `.update(value: float) ->
  float | None`; rolling list of length `period`, `None` until full, returns the mean.
  Mirror `StreamingBBands.__init__/update` window handling exactly.
- **`src/features/online.py`** —
  - `__init__`: add kwargs `range_window_bars: int = RANGE_WINDOW_BARS_DEFAULT`,
    `range_min_bars: int = RANGE_MIN_BARS_DEFAULT`, `volume_sma_window: int = 20`; store
    them as `self._` attrs. **Defaults are required** so the no-arg construction sites
    (`backtest/simulator.py:80,83`) keep working unchanged.
  - `_get_ta(symbol, tf)`: inside the existing `if tf == "1m":` block, add
    `"vol_sma": StreamingSMA(self._volume_sma_window)` and
    `"range": RollingRangeLevels(self._range_window_bars, self._range_min_bars)`.
  - `_on_bar_close(symbol, bar)`: inside the existing `if tf == "1m":` block (alongside
    vwap/adx/bb), compute and add to `vals`:
    - `vals["volume_1m"] = bar.volume`
    - `sma = ta["vol_sma"].update(bar.volume)`;
      `vals["rel_volume_1m"] = (bar.volume / sma) if sma else None`
    - `levels = ta["range"].update(bar.high, bar.low)`; if `levels` is not None set
      `range_high/low/mid/key_upper/key_lower`, `range_span_bps = levels.span_bps`,
      `range_pct = levels.pct(bar.close)`; if `None`, leave all range keys absent (so
      the base-dict `None` shows through).
  - `get_snapshot(symbol)`: add the nine new keys to the base dict with `None` defaults,
    under new comment blocks `# Volume` and `# Structural range (DoopieCash 5 levels)`.
- **`src/features/registry.py`** — append the nine new keys to `FEATURE_NAMES` (grouped
  with `# Volume` / `# Structural range` comments), in the same order as the snapshot.
- **`tests/unit/test_hl_features.py`** — extend (see Test plan).

## New interfaces
```
# src/features/range_levels.py
@dataclass(frozen=True)
RangeLevels(high: float, low: float, mid: float, key_upper: float, key_lower: float, span_bps: float)
  .pct(price: float) -> float | None          # (price-low)/(high-low); None if span <= 0
RollingRangeLevels(window_bars: int = 1440, min_bars: int = 60)
  .update(high: float, low: float) -> RangeLevels | None   # None until >= min_bars samples

# src/features/ta.py
StreamingSMA(period: int)
  .update(value: float) -> float | None        # None until `period` samples seen; else mean

# src/features/online.py — get_snapshot() new keys (all None during warmup):
volume_1m, rel_volume_1m,
range_high, range_low, range_mid, range_key_upper, range_key_lower, range_pct, range_span_bps

# src/features/registry.py
FEATURE_NAMES += the nine keys above (same order)
```
No new Redis keys, no new API endpoint: `_write_snapshot` already serializes
`get_snapshot()` to `hl:features:{symbol}:latest`, so the new keys persist automatically.

## Test plan
Run with **`make test-hl`** then **`make test-unit`** and **`make lint`** (PYTHONPATH=src
via Makefile — never raw pytest).
- **unit `tests/unit/test_range_levels.py`** (new):
  - warmup → `update` returns `None` for the first `min_bars-1` bars, non-None at `min_bars`.
  - levels correctness: feed a known high/low series; assert `high`/`low` = window
    max/min, and the mid/key quartile math + strict ordering (AC #3).
  - window eviction: push a spike then `window_bars` later bars; assert the spike no
    longer sets `high`/`low` (AC #2).
  - `RangeLevels.pct`: in-range → `[0,1]`; degenerate span (`high == low`) → `None`.
  - `span_bps` math.
  - Use `it.each`-style parametrization for multiple `(window_bars, min_bars)` cases.
- **unit `tests/unit/test_hl_features.py`** (extend, mirror existing style):
  - Drive `OnlineFeatureEngine().on_event(make_candle(...))` (helper:
    `tests/unit/_helpers/hl_factories.py:make_candle`) with ≥ `min_bars` synthetic 1m
    candles; assert the nine new keys are `None` during warmup then populated; assert
    `range_high`/`range_low` track the fed series and `volume_1m` == last bar volume.
  - `rel_volume_1m`: feed flat volumes then a 3× spike; assert ratio > 1 on the spike bar.
  - A `StreamingSMA` direct test (warmup `None`, mean correctness, window slide) — here
    or in `test_range_levels.py`.
  - Confirm `test_all_feature_names_present_in_snapshot` (line 489) and the no-dup test
    (line 498) stay green after the registry + snapshot edits.

## Do not touch
- **#48 De Abrupte Ontsnapping strategy** — a follow-up plugin in
  `src/strategy/plugins/` that *reads* `rel_volume_1m` + `range_high/low`. Out of scope.
- **#49 De Onderbreking strategy** — follow-up; depends on #48.
- **#50 structural no-trade-zone veto** — out of scope here. Do **not** edit
  `src/risk/hl_no_trade_zone.py`, `src/agents/hl_risk_agent.py`, or the no-trade-zone
  config knobs. (Integration point recorded below so that follow-up is thin.)
- The existing Bollinger %B veto behavior, the allocator (`src/allocator/`), the
  RegimeClassifier, `contracts/`, and **all Polymarket code**. Respect track boundaries:
  this is HL/`domain`-only — no `from contracts import`.
- Do **not** add calendar-day / timezone logic (the `session_day` mode is a documented
  future knob, not this brief).
- Do **not** plumb the new windows through YAML config — module-constant defaults +
  constructor kwargs match the engine's existing style (`_CLOSED_CANDLES_MAXLEN`,
  hard-coded `StreamingATR(14)`/`StreamingBBands(20)`). Config threading is a later option.

## Downstream integration points (out of scope — for the thin follow-up briefs)
- **#50 structural veto:** in `hl_no_trade_zone.py`, add a midpoint-band check that reads
  `range_pct` (or computes it from `range_low`/`range_high` + the risk agent's live
  `ref_px` via `RangeLevels.pct`): veto when price sits in the no-trade zone
  (`mid_band_low <= range_pct <= mid_band_high`, e.g. `[0.40, 0.60]`) regardless of side,
  and/or enforce "longs below `range_mid`, shorts above." The call site
  (`hl_risk_agent.py:243`) already consumes a returned reason string — no agent change
  beyond the comment. Knobs go in **both** config homes (`hl_default_risk_config.py` +
  `scripts/run_hl.py`).
- **#48 Abrupte Ontsnapping:** new plugin gates on `rel_volume_1m` (the "high-vol" proof)
  + uses `range_high`/`range_low` as the breakout level, entering on rejection of the
  broken line (DoopieCash "void"/retest).

## Pre-conditions / notes (verified against current code)
- `ClosedBar.volume` is available at `_on_bar_close` (aggregated sum across 1m sub-bars,
  `src/market_data/candles.py:62`). Compute range/volume features on the **1m** stream
  only — where `vwap`/`adx`/`bb` already live; ignore 5m/15m for these features.
- Only **closed** 1m bars feed the range (via `_on_bar_close`). The in-progress partial
  bars written by `current_partial_bars()` are chart-only and must NOT advance the range
  (same rule the TA indicators already follow).
- `_backfill_features()` (`hl_data_pipeline.py:113`) replays historical 1m candles
  through `on_event` at startup, so the rolling range and volume SMA **warm from
  backfilled history** — features are available shortly after engine start, not 24h later.
- `OnlineFeatureEngine` takes only `redis_ops` today; construction sites are
  `hl_data_pipeline.py:108` (live) and `backtest/simulator.py:80,83` (sim, via
  `_NullRedisOps`). New kwargs MUST have defaults so the sim sites stay call-compatible.
- `get_snapshot`'s contract ("All keys from FEATURE_NAMES are present") is enforced by
  `test_hl_features.py:489` — keep registry and snapshot in lock-step.
- Quick check before finishing: `grep -rn "len(FEATURE_NAMES)" tests/` for any hard-coded
  count assertion that adding nine keys would break (current dup-check at line 498 is
  count-agnostic, but verify).
- The five "key levels" are **mechanical quartiles** here (interim). True structural
  support/resistance clustering for the "2 key levels either side" is a later enhancement
  — note it in the module docstring, do not build it now.
