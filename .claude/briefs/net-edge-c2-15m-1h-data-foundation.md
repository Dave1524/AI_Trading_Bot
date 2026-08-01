# Brief: C2 — 15m/1h data + feature foundation (candles, features, warmup, staleness)
**Date:** 2026-07-31   **Verify:** `make test-hl` + `make lint`
**Isolation:** branch   **Notion:** [C2](https://app.notion.com/p/3a58d7681ede81fa8dcaeb077efd9f49) (Net-Edge Reset, story 258)

## Why
Before a 15m/1h strategy can exist, the rails must be provably complete at those intervals:
gap-free closed candles, warm features within one bar of a cold restart, parity with the
research feature builder, and a staleness gate that accepts bar-open timestamps. The 07-12 P0
(a 30s gate rejecting every HTF signal *forever*, so the HTF book never traded a single bar)
is the failure class this story must make structurally impossible at 15m/1h.

## State of the world (verified, 2026-07-31 — the Notion premise is partly STALE)
The Notion note says "15m/1h exist only as regime plumbing." That was true before the HTF
re-basing epic. **Read this section before planning any build — most of the rails exist.**

- `src/market_data/candles.py::CandleAggregator` already derives 5m/15m/1h/4h/1d from the 1m
  stream. `KNOWN_BAR_INTERVALS = {1m, 5m, 15m, 1h, 4h, 1d}` is the single source of truth, and
  `bar_interval_seconds()` is the one owner of interval→duration.
- `src/features/online.py` already writes per-interval HTF snapshots:
  `_HTF_SNAPSHOT_INTERVALS = {15m, 1h, 4h, 1d}` → `_advance_htf_ta()` → `hl:features:{sym}:{tf}:latest`
  (`hl_features_interval()`), with **generic** key names (`adx`, `atr`, `range_*`) so a strategy
  reads the same names at any interval. `_get_ta()` instantiates vwap/adx/bb/vol_sma/range/vp for
  every HTF interval.
- Closed candles persist to `hl:closed_candles:{sym}:{tf}` (`_write_closed_candle`,
  `_CLOSED_CANDLES_MAXLEN = 500`).
- **The 07-12 staleness trap is already fixed**: `src/agents/hl_risk_agent.py::_is_stale_signal`
  (line ~589) uses an interval-aware ceiling via `_staleness_ceiling_ms` →
  `bar_interval_seconds(self._bar_interval(setup_id), default=floor_sec)`, floored at
  `stale_data_threshold_sec`. An unregistered setup_id falls back to the 30s floor.
- Startup backfill lookback was raised 360→600 1m bars (`dedeb83`, 2026-06-30) to warm the 15m
  regime ADX; `src/venues/hyperliquid/backfill.py` is the owner.

**So this story is verify-and-close-the-gaps, not build-from-scratch.** Its real output is the
set of tests that pin the four properties, plus whatever the tests expose as actually missing.

## Acceptance criteria
- [ ] **Cold-restart warmup:** a test proves 15m and 1h features are non-`None` (atr, adx, bb,
      range levels) after replaying the *actual configured* startup backfill depth through
      `OnlineFeatureEngine` — i.e. the assertion is driven by the real backfill lookback constant,
      not a hand-picked bar count. If today's depth is insufficient for 1h ADX (needs ~30 × 1h
      bars = 1800 × 1m), the backfill lookback is raised in this story and the test pins it.
- [ ] **Staleness regression (the 07-12 trap, structurally):** a parametrized test over every
      HTF interval in `KNOWN_BAR_INTERVALS` asserting (a) a signal stamped with the **bar-open**
      timestamp of a just-closed bar PASSES `_is_stale_signal`, and (b) a signal one full interval
      older than its ceiling is still REJECTED. Parametrized so 15m/1h are covered by construction
      and a future interval cannot be forgotten.
- [ ] **Gap-free candles:** a test feeding a 1m stream with a deliberate 3-bar hole asserts the
      aggregator emits no phantom bar, does not merge across the gap, and the closed-candle
      series remains strictly increasing in `open_ts_ms` at 15m and 1h.
- [ ] **Parity contract:** a test asserting the research feature builder and the live
      `OnlineFeatureEngine` produce identical 15m/1h feature values from identical candles
      (RESEARCH-001 parity contract — train-serve skew is the #1 prod risk). If the research
      builder does not yet cover 15m/1h, extend it to call the same pure `src/features/*` fns.
- [ ] Fail-safe intact: a genuine data gap still sets `system:data_stale` / halts. No widening of
      the freshness gate for LTF.
- [ ] `make test-hl` green, `make lint` green.

## Files to modify
- `src/venues/hyperliquid/backfill.py` — raise the startup 1m lookback **only if** the warmup
  test proves 1h indicators are under-warmed at today's depth. Comment the arithmetic
  (`N × 60 bars per 1h × warmup bars needed`) so the next interval addition is mechanical.
- `src/features/online.py` — only if the warmup/parity tests expose a gap. `_HTF_SNAPSHOT_INTERVALS`
  already covers 15m/1h; do not add 5m.
- `src/agents/hl_risk_agent.py` — only if the parametrized staleness test goes red. The
  interval-aware ceiling exists; the likely gap is the **unregistered-setup_id fallback** silently
  using the 30s floor. If so, make that path loud (log + a test) rather than silent.
- `src/research/` feature builder — extend to 15m/1h via the shared `src/features/*` fns if the
  parity test cannot be written against it today. **Research must not import live code**
  (isolation test); both sides call the pure feature fns.

## Files to create
- `tests/unit/test_hl_htf_feature_warmup.py` — cold-restart warmup at 15m/1h driven by the real
  backfill constant.
- `tests/unit/test_hl_htf_staleness_gate.py` — the parametrized bar-open-timestamp regression.
  Docstring must name the 07-12 P0 and why bar-open (not bar-close) stamping is legitimate.
- `tests/unit/test_hl_htf_candle_gaps.py` — 3-bar-gap aggregation behaviour at 15m/1h.
- `tests/unit/test_hl_htf_feature_parity.py` — research-vs-live parity on identical 15m/1h candles.

## Test plan
- All four new test files above, plus:
- Regression: `test_hl_htf_run_loop.py`, `test_hl_risk_agent.py`, the regime-classifier tests, and
  anything touching `bar_interval_seconds` must stay green — a widened staleness window that makes
  a 1m test pass is a red flag, not a fix.
- `make test-hl` (4280 tests). Use `make test-hl`, not an `-k` subset (Snag #62).

## Out of scope / do not touch
- Writing any 15m/1h **strategy** — that is C3 (design) and C4 (implementation).
- Raising `stop_params_by_interval["15m"]/["1h"]` min_atr_pct. The stop floor is a C3 design
  decision, enforced by the C1 guard; changing it here would be back-fitting.
- 5m. Deliberately excluded from `_HTF_SNAPSHOT_INTERVALS`; leave it excluded.
- The 1d book, the allocator, the executor.
- Polymarket anything.

## Notes / preconditions
- **C1 should land first** — the fee-floor guard is what will later force C2's floors to be
  correct. Not a hard dependency for the code, but the review order matters.
- Notion lists C2 as blocked-by C4; that is inverted in the Notion graph (C4's own Blocked-By
  correctly lists C2). Treat **C2 → C3 → C4** as the real order.
- Warmup gotcha (from the 06-30 regime incident): under-warmed indicators produce a *dark window*
  after every restart, not an error — the failure is silent. That is exactly why the acceptance
  criterion is a timed/replayed test and not a manual eyeball.
- Verify with `git status --porcelain` empty before trusting the gate.
- Track boundary: HL only. No `src/contracts/` import.

## Verification (E2E, manual — after the gate is green)
1. `python scripts/run_hl.py --pipeline-only` for 2h → `hl:features:{sym}:15m:latest` and
   `:1h:latest` update at each bar close; spot-check atr/adx against the exchange chart.
   (Check `pgrep -f run_hl.py` **and** `docker ps` for `hl_engine` first — singleton lock.)
2. Kill and restart mid-session → features warm again within one bar of each interval; no dark
   window in the logs.
3. Confirm `hl:closed_candles:{sym}:15m` timestamps are contiguous over the session.
