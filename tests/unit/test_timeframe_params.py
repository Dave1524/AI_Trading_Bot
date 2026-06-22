"""Unit tests for the timeframe-aware parameter resolver.

Pure resolver — no I/O. The live 1m path must be a pure no-op fallback; an
interval override merges over the base config for the matching setup only.
"""

from __future__ import annotations

from strategy.timeframe_params import resolve_timeframe_params

_SETUP = "hl_abrupte_ontsnapping"
_OVERLAY = {
    "1d": {_SETUP: {"rel_volume_min": 2.2}},
    "1h": {_SETUP: {"rel_volume_min": 2.0}},
}


def _cfg(**overrides):
    base = {"rel_volume_min": 1.8, "timeframe_params": _OVERLAY}
    base.update(overrides)
    return base


def test_1m_interval_is_no_op():
    cfg = _cfg(bar_interval="1m")
    assert resolve_timeframe_params(cfg, _SETUP) is cfg


def test_absent_interval_is_no_op():
    cfg = _cfg()  # no bar_interval key
    assert resolve_timeframe_params(cfg, _SETUP) is cfg


def test_1d_override_applies_for_setup():
    cfg = _cfg(bar_interval="1d")
    resolved = resolve_timeframe_params(cfg, _SETUP)
    assert resolved["rel_volume_min"] == 2.2
    # base config is not mutated
    assert cfg["rel_volume_min"] == 1.8


def test_missing_interval_entry_falls_back():
    cfg = _cfg(bar_interval="4h")  # no 4h entry in the overlay
    assert resolve_timeframe_params(cfg, _SETUP) is cfg


def test_missing_setup_entry_falls_back():
    cfg = _cfg(bar_interval="1d")
    # a setup with no override entry at 1d → base config verbatim
    assert resolve_timeframe_params(cfg, "hl_v_reversal") is cfg


def test_malformed_overlay_fails_open():
    cfg = {"rel_volume_min": 1.8, "bar_interval": "1d", "timeframe_params": "nope"}
    assert resolve_timeframe_params(cfg, _SETUP) is cfg


def test_no_overlay_key_fails_open():
    cfg = {"rel_volume_min": 1.8, "bar_interval": "1d"}
    assert resolve_timeframe_params(cfg, _SETUP) is cfg
