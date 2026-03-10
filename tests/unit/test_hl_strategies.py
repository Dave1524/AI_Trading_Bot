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

import fakeredis
import pytest

from domain.types import Side
from redis_layer.client import RedisClient
from redis_layer.keys import hl_signals
from redis_layer.operations import RedisOperations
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


def make_redis_ops() -> RedisOperations:
    """Create a RedisOperations instance backed by fakeredis."""
    server = fakeredis.FakeServer()
    fr = fakeredis.FakeRedis(server=server, decode_responses=True)
    config_obj = type("R", (), {"host": "localhost", "port": 6379, "db": 0,
                                 "password": None, "socket_timeout": 5})()
    client = RedisClient(config_obj)
    client._client = fr
    client._connected = True
    return RedisOperations(client)


# ---------------------------------------------------------------------------
# RegimeFilter tests
# ---------------------------------------------------------------------------

class TestRegimeFilter:

    def test_trend_true(self):
        """ADX above threshold and EMA slope positive → is_trend True."""
        rf = RegimeFilter({})
        # First call establishes prev; second call computes slope
        rf.is_trend(make_features(adx_1m=30.0, ema20_15m=100.0))
        result = rf.is_trend(make_features(adx_1m=30.0, ema20_15m=101.0))
        assert result is True

    def test_trend_adx_low(self):
        """ADX below threshold → is_trend False."""
        rf = RegimeFilter({})
        rf.is_trend(make_features(adx_1m=10.0, ema20_15m=100.0))
        result = rf.is_trend(make_features(adx_1m=10.0, ema20_15m=101.0))
        assert result is False

    def test_trend_ema_slope_flat(self):
        """EMA slope not positive → is_trend False."""
        rf = RegimeFilter({})
        rf.is_trend(make_features(adx_1m=30.0, ema20_15m=100.0))
        result = rf.is_trend(make_features(adx_1m=30.0, ema20_15m=100.0))  # no change
        assert result is False

    def test_trend_ema_slope_negative(self):
        """EMA declining → is_trend False."""
        rf = RegimeFilter({})
        rf.is_trend(make_features(adx_1m=30.0, ema20_15m=101.0))
        result = rf.is_trend(make_features(adx_1m=30.0, ema20_15m=100.0))
        assert result is False

    def test_trend_first_call_false(self):
        """First call always False — no previous EMA value for slope."""
        rf = RegimeFilter({})
        result = rf.is_trend(make_features(adx_1m=30.0, ema20_15m=100.0))
        assert result is False

    def test_trend_none_adx(self):
        """None adx_1m → is_trend False (warmup guard)."""
        rf = RegimeFilter({})
        rf.is_trend(make_features(ema20_15m=100.0))
        result = rf.is_trend(make_features(ema20_15m=101.0))
        assert result is False

    def test_range_true(self):
        """ADX below range_max → is_range True."""
        rf = RegimeFilter({})
        assert rf.is_range(make_features(adx_1m=15.0)) is True

    def test_range_false_high_adx(self):
        """ADX above range_max → is_range False."""
        rf = RegimeFilter({})
        assert rf.is_range(make_features(adx_1m=25.0)) is False

    def test_range_none_adx(self):
        """None adx_1m → is_range False (warmup guard)."""
        rf = RegimeFilter({})
        assert rf.is_range(make_features()) is False

    def test_volatility_lockout_spread(self):
        """Wide spread → lockout True."""
        rf = RegimeFilter({})
        assert rf.volatility_lockout(make_features(spread_bps=50.0)) is True

    def test_volatility_lockout_atr(self):
        """High ATR-based vol proxy → lockout True."""
        rf = RegimeFilter({"vol_lockout_atr_bps": 50.0})
        # atr_1m=100, oracle_px=10000 → 100/10000*10000 = 100 bps > 50 cap
        assert rf.volatility_lockout(
            make_features(atr_1m=100.0, oracle_px=10_000.0)
        ) is True

    def test_volatility_lockout_false_normal(self):
        """Normal conditions → lockout False."""
        rf = RegimeFilter({})
        assert rf.volatility_lockout(
            make_features(spread_bps=5.0, atr_1m=10.0, oracle_px=30_000.0)
        ) is False

    def test_volatility_lockout_none_values(self):
        """All None values → lockout False (safe default)."""
        rf = RegimeFilter({})
        assert rf.volatility_lockout(make_features()) is False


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
        """Full trend conditions → Signal(side=LONG, setup_id='hl_trend_continuation')."""
        s = _make_trend_strategy()
        _prime_trend_regime(s)
        result = s.on_bar(make_features(
            adx_1m=30.0,
            ema20_15m=101.0,   # slope > 0
            ema9_5m=200.0,
            ema21_5m=190.0,
            l2_imbalance=0.3,
            spread_bps=5.0,
        ))
        assert result is not None
        assert result.side == Side.LONG
        assert result.setup_id == "hl_trend_continuation"
        assert result.confidence == pytest.approx(0.65)

    def test_returns_none_regime_fail(self):
        """ADX too low → regime gate rejects → None."""
        s = _make_trend_strategy()
        _prime_trend_regime(s, adx=5.0)
        result = s.on_bar(make_features(
            adx_1m=5.0,
            ema20_15m=101.0,
            ema9_5m=200.0,
            ema21_5m=190.0,
            l2_imbalance=0.3,
        ))
        assert result is None

    def test_returns_none_lockout(self):
        """Wide spread triggers lockout → None regardless of other conditions."""
        s = _make_trend_strategy()
        _prime_trend_regime(s)
        result = s.on_bar(make_features(
            adx_1m=30.0,
            ema20_15m=101.0,
            ema9_5m=200.0,
            ema21_5m=190.0,
            l2_imbalance=0.3,
            spread_bps=50.0,   # triggers lockout
        ))
        assert result is None

    def test_returns_none_ema_bearish(self):
        """EMA(9) < EMA(21) → no crossover → None."""
        s = _make_trend_strategy()
        _prime_trend_regime(s)
        result = s.on_bar(make_features(
            adx_1m=30.0,
            ema20_15m=101.0,
            ema9_5m=180.0,    # below EMA21
            ema21_5m=190.0,
            l2_imbalance=0.3,
            spread_bps=5.0,
        ))
        assert result is None

    def test_returns_none_low_imbalance(self):
        """l2_imbalance below threshold → None."""
        s = _make_trend_strategy()
        _prime_trend_regime(s)
        result = s.on_bar(make_features(
            adx_1m=30.0,
            ema20_15m=101.0,
            ema9_5m=200.0,
            ema21_5m=190.0,
            l2_imbalance=0.05,  # below default 0.10
            spread_bps=5.0,
        ))
        assert result is None

    def test_metadata_populated(self):
        """Signal metadata contains expected keys."""
        s = _make_trend_strategy()
        _prime_trend_regime(s)
        result = s.on_bar(make_features(
            adx_1m=30.0,
            ema20_15m=101.0,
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

    def test_returns_none_trend_regime(self):
        """ADX above range_max → is_range False → None."""
        s = _make_meanrev_strategy()
        vwap = 30_000.0
        atr = 100.0
        result = s.on_bar(make_features(
            adx_1m=30.0,          # trend regime
            oracle_px=vwap - 2.0 * atr,
            vwap_1m=vwap,
            atr_1m=atr,
            l2_imbalance=0.2,
        ))
        assert result is None

    def test_returns_none_high_vol(self):
        """Realized vol proxy exceeds cap → None."""
        s = MeanReversionStrategy({"vol_cap_bps": 50.0})
        vwap = 30_000.0
        atr = 1_000.0   # atr/px*10000 = 1000/30000*10000 = 333 bps > 50 cap
        result = s.on_bar(make_features(
            adx_1m=15.0,
            oracle_px=vwap - 2.0 * atr,
            vwap_1m=vwap,
            atr_1m=atr,
            l2_imbalance=0.2,
        ))
        assert result is None

    def test_returns_none_within_band(self):
        """Price within VWAP ± z*ATR → no signal."""
        s = _make_meanrev_strategy()
        vwap = 30_000.0
        atr = 100.0
        result = s.on_bar(make_features(
            adx_1m=15.0,
            oracle_px=vwap,        # at VWAP
            vwap_1m=vwap,
            atr_1m=atr,
            l2_imbalance=0.2,
        ))
        assert result is None

    def test_returns_none_lockout(self):
        """Volatility lockout → None before regime check."""
        s = _make_meanrev_strategy()
        vwap = 30_000.0
        atr = 100.0
        result = s.on_bar(make_features(
            adx_1m=15.0,
            oracle_px=vwap - 2.0 * atr,
            vwap_1m=vwap,
            atr_1m=atr,
            l2_imbalance=0.2,
            spread_bps=50.0,      # triggers lockout
        ))
        assert result is None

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

    def test_none_insufficient_history(self):
        """Fewer than atr_window bars → None.

        The evaluation call itself appends to the history, so we prime with
        n=18 bars; after the evaluation call the deque holds 19 entries (< 20).
        """
        s = _make_breakout_strategy()
        _warmup_breakout(s, n=18, atr_val=2.0)  # 18 entries; +1 on eval call = 19 < 20
        result = s.on_bar(make_features(
            atr_5m=1.0,
            spread_bps=5.0,
            l2_imbalance=0.2,
        ))
        assert result is None

    def test_none_no_compression(self):
        """atr_5m equals rolling mean → ratio=1.0 > 0.7 → None."""
        s = _make_breakout_strategy()
        _warmup_breakout(s, n=20, atr_val=2.0)
        result = s.on_bar(make_features(
            atr_5m=2.0,           # same as mean → no compression
            spread_bps=5.0,
            l2_imbalance=0.2,
        ))
        assert result is None

    def test_none_wide_spread(self):
        """Spread above cap → None even with ATR compression."""
        s = _make_breakout_strategy()
        _warmup_breakout(s, n=20, atr_val=2.0)
        result = s.on_bar(make_features(
            atr_5m=1.0,
            spread_bps=20.0,      # above 15 cap
            l2_imbalance=0.2,
        ))
        assert result is None

    def test_long_on_positive_imbalance(self):
        """Positive imbalance after compression → LONG."""
        s = _make_breakout_strategy()
        _warmup_breakout(s, n=20, atr_val=2.0)
        result = s.on_bar(make_features(
            atr_5m=1.0,
            spread_bps=5.0,
            l2_imbalance=0.3,
        ))
        assert result is not None
        assert result.side == Side.LONG

    def test_short_on_negative_imbalance(self):
        """Negative imbalance after compression → SHORT."""
        s = _make_breakout_strategy()
        _warmup_breakout(s, n=20, atr_val=2.0)
        result = s.on_bar(make_features(
            atr_5m=1.0,
            spread_bps=5.0,
            l2_imbalance=-0.3,
        ))
        assert result is not None
        assert result.side == Side.SHORT

    def test_none_neutral_imbalance(self):
        """Imbalance within threshold → no directional conviction → None."""
        s = _make_breakout_strategy()
        _warmup_breakout(s, n=20, atr_val=2.0)
        result = s.on_bar(make_features(
            atr_5m=1.0,
            spread_bps=5.0,
            l2_imbalance=0.02,    # below threshold of 0.05
        ))
        assert result is None

    def test_none_on_lockout(self):
        """Volatility lockout triggers before ATR check → None."""
        s = _make_breakout_strategy()
        _warmup_breakout(s, n=20, atr_val=2.0)
        result = s.on_bar(make_features(
            atr_5m=1.0,
            spread_bps=50.0,      # triggers lockout (> 20 bps)
            l2_imbalance=0.3,
        ))
        assert result is None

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

    def test_writes_to_stream(self):
        """publish_signal writes correct fields to hl:signals:{symbol}."""
        redis_ops = make_redis_ops()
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

    def test_multiple_symbols_separate_streams(self):
        """Signals for different symbols go to separate streams."""
        redis_ops = make_redis_ops()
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
