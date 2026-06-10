"""Unit tests for the pure volatile-regime gate module.

``src/risk/hl_volatile_gate.py`` is pure — no Redis, no agent state, no I/O.
It exposes two free functions:
  - volatile_regime_reason   → hard-veto reason string or None
  - volatile_regime_size_factor → size multiplier (reduce mode) or None

Both must fail-open on missing/garbage regime data and on mode=off.
"""

from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "src"))

from risk.hl_volatile_gate import volatile_regime_reason, volatile_regime_size_factor

_VOLATILE = {"regime": "VOLATILE", "adx": 15.0, "atr_pct": 0.025, "atr_percentile": 85}
_TRENDING = {"regime": "TRENDING", "adx": 35.0, "atr_pct": 0.010, "atr_percentile": 40}
_RANGE = {"regime": "RANGE", "adx": 18.0, "atr_pct": 0.008, "atr_percentile": 30}

_VETO = {"volatile_regime_mode": "veto"}
_REDUCE = {"volatile_regime_mode": "reduce", "volatile_size_mult": 0.5}
_OFF = {"volatile_regime_mode": "off"}


class TestVolatileRegimeReason:
    def test_volatile_veto_mode_returns_reason(self):
        assert volatile_regime_reason(_VOLATILE, _VETO) == "volatile_regime_veto"

    @pytest.mark.parametrize("regime", [_TRENDING, _RANGE])
    def test_non_volatile_regime_returns_none(self, regime):
        assert volatile_regime_reason(regime, _VETO) is None

    @pytest.mark.parametrize(
        "regime_json",
        [
            None,
            {},
            {"regime": None},
            "not-a-dict",
            42,
            [],
        ],
    )
    def test_missing_or_garbage_regime_returns_none(self, regime_json):
        assert volatile_regime_reason(regime_json, _VETO) is None

    def test_mode_off_returns_none_even_for_volatile(self):
        assert volatile_regime_reason(_VOLATILE, _OFF) is None

    def test_mode_absent_defaults_to_off(self):
        assert volatile_regime_reason(_VOLATILE, {}) is None

    def test_reduce_mode_returns_none_from_reason(self):
        # reduce has no hard veto — reason is None; size factor is the signal.
        assert volatile_regime_reason(_VOLATILE, _REDUCE) is None


class TestVolatileRegimeSizeFactor:
    def test_reduce_mode_volatile_returns_configured_factor(self):
        assert volatile_regime_size_factor(_VOLATILE, _REDUCE) == pytest.approx(0.5)

    def test_reduce_mode_custom_mult(self):
        cfg = {"volatile_regime_mode": "reduce", "volatile_size_mult": 0.3}
        assert volatile_regime_size_factor(_VOLATILE, cfg) == pytest.approx(0.3)

    def test_reduce_mode_default_mult_is_half(self):
        # volatile_size_mult absent → falls back to 0.5.
        cfg = {"volatile_regime_mode": "reduce"}
        assert volatile_regime_size_factor(_VOLATILE, cfg) == pytest.approx(0.5)

    @pytest.mark.parametrize("regime", [_TRENDING, _RANGE])
    def test_non_volatile_returns_none_in_reduce_mode(self, regime):
        assert volatile_regime_size_factor(regime, _REDUCE) is None

    def test_veto_mode_returns_none_from_factor(self):
        # veto uses the reason function, not size factor.
        assert volatile_regime_size_factor(_VOLATILE, _VETO) is None

    def test_off_mode_returns_none_from_factor(self):
        assert volatile_regime_size_factor(_VOLATILE, _OFF) is None

    @pytest.mark.parametrize(
        "regime_json",
        [None, {}, {"regime": None}, "bad"],
    )
    def test_missing_regime_returns_none_from_factor(self, regime_json):
        assert volatile_regime_size_factor(regime_json, _REDUCE) is None
