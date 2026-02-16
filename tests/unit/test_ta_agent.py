"""Unit tests for Technical Analyst agent (SPEC-002): indicators, contrarian, signal builder."""

import pytest
import pandas as pd
import numpy as np

from agents.ta_indicators import (
    compute_rsi,
    compute_ema,
    compute_volume_profile,
    compute_all_indicators,
)
from agents.ta_contrarian import apply_contrarian_logic
from agents.ta_signal_builder import build_ta_signal
from contracts import CostModelOutput, StrategySignal
from config.schema import TAAgentConfig


# --- Fixtures ---


class _TAConfig:
    rsi_period = 14
    ema_fast_period = 9
    ema_slow_period = 21
    volume_lookback_bars = 20
    default_time_horizon_sec = 300
    default_order_intent = "MAKER_LIMIT"


@pytest.fixture
def ta_config():
    return _TAConfig()


@pytest.fixture
def sample_prices():
    """Enough points for RSI(14) and EMA(21)."""
    n = 50
    return pd.Series(np.linspace(90, 110, n) + np.sin(np.linspace(0, 4 * np.pi, n)) * 2)


@pytest.fixture
def sample_volumes():
    return pd.Series(np.random.uniform(1000, 5000, 30))


# --- RSI ---


class TestComputeRsi:
    def test_rsi_returns_float(self, sample_prices, ta_config):
        out = compute_rsi(sample_prices, ta_config.rsi_period)
        assert isinstance(out, float)
        assert 0 <= out <= 100

    def test_rsi_insufficient_data_returns_50(self, ta_config):
        short = pd.Series([1.0, 2.0])
        assert compute_rsi(short, ta_config.rsi_period) == 50.0

    def test_rsi_matches_talib_when_available(self, sample_prices, ta_config):
        """RSI computation matches TA-Lib reference when talib is installed."""
        try:
            import talib
        except ImportError:
            pytest.skip("TA-Lib not installed")
        out = compute_rsi(sample_prices, ta_config.rsi_period)
        arr = np.asarray(sample_prices, dtype=np.float64)
        ref = talib.RSI(arr, timeperiod=ta_config.rsi_period)
        ref_val = float(ref[-1])
        if not np.isnan(ref_val):
            assert abs(out - ref_val) < 0.01


# --- EMA ---


class TestComputeEma:
    def test_ema_returns_float(self, sample_prices, ta_config):
        out = compute_ema(sample_prices, ta_config.ema_fast_period)
        assert isinstance(out, float)
        assert out > 0

    def test_ema_insufficient_data_returns_last_price(self):
        short = pd.Series([100.0])
        assert compute_ema(short, 9) == 100.0


# --- Volume profile ---


class TestVolumeProfile:
    def test_volume_profile_keys(self, sample_volumes, ta_config):
        out = compute_volume_profile(sample_volumes, ta_config.volume_lookback_bars)
        assert "avg_volume" in out
        assert "total_volume" in out
        assert out["avg_volume"] >= 0
        assert out["total_volume"] >= 0

    def test_volume_profile_empty_returns_zero(self, ta_config):
        out = compute_volume_profile(pd.Series(dtype=float), ta_config.volume_lookback_bars)
        assert out["avg_volume"] == 0.0
        assert out["total_volume"] == 0.0


# --- compute_all_indicators ---


class TestComputeAllIndicators:
    def test_compute_all_returns_requested_indicators(self, sample_prices, sample_volumes, ta_config):
        out = compute_all_indicators(sample_prices, sample_volumes, ta_config, None)
        assert "rsi" in out or "_tags" in out
        assert "_tags" in out

    def test_fallback_indicators_only_rsi(self, sample_prices, ta_config):
        out = compute_all_indicators(sample_prices, None, ta_config, ["rsi"])
        assert "rsi" in out
        assert "_tags" in out
        assert "rsi" in out["_tags"]


# --- Contrarian ---


class TestContrarianLogic:
    def test_contrarian_disabled_returns_unchanged(self):
        prob, adj, tag = apply_contrarian_logic(0.6, 0.4, 0.05, False)
        assert prob == 0.6
        assert adj == 0.0
        assert tag is False

    def test_contrarian_divergence_triggers(self):
        """5% divergence triggers contrarian adjustment."""
        prob, adj, tag = apply_contrarian_logic(0.70, 0.50, 0.05, True)
        assert tag is True
        assert 0 <= prob <= 1
        assert adj != 0.0

    def test_no_divergence_below_threshold(self):
        prob, adj, tag = apply_contrarian_logic(0.52, 0.50, 0.05, True)
        assert tag is False
        assert prob == 0.52
        assert adj == 0.0


# --- Signal builder ---


class TestSignalContractCompliance:
    def test_signal_contract_compliance(self, sample_prices, ta_config):
        """All StrategySignal fields present and valid."""
        indicators = compute_all_indicators(sample_prices, None, ta_config, ["rsi", "ema_fast", "ema_slow"])
        cost = CostModelOutput(
            spread_bps=10.0, fee_bps=0.0, slippage_bps=5.0, impact_bps=2.0,
            gas_usd=0.01, gas_bps=1.0, expected_cost_bps=18.0,
        )
        signal = build_ta_signal(
            market_id="test_market",
            indicators=indicators,
            market_odds=0.55,
            probability=0.62,
            confidence=0.65,
            cost_output=cost,
            fill_prob=0.9,
            config=ta_config,
        )
        assert isinstance(signal, StrategySignal)
        assert signal.direction in ("YES", "NO")
        assert 0 <= signal.probability <= 1
        assert 0 <= signal.confidence <= 1
        assert signal.expected_cost_bps == 18.0
        assert signal.ev_after_costs_bps == signal.expected_edge_bps - signal.expected_cost_bps
        assert 0 <= signal.expected_fill_prob <= 1
        assert signal.time_horizon_sec == 300
        assert "ta_baseline" in signal.tags
        assert signal.setup_id == "ta_baseline"

    def test_signal_no_cost_output_uses_zero_cost(self, sample_prices, ta_config):
        indicators = compute_all_indicators(sample_prices, None, ta_config, ["rsi"])
        signal = build_ta_signal(
            market_id="m1",
            indicators=indicators,
            market_odds=0.5,
            probability=0.6,
            confidence=0.6,
            cost_output=None,
            fill_prob=1.0,
            config=ta_config,
        )
        assert signal.expected_cost_bps == 0.0
        assert signal.ev_after_costs_bps == signal.expected_edge_bps
