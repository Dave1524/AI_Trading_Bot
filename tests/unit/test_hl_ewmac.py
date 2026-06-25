"""B1 — EWMAC (vol-scaled EWMA-crossover trend) — HTF re-basing epic, first net-new edge.

EWMAC trades a normalized fast-minus-slow EWMA crossover, scaled by recent
volatility (ATR), long when the fast EWMA leads and short when it lags. It is
bidirectional (the missing short leg), registered through the strategy registry
(zero kernel change), and pure price (nothing new beyond A1).

Covers the brief's TDD list:
  - forecast sign drives side (LONG when fast leads, SHORT when it lags)
  - vol-scaling (higher ATR → smaller normalized forecast for the same gap)
  - no-signal in chop (interleaving EWMAs → sub-threshold forecast)
  - HTF cadence (one close per bar window — snag #47)
  - interval-aware ATR stop hint
  - warmup is silent
  - registration + meta declares the trend family
"""

from __future__ import annotations

from domain.types import Side
from strategy.meta import StrategyMeta
from strategy.plugins.ewmac import SETUP_ID, EWMACStrategy
from strategy.registry import get, get_meta

from tests.unit.test_hl_strategies import make_features


def _config(**overrides) -> dict:
    base = {
        "ewmac_fast_span": 4,
        "ewmac_slow_span": 8,
        "ewmac_forecast_threshold": 0.50,
        "ewmac_stop_atr_mult": 2.0,
        "ewmac_bar_interval_ms": 60_000,
        "confidence": 0.65,
        "default_size": 1.0,
        "spread_bps_lockout": 20.0,
        "vol_lockout_atr_bps": 100.0,
        "management_profiles": {SETUP_ID: {"stop_style": "ratchet", "tp_split": "40_40_20"}},
    }
    base.update(overrides)
    return base


def _feed(strategy: EWMACStrategy, closes: list[float], **feature_overrides):
    """Feed a close series bar-by-bar (one bar window each); return the LAST result.

    Default snapshot is non-locked-out with a small ATR so the vol lockout never
    fires and the vol-scale denominator is well-defined; override per-call.
    """
    result = None
    defaults = dict(
        spread_bps=2.0,
        atr_1m=1.0,  # low enough that atr/px*1e4 stays under the 100bps vol lockout
        symbol="BTC",
    )
    defaults.update(feature_overrides)
    for i, px in enumerate(closes):
        feats = make_features(
            **{**defaults, "mark_px": px, "oracle_px": px,
               "updated_ts_ms": 1_700_000_000_000 + i * 60_000}
        )
        result = strategy.on_bar(feats)
    return result


# ---------------------------------------------------------------------------
# Registration (zero-kernel-change criterion)
# ---------------------------------------------------------------------------

def test_ewmac_is_registered():
    assert get(SETUP_ID) is EWMACStrategy


def test_ewmac_meta_declares_trend_family():
    meta = get_meta(SETUP_ID)
    assert isinstance(meta, StrategyMeta)
    assert meta.family == "trend"
    assert meta.setup_id == SETUP_ID
    assert 0.0 < meta.capital_pct <= 1.0


def test_ewmac_bound_to_go_interval():
    """B1 gate: a recorded harness GO verdict (net-of-12bps multi-regime, non-negative
    1d-2022 bear proxy on BOTH BTC and ETH at 64/256) binds EWMAC to its winning
    daily interval. See DOC-004."""
    assert get_meta(SETUP_ID).bar_interval == "1d"


# ---------------------------------------------------------------------------
# Warmup safety
# ---------------------------------------------------------------------------

def test_returns_none_during_warmup():
    s = EWMACStrategy(_config())
    # fewer bars than slow_span (8) → silent
    assert _feed(s, [100.0, 101.0, 102.0]) is None


def test_all_none_features_no_crash_no_signal():
    s = EWMACStrategy(_config())
    assert s.on_bar(make_features()) is None


# ---------------------------------------------------------------------------
# Forecast sign drives side (the bidirectional proof)
# ---------------------------------------------------------------------------

def test_rising_trend_fires_long():
    """A sustained up-trend → fast EWMA leads slow → forecast > threshold → LONG."""
    s = EWMACStrategy(_config())
    closes = [100.0 + i for i in range(20)]  # steady uptrend, > slow_span bars
    sig = _feed(s, closes)
    assert sig is not None
    assert sig.side == Side.LONG
    assert sig.setup_id == SETUP_ID
    assert sig.rationale


def test_falling_trend_fires_short():
    """A sustained down-trend → fast EWMA lags slow → forecast < -threshold → SHORT.

    Proves the bidirectional short leg the structural book lacks.
    """
    s = EWMACStrategy(_config())
    closes = [200.0 - i for i in range(20)]  # steady downtrend
    sig = _feed(s, closes)
    assert sig is not None
    assert sig.side == Side.SHORT


# ---------------------------------------------------------------------------
# Vol-scaling: higher ATR → smaller normalized forecast for the SAME crossover gap
# ---------------------------------------------------------------------------

def test_vol_scaling_shrinks_forecast_in_higher_atr():
    # threshold=0.0 so the forecast always fires and we can compare magnitudes;
    # vol-scaling (not the gate) is the property under test.
    closes = [100.0 + i for i in range(20)]
    low_atr = EWMACStrategy(_config(ewmac_forecast_threshold=0.0, vol_lockout_atr_bps=1000.0))
    _feed(low_atr, closes, atr_1m=1.0)
    high_atr = EWMACStrategy(_config(ewmac_forecast_threshold=0.0, vol_lockout_atr_bps=1000.0))
    _feed(high_atr, closes, atr_1m=5.0)

    # Re-feed a final identical bar to read the live forecast off metadata.
    def _final_forecast(strat: EWMACStrategy, atr: float) -> float:
        feats = make_features(
            mark_px=120.0, oracle_px=120.0, atr_1m=atr, spread_bps=2.0, symbol="BTC",
            updated_ts_ms=1_700_000_000_000 + 999 * 60_000,
        )
        sig = strat.on_bar(feats)
        assert sig is not None
        return abs(sig.metadata["forecast"])

    f_low = _final_forecast(low_atr, 1.0)
    f_high = _final_forecast(high_atr, 5.0)
    assert f_high < f_low


# ---------------------------------------------------------------------------
# No-signal in chop (interleaving EWMAs → sub-threshold forecast)
# ---------------------------------------------------------------------------

def test_chop_produces_no_signal():
    s = EWMACStrategy(_config())
    # oscillate tightly around 100 so fast/slow EWMAs interleave near zero gap
    closes = [100.0 + (1.0 if i % 2 == 0 else -1.0) for i in range(40)]
    sig = _feed(s, closes)
    assert sig is None


# ---------------------------------------------------------------------------
# Mandatory volatility lockout runs first
# ---------------------------------------------------------------------------

def test_volatility_lockout_blocks_signal():
    s = EWMACStrategy(_config())
    closes = [100.0 + i for i in range(20)]
    sig = _feed(s, closes, spread_bps=50.0)  # wide spread → lockout
    assert sig is None


# ---------------------------------------------------------------------------
# HTF cadence: one close per bar window (snag #47), never per tick
# ---------------------------------------------------------------------------

def test_intra_bar_ticks_collapse_to_one_close_per_bar():
    """Many flat ticks inside one bar window must advance the EWMA only once."""
    s = EWMACStrategy(_config())
    base = 1_700_000_000_000

    def _tick(px: float, ts_ms: int):
        return make_features(mark_px=px, oracle_px=px, atr_1m=1.0, spread_bps=2.0,
                             symbol="BTC", updated_ts_ms=ts_ms)

    bars_seen_before = 0
    for bar_i in range(20):
        minute = base + bar_i * 60_000
        for t in range(8):  # 8 intra-minute ticks
            s.on_bar(_tick(100.0 + bar_i, minute + t * 1000))
    # 20 bar windows × 8 ticks = 160 calls, but only 20 closes sampled.
    assert s._bars_seen == 20
    assert bars_seen_before == 0


def test_missing_timestamp_does_not_accumulate():
    s = EWMACStrategy(_config())
    for px in range(20):
        s.on_bar(make_features(mark_px=float(px), oracle_px=float(px), atr_1m=1.0,
                               spread_bps=2.0, symbol="BTC", updated_ts_ms=0))
    assert s._bars_seen == 0


def test_backward_clock_step_does_not_resample():
    s = EWMACStrategy(_config())
    base = 1_700_000_000_000

    def _tick(px: float, ts_ms: int):
        return make_features(mark_px=px, oracle_px=px, atr_1m=1.0, spread_bps=2.0,
                             symbol="BTC", updated_ts_ms=ts_ms)

    s.on_bar(_tick(105.0, base + 2 * 60_000))  # bucket N+2 → sampled
    s.on_bar(_tick(104.0, base + 1 * 60_000))  # clock steps back → skip
    s.on_bar(_tick(103.0, base + 0 * 60_000))  # earlier → skip
    assert s._bars_seen == 1


# ---------------------------------------------------------------------------
# Interval-aware ATR stop hint
# ---------------------------------------------------------------------------

def test_long_stop_hint_below_entry_by_atr_mult():
    # raise the ATR-bps vol lockout so atr_1m=3.0 (252 bps on px~119) is allowed —
    # the stop geometry, not the lockout, is under test.
    s = EWMACStrategy(_config(ewmac_stop_atr_mult=2.0, vol_lockout_atr_bps=1000.0))
    closes = [100.0 + i for i in range(20)]
    sig = _feed(s, closes, atr_1m=3.0)
    assert sig is not None
    assert sig.side == Side.LONG
    assert sig.stop_px is not None
    # entry = last close (119.0); stop = 119 - 2.0*3.0 = 113.0
    assert sig.stop_px < 119.0
    assert abs(sig.stop_px - (119.0 - 6.0)) < 1e-6


def test_short_stop_hint_above_entry_by_atr_mult():
    s = EWMACStrategy(_config(ewmac_stop_atr_mult=2.0, vol_lockout_atr_bps=1000.0))
    closes = [200.0 - i for i in range(20)]
    sig = _feed(s, closes, atr_1m=3.0)
    assert sig is not None
    assert sig.side == Side.SHORT
    assert sig.stop_px is not None
    # entry = last close (181.0); stop = 181 + 2.0*3.0 = 187.0
    assert sig.stop_px > 181.0
    assert abs(sig.stop_px - (181.0 + 6.0)) < 1e-6


def test_stop_hint_none_when_atr_absent_fail_safe():
    """No ATR → no stop hint (let the risk planner decide); never an error."""
    s = EWMACStrategy(_config())
    closes = [100.0 + i for i in range(20)]
    # atr absent → vol_scale falls back to a price fraction so a signal can still
    # fire, but the stop hint is None (fail-safe).
    sig = _feed(s, closes, atr_1m=None)
    if sig is not None:
        assert sig.stop_px is None


# ---------------------------------------------------------------------------
# Management profile flows from config
# ---------------------------------------------------------------------------

def test_signal_carries_management_profile_from_config():
    s = EWMACStrategy(_config())
    closes = [100.0 + i for i in range(20)]
    sig = _feed(s, closes)
    assert sig is not None
    assert sig.management_profile is not None
    assert sig.management_profile.stop_style == "ratchet"


# ---------------------------------------------------------------------------
# seed_rolling_state — HTF backfill warmup (A3 gap fix)
# ---------------------------------------------------------------------------

_DAY_MS = 86_400_000
_BASE_TS = 1_700_000_000_000


def _daily_config(**overrides) -> dict:
    """Config bound to 1d bar windows (matches the live EWMAC deployment)."""
    base = _config(
        ewmac_fast_span=2,
        ewmac_slow_span=4,
        ewmac_bar_interval_ms=_DAY_MS,
    )
    base.update(overrides)
    return base


def _seed_bars(strat: EWMACStrategy, n: int, start_px: float = 100.0, step: float = 2.0):
    """Seed ``n`` daily bars oldest-first into ``strat`` via seed_rolling_state."""
    bars = [(_BASE_TS + i * _DAY_MS, start_px + i * step) for i in range(n)]
    strat.seed_rolling_state(bars)


def test_seed_rolling_state_lifts_warmup_guard():
    """Seeding slow_span bars lets the next on_bar emit a signal (not blocked by warmup)."""
    strat = EWMACStrategy(_daily_config())
    _seed_bars(strat, n=4)  # 4 = slow_span
    assert strat._bars_seen == 4

    # First live bar (next day bucket, same uptrend)
    feats = make_features(
        mark_px=108.0, oracle_px=108.0, symbol="BTC",
        updated_ts_ms=_BASE_TS + 4 * _DAY_MS + 1000,
        spread_bps=2.0, atr_1m=1.0,
    )
    result = strat.on_bar(feats)
    assert result is not None
    assert result.side == Side.LONG


def test_seed_rolling_state_deduplicates_same_bucket():
    """Multiple bars that fall in the same day bucket count as one."""
    strat = EWMACStrategy(_daily_config())
    # 4 bars all within the same day (different ms offsets, same bucket)
    bars = [(_BASE_TS + i * 1000, 100.0 + i) for i in range(4)]
    strat.seed_rolling_state(bars)
    assert strat._bars_seen == 1


def test_seed_rolling_state_blocks_same_bucket_on_bar():
    """After seeding, on_bar with the same bucket as the last seeded bar returns None."""
    strat = EWMACStrategy(_daily_config())
    _seed_bars(strat, n=4)
    last_seeded_ts = _BASE_TS + 3 * _DAY_MS
    # Same bucket — should be deduped before signal evaluation
    feats = make_features(
        mark_px=106.0, oracle_px=106.0, symbol="BTC",
        updated_ts_ms=last_seeded_ts + 500,  # still in the same day bucket
        spread_bps=2.0, atr_1m=1.0,
    )
    assert strat.on_bar(feats) is None


def test_seed_rolling_state_noop_on_base_strategy():
    """BaseStrategy.seed_rolling_state is a no-op (no AttributeError on other strategies)."""
    from strategy.mean_reversion import MeanReversionStrategy
    config = {
        "long_max": 0.2, "short_min": 0.8, "imbalance_min": 0.1,
        "stop_buffer_bps": 10.0, "confidence": 0.65, "default_size": 1.0,
        "spread_bps_lockout": 20.0, "vol_lockout_atr_bps": 100.0,
        "management_profiles": {},
    }
    strat = MeanReversionStrategy(config)
    bars = [(_BASE_TS + i * _DAY_MS, 100.0 + i) for i in range(4)]
    strat.seed_rolling_state(bars)  # must not raise
