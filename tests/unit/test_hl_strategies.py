"""Unit tests for HL baseline strategies + regime filter (HL-PR-08).

Tests cover:
  - RegimeFilter: is_trend, is_range, volatility_lockout
  - TrendContinuationStrategy
  - MeanReversionStrategy
  - BreakoutStrategy
  - publish_signal Redis Stream output
  - None-safety during warmup (all features=None)
"""

from __future__ import annotations

import pytest

from domain.types import Side
from redis_layer.keys import hl_signals
from strategy.base import Signal, publish_signal
from strategy.breakout import BreakoutStrategy
from strategy.mean_reversion import MeanReversionStrategy
from strategy.regimes import RegimeFilter
from strategy.trend import TrendContinuationStrategy


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def make_features(**overrides) -> dict:
    """Build a complete feature snapshot with all FEATURE_NAMES keys set to None.

    Provides a warmup-safe baseline; use **overrides to set specific values.
    """
    base = {
        "atr_1m": None,
        "ema9_1m": None,
        "ema20_1m": None,
        "ema21_1m": None,
        "vwap_1m": None,
        "adx_1m": None,
        "bb_upper_1m": None,
        "bb_mid_1m": None,
        "bb_lower_1m": None,
        "atr_5m": None,
        "ema9_5m": None,
        "ema20_5m": None,
        "ema21_5m": None,
        "atr_15m": None,
        "ema9_15m": None,
        "ema20_15m": None,
        "ema21_15m": None,
        "spread_bps": None,
        "l2_imbalance": None,
        "ofi": None,
        "depth_bid_50bps": None,
        "depth_ask_50bps": None,
        "funding_rate": None,
        "open_interest": None,
        "mark_px": None,
        "oracle_px": None,
        "symbol": "BTC",
        "updated_ts_ms": 1_700_000_000_000,
    }
    base.update(overrides)
    return base


# ---------------------------------------------------------------------------
# RegimeFilter tests
# ---------------------------------------------------------------------------

class TestRegimeFilter:

    @pytest.mark.parametrize(
        ("adx", "expected"),
        [
            (30.0, True),    # ADX above trend threshold — trend (EMA slope is irrelevant)
            (75.0, True),    # strong trend — the live steady-state the old gate mislabelled
            (10.0, False),   # ADX below trend threshold
            (22.0, False),   # dead zone (adx_range_max..adx_trend_min) — not trend
            (None, False),   # adx_1m=None during warmup
        ],
        ids=["trend_true", "strong_trend", "adx_low", "dead_zone", "none_adx"],
    )
    def test_is_trend(self, adx, expected):
        # ADX-only contract: a flat ema20_15m must NOT block a trend (the 15m EMA is
        # flat between bar closes, so the old rising-slope gate read False ~14/15 ticks).
        rf = RegimeFilter({})
        assert rf.is_trend(make_features(adx_1m=adx, ema20_15m=100.0)) is expected

    def test_is_trend_flat_ema_across_calls(self):
        """ADX 75 with a flat 15m EMA across consecutive calls stays TRENDING — the
        real-world steady-state that the rising-EMA gate used to mislabel as RANGE."""
        rf = RegimeFilter({})
        feats = make_features(adx_1m=75.0, ema20_15m=100.0)
        rf.is_trend(feats)
        assert rf.is_trend(feats) is True

    @pytest.mark.parametrize(
        ("adx", "expected"),
        [
            (15.0, True),   # below range_max
            (25.0, False),  # above range_max
            (None, False),  # warmup guard
        ],
        ids=["range_true", "high_adx", "none_adx"],
    )
    def test_is_range(self, adx, expected):
        rf = RegimeFilter({})
        assert rf.is_range(make_features(adx_1m=adx)) is expected

    @pytest.mark.parametrize(
        ("config", "features_kwargs", "expected"),
        [
            ({}, {"spread_bps": 50.0}, True),
            ({"vol_lockout_atr_bps": 50.0}, {"atr_1m": 100.0, "oracle_px": 10_000.0}, True),
            ({}, {"spread_bps": 5.0, "atr_1m": 10.0, "oracle_px": 30_000.0}, False),
            ({}, {}, False),
        ],
        ids=["wide_spread", "high_atr_ratio", "normal", "all_none"],
    )
    def test_volatility_lockout(self, config, features_kwargs, expected):
        rf = RegimeFilter(config)
        assert rf.volatility_lockout(make_features(**features_kwargs)) is expected


# ---------------------------------------------------------------------------
# TrendContinuationStrategy tests
# ---------------------------------------------------------------------------

def _make_trend_strategy():
    return TrendContinuationStrategy({})


def _prime_trend_regime(strategy, adx=30.0, ema20_15m_start=100.0):
    """Prime RegimeFilter with one call so slope can be computed on next call."""
    strategy.on_bar(make_features(adx_1m=adx, ema20_15m=ema20_15m_start))


class TestTrendContinuationStrategy:

    def test_signal_long(self):
        """Bullish EMA cross + positive imbalance → LONG signal."""
        s = _make_trend_strategy()
        result = s.on_bar(make_features(
            adx_1m=30.0,
            ema9_5m=200.0,
            ema21_5m=190.0,
            l2_imbalance=0.3,
            spread_bps=5.0,
        ))
        assert result is not None
        assert result.side == Side.LONG
        assert result.setup_id == "hl_trend_continuation"
        assert result.confidence == pytest.approx(0.65)

    def test_signal_short(self):
        """Bearish EMA cross + negative imbalance → SHORT signal."""
        s = _make_trend_strategy()
        result = s.on_bar(make_features(
            adx_1m=30.0,
            ema9_5m=180.0,
            ema21_5m=190.0,
            l2_imbalance=-0.3,
            spread_bps=5.0,
        ))
        assert result is not None
        assert result.side == Side.SHORT
        assert result.setup_id == "hl_trend_continuation"
        assert result.confidence == pytest.approx(0.65)

    @pytest.mark.parametrize(
        "features_override",
        [
            {"adx_1m": 5.0, "ema9_5m": 200.0, "ema21_5m": 190.0, "l2_imbalance": 0.3},
            {"adx_1m": 30.0, "ema9_5m": 200.0, "ema21_5m": 190.0, "l2_imbalance": 0.3, "spread_bps": 50.0},
            {"adx_1m": 30.0, "ema9_5m": 180.0, "ema21_5m": 190.0, "l2_imbalance": 0.3, "spread_bps": 5.0},
            {"adx_1m": 30.0, "ema9_5m": 200.0, "ema21_5m": 190.0, "l2_imbalance": 0.05, "spread_bps": 5.0},
            {"adx_1m": 30.0, "ema9_5m": 200.0, "ema21_5m": 200.0, "l2_imbalance": 0.3, "spread_bps": 5.0},
            {"adx_1m": 30.0, "ema9_5m": 200.0, "ema21_5m": 190.0, "l2_imbalance": -0.3, "spread_bps": 5.0},
            {"adx_1m": 30.0, "ema9_5m": 180.0, "ema21_5m": 190.0, "l2_imbalance": -0.05, "spread_bps": 5.0},
        ],
        ids=[
            "regime_fail_low_adx",
            "lockout_wide_spread",
            "bearish_ema_positive_imbalance",
            "bullish_ema_imbalance_too_low",
            "equal_emas",
            "bullish_ema_negative_imbalance",
            "bearish_ema_imbalance_too_small",
        ],
    )
    def test_returns_none(self, features_override):
        s = _make_trend_strategy()
        assert s.on_bar(make_features(**features_override)) is None

    def test_metadata_populated(self):
        s = _make_trend_strategy()
        result = s.on_bar(make_features(
            adx_1m=30.0,
            ema9_5m=200.0,
            ema21_5m=190.0,
            l2_imbalance=0.3,
            spread_bps=5.0,
        ))
        assert result is not None
        assert "ema9_5m" in result.metadata
        assert "ema21_5m" in result.metadata
        assert "l2_imbalance" in result.metadata
        assert "adx_1m" in result.metadata


# ---------------------------------------------------------------------------
# MeanReversionStrategy tests
# ---------------------------------------------------------------------------

def _make_meanrev_strategy():
    return MeanReversionStrategy({})


class TestMeanReversionStrategy:

    def test_long_below_vwap(self):
        """Price below VWAP - z*ATR, range regime, positive imbalance → LONG signal."""
        s = _make_meanrev_strategy()
        vwap = 30_000.0
        atr = 100.0
        # price = vwap - 2 * atr (well below threshold of 1.5 * atr)
        price = vwap - 2.0 * atr
        result = s.on_bar(make_features(
            adx_1m=15.0,          # range regime (< 20)
            oracle_px=price,
            vwap_1m=vwap,
            atr_1m=atr,
            l2_imbalance=0.2,     # positive → LONG confirmation
            spread_bps=5.0,
        ))
        assert result is not None
        assert result.side == Side.LONG
        assert result.setup_id == "hl_mean_reversion"

    def test_short_above_vwap(self):
        """Price above VWAP + z*ATR, range regime, negative imbalance → SHORT signal."""
        s = _make_meanrev_strategy()
        vwap = 30_000.0
        atr = 100.0
        price = vwap + 2.0 * atr
        result = s.on_bar(make_features(
            adx_1m=15.0,
            oracle_px=price,
            vwap_1m=vwap,
            atr_1m=atr,
            l2_imbalance=-0.2,
            spread_bps=5.0,
        ))
        assert result is not None
        assert result.side == Side.SHORT

    @pytest.mark.parametrize(
        ("config", "adx", "oracle_offset_atr", "atr", "spread_bps"),
        [
            ({}, 30.0, -2.0, 100.0, None),                       # trend regime → not range
            ({"vol_cap_bps": 50.0}, 15.0, -2.0, 1_000.0, None),  # vol proxy exceeds cap
            ({}, 15.0, 0.0, 100.0, None),                        # price at VWAP — within band
            ({}, 15.0, -2.0, 100.0, 50.0),                       # lockout via wide spread
        ],
        ids=["trend_regime", "high_vol", "within_band", "lockout"],
    )
    def test_returns_none(self, config, adx, oracle_offset_atr, atr, spread_bps):
        s = MeanReversionStrategy(config)
        vwap = 30_000.0
        kwargs = {
            "adx_1m": adx,
            "oracle_px": vwap + oracle_offset_atr * atr,
            "vwap_1m": vwap,
            "atr_1m": atr,
            "l2_imbalance": 0.2,
        }
        if spread_bps is not None:
            kwargs["spread_bps"] = spread_bps
        assert s.on_bar(make_features(**kwargs)) is None

    def test_metadata_has_deviation_bps(self):
        """Signal metadata contains deviation_bps."""
        s = _make_meanrev_strategy()
        vwap = 30_000.0
        atr = 100.0
        result = s.on_bar(make_features(
            adx_1m=15.0,
            oracle_px=vwap - 2.0 * atr,
            vwap_1m=vwap,
            atr_1m=atr,
            l2_imbalance=0.2,
            spread_bps=5.0,
        ))
        assert result is not None
        assert "deviation_bps" in result.metadata


# ---------------------------------------------------------------------------
# BreakoutStrategy tests
# ---------------------------------------------------------------------------

def _make_breakout_strategy(config=None) -> BreakoutStrategy:
    return BreakoutStrategy(config or {})


def _warmup_breakout(strategy: BreakoutStrategy, n: int = 20, atr_val: float = 2.0):
    """Feed n bars with atr_5m=atr_val to fill the rolling window."""
    for _ in range(n):
        strategy.on_bar(make_features(
            atr_5m=atr_val,
            spread_bps=5.0,
            l2_imbalance=0.1,
        ))


class TestBreakoutStrategy:

    def test_signal_on_compression(self):
        """After warmup, ATR compression → Signal returned."""
        s = _make_breakout_strategy()
        # Fill window with high ATR (rolling_mean = 2.0)
        _warmup_breakout(s, n=20, atr_val=2.0)
        # Now submit compressed bar: 1.0 / 2.0 = 0.5 < 0.7
        result = s.on_bar(make_features(
            atr_5m=1.0,
            spread_bps=5.0,
            l2_imbalance=0.2,
        ))
        assert result is not None
        assert result.setup_id == "hl_breakout"

    @pytest.mark.parametrize(
        ("warmup_n", "atr_5m", "spread_bps", "l2_imbalance"),
        [
            (18, 1.0, 5.0, 0.2),   # insufficient history (18 + eval = 19 < 20)
            (20, 2.0, 5.0, 0.2),   # ratio=1.0 → no compression
            (20, 1.0, 20.0, 0.2),  # spread above cap
            (20, 1.0, 5.0, 0.02),  # imbalance below threshold
            (20, 1.0, 50.0, 0.3),  # lockout via wide spread
        ],
        ids=["insufficient_history", "no_compression", "wide_spread", "neutral_imbalance", "lockout"],
    )
    def test_returns_none(self, warmup_n, atr_5m, spread_bps, l2_imbalance):
        s = _make_breakout_strategy()
        _warmup_breakout(s, n=warmup_n, atr_val=2.0)
        result = s.on_bar(make_features(
            atr_5m=atr_5m,
            spread_bps=spread_bps,
            l2_imbalance=l2_imbalance,
        ))
        assert result is None

    @pytest.mark.parametrize(
        ("l2_imbalance", "expected_side"),
        [(0.3, Side.LONG), (-0.3, Side.SHORT)],
        ids=["long_positive_imbalance", "short_negative_imbalance"],
    )
    def test_direction_from_imbalance(self, l2_imbalance, expected_side):
        s = _make_breakout_strategy()
        _warmup_breakout(s, n=20, atr_val=2.0)
        result = s.on_bar(make_features(
            atr_5m=1.0,
            spread_bps=5.0,
            l2_imbalance=l2_imbalance,
        ))
        assert result is not None
        assert result.side == expected_side

    def test_metadata_keys(self):
        """Signal metadata has expected keys."""
        s = _make_breakout_strategy()
        _warmup_breakout(s, n=20, atr_val=2.0)
        result = s.on_bar(make_features(
            atr_5m=1.0,
            spread_bps=5.0,
            l2_imbalance=0.2,
        ))
        assert result is not None
        assert "atr_5m" in result.metadata
        assert "rolling_mean_atr" in result.metadata
        assert "compression_pct" in result.metadata
        assert "spread_bps" in result.metadata

    def test_custom_atr_window(self):
        """Custom atr_window=5 → signals available after 5 bars."""
        s = BreakoutStrategy({"atr_window": 5})
        _warmup_breakout(s, n=5, atr_val=2.0)
        result = s.on_bar(make_features(
            atr_5m=1.0,
            spread_bps=5.0,
            l2_imbalance=0.2,
        ))
        assert result is not None


# ---------------------------------------------------------------------------
# publish_signal tests
# ---------------------------------------------------------------------------

class TestPublishSignal:

    def test_writes_to_stream(self, redis_ops):
        """publish_signal writes correct fields to hl:signals:{symbol}."""
        sig = Signal(
            symbol="BTC",
            side=Side.LONG,
            size=1.0,
            confidence=0.65,
            setup_id="hl_trend_continuation",
            metadata={"ema9_5m": 200.0},
            exchange_ts=1_700_000_000_000,
        )
        publish_signal(redis_ops, sig)

        entries = redis_ops.stream_range(hl_signals("BTC"), "-", "+")
        assert len(entries) == 1
        _, fields = entries[0]
        assert fields["exchange_ts"] == "1700000000000"
        assert fields["setup_id"] == "hl_trend_continuation"
        assert fields["side"] == "LONG"
        assert fields["confidence"] == "0.65"
        assert fields["symbol"] == "BTC"
        # A price-less Signal must serialize to "0.0", not "None" (price defaults to None).
        assert fields["price"] == "0.0"

    def test_multiple_symbols_separate_streams(self, redis_ops):
        """Signals for different symbols go to separate streams."""
        for sym in ("BTC", "ETH"):
            publish_signal(redis_ops, Signal(
                symbol=sym, side=Side.SHORT, size=1.0, confidence=0.6,
                setup_id="hl_breakout", exchange_ts=0,
            ))
        assert redis_ops.stream_len(hl_signals("BTC")) == 1
        assert redis_ops.stream_len(hl_signals("ETH")) == 1


# ---------------------------------------------------------------------------
# Warmup / None-safety tests
# ---------------------------------------------------------------------------

class TestWarmupSafety:

    def test_all_strategies_none_on_warmup(self):
        """All features=None → all strategies return None without raising."""
        empty = make_features()  # all values None
        strategies = [
            TrendContinuationStrategy({}),
            MeanReversionStrategy({}),
            BreakoutStrategy({}),
        ]
        for s in strategies:
            result = s.on_bar(empty)
            assert result is None, f"{type(s).__name__} raised or returned non-None on warmup"

    def test_trend_stable_with_mixed_nones(self):
        """Partial feature dict (some None) → no exception, returns None."""
        s = TrendContinuationStrategy({})
        result = s.on_bar(make_features(adx_1m=30.0))  # ema20_15m still None
        assert result is None

    def test_meanrev_stable_with_none_oracle_fallback(self):
        """oracle_px=None, mark_px set → uses mark_px as fallback price."""
        s = MeanReversionStrategy({})
        vwap = 30_000.0
        atr = 100.0
        result = s.on_bar(make_features(
            adx_1m=15.0,
            oracle_px=None,
            mark_px=vwap - 2.0 * atr,   # below VWAP
            vwap_1m=vwap,
            atr_1m=atr,
            l2_imbalance=0.2,
            spread_bps=5.0,
        ))
        assert result is not None
        assert result.side == Side.LONG
