# Brief: Regime classifier — 15m ATR percentile window + hysteresis

**Date:** 2026-06-30   **Verify:** `make test-hl` + `make lint`

## Problem

`RegimeClassifier` computes the ATR-percentile VOLATILE gate from a 100-entry deque of
1m ATR values (≈ 100-minute window). `RegimeClassifierAgent` runs every 60 s, so a single
spiky 1m candle pushes the current bar to the ~100th percentile of a 100-minute history and
trips VOLATILE. The gate then flickers VOLATILE ↔ TRENDING every 1–2 minutes because the
80th-percentile threshold sits right on the edge of normal intraday noise.

The resulting deadlock: TRENDING activates only hl_v_reversal + hl_ewmac (both 1d strategies
that fire at most once per day), and VOLATILE activates nothing. No regime produces a
mean_reversion / range_reversion signal for days.

ADX already reads the 15m timeframe (`regime_adx_key="adx_15m"`, HL-PR-06). The ATR
percentile must follow. 100 bars × 15m = 25 hours — a meaningfully slow window that
ignores single-candle wicks and produces stable 4–24 hour regime blocks.

`atr_15m` is already computed by `OnlineFeatureEngine` and published to
`hl:features:{symbol}:latest` (`src/features/registry.py:26`, `src/features/online.py:106`).

## Acceptance criteria

1. `RegimeClassifier.classify()` reads `features["atr_15m"]` (or the value of the new
   `regime_atr_key` config knob) for ATR-percentile computation, not `features["atr_1m"]`.
2. The deque only grows when the ATR value CHANGES from the last-appended value — prevents
   duplicate entries from the 60 s cycle running 15 times per 15m bar.
3. VOLATILE is not immediately cleared on one below-threshold sample. Requires
   `regime_volatile_exit_bars` (default 3) consecutive non-spike samples before exiting.
4. `_DEFAULT_REGIME_CONFIG` in `scripts/run_hl.py` sets `"regime_atr_key": "atr_15m"` and
   `"regime_volatile_exit_bars": 3`. The window stays `"regime_atr_window": 100`.
5. `make test-hl` and `make lint` are green.
6. Backward compat: default for `regime_atr_key` in `RegimeClassifier.__init__` is `"atr_1m"`
   so existing tests that pass `atr_1m` features continue to work without change.

## Files to modify

- `src/strategy/regime_classifier.py` — three changes (see Notes)
- `scripts/run_hl.py` — add two knobs to `_DEFAULT_REGIME_CONFIG`

## Files to create

- `tests/unit/test_hl_regime_classifier.py` — EXTEND (do not rewrite); add two new test
  classes at the bottom

## Test plan

### New class `TestHtfAtrWindow` in `test_hl_regime_classifier.py`

- `test_atr_15m_key_used_for_percentile` — configure `regime_atr_key="atr_15m"`, build
  features with a normal `atr_1m` and a spiked `atr_15m`; assert VOLATILE fires. Then swap
  (spiked `atr_1m`, normal `atr_15m`); assert NOT VOLATILE. Proves the key switch works.
- `test_deduplication_same_value_not_appended` — call `classify()` 5 times with the same
  `atr_15m` value; assert `len(classifier._atr_window) == 1`. Proves the 60 s cycle does
  not bloat the window.
- `test_deduplication_new_value_appended` — call with value A, then value B; assert
  `len(classifier._atr_window) == 2`.
- `test_window_fills_on_unique_values_only` — supply 100 unique values then a spike; the
  spike should be percentile-ranked against 100 unique prior samples, not 15 copies of 1.

### New class `TestVolatileHysteresis` in `test_hl_regime_classifier.py`

- `test_volatile_does_not_clear_on_single_below_threshold` — fill window, trigger spike
  (VOLATILE), then supply one below-threshold value; assert still VOLATILE.
- `test_volatile_clears_after_n_consecutive_clean` — trigger spike, then supply exactly
  `regime_volatile_exit_bars` (3) consecutive non-spike unique values; assert clears on the
  Nth call.
- `test_volatile_resets_counter_on_re_spike` — spike → 2 clean → re-spike → assert counter
  resets (still VOLATILE even after 2 + 1 clean would have hit threshold if not reset).
- `test_non_volatile_start_not_held_by_hysteresis` — classifier starts clean (no prior
  spike), non-spike call → RANGE/TRENDING immediately (hysteresis does not activate on
  cold start). Init `_consecutive_below = exit_bars` as the "cleared" sentinel.

### Existing tests

All existing tests must remain green without modification. The default `regime_atr_key`
stays `"atr_1m"` in `RegimeClassifier.__init__`, so all existing `_features()` helpers and
`_config()` calls that pass `atr_1m` continue to work exactly as before.

## Out of scope / do not touch

- `src/agents/hl_regime_classifier_agent.py` — no change; the agent's 60 s cycle and
  `updated_ts_ms` change-detection remain as-is. Deduplication lives inside the classifier.
- `src/risk/hl_default_risk_config.py` — regime knobs live in `_DEFAULT_REGIME_CONFIG` in
  `scripts/run_hl.py`, not in the shared risk config. Do not add them there.
- `src/risk/hl_risk_agent.py` — reads regime from Redis, unaffected.
- `src/allocator/` — unaffected.
- Any Polymarket code.

## Notes / implementation detail

### `src/strategy/regime_classifier.py` — three changes

**1. `__init__` additions:**
```python
self._atr_key = str(config.get("regime_atr_key", "atr_1m"))
self._volatile_exit_bars = int(config.get("regime_volatile_exit_bars", 3))
self._last_atr_value: float | None = None
self._consecutive_below: int = self._volatile_exit_bars  # "cleared" sentinel on cold start
```

**2. `classify()` — guard + dedup before appending:**
```python
atr_raw = features.get(self._atr_key)
oracle_px = features.get("oracle_px")
adx = features.get(self._adx_key)
if adx is None or atr_raw is None or not oracle_px:
    return None

atr_pct = float(atr_raw) / oracle_px * _BPS

# Only append when the value has changed (15m bar just closed)
if atr_pct != self._last_atr_value:
    self._atr_window.append(atr_pct)
    self._last_atr_value = atr_pct

atr_percentile = self._compute_percentile(atr_pct)
```

Remove the old `atr_1m` read and the standalone `self._atr_window.append(atr_pct)` line.

**3. `_is_volatile()` — hysteresis:**
```python
def _is_volatile(self, features: dict, atr_pct: float, atr_percentile: float) -> bool:
    if self._filter.volatility_lockout(features):
        self._consecutive_below = 0
        return True
    triggered = (
        atr_percentile >= 0.0
        and atr_percentile >= self._vol_atr_percentile
        and atr_pct >= self._vol_rel_spike_mult * self._window_median()
    )
    if triggered:
        self._consecutive_below = 0
        return True
    self._consecutive_below = min(self._consecutive_below + 1, self._volatile_exit_bars)
    return self._consecutive_below < self._volatile_exit_bars
```

### `scripts/run_hl.py` — add two lines to `_DEFAULT_REGIME_CONFIG`

```python
"regime_atr_key": "atr_15m",    # was hardcoded atr_1m in classifier; 100×15m = 25h window
"regime_volatile_exit_bars": 3,  # consecutive clean 15m bars before VOLATILE clears
```

Add after the `"regime_source": "hl"` line (around line 202).
