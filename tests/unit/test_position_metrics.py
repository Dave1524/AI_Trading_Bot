"""Regression tests for position_metrics.managed_fields — TP ladder forwarding."""

from __future__ import annotations

import pytest

from dashboard_api.services.hl.position_metrics import managed_fields


def _call(record: dict, **overrides) -> dict:
    defaults = dict(direction=1, size=0.1, entry_price=1671.10, mark=1673.0,
                    unrealized_pnl_usd=50.0, setup_id=None, confidence=None)
    defaults.update(overrides)
    return managed_fields(record, **defaults)


def test_fix_managed_fields_includes_tp_ladder():
    record = {
        "stop_px": "1668.50",
        "target_px": "1674.60",
        "r_distance": "2.60",
        "tp_targets_px": [1672.80, 1674.60],
        "tp_fractions": [0.30, 0.30],
        "tranches_filled": 1,
        "runner_fraction": 0.4,
    }
    result = _call(record)
    assert result["tpTargetsPx"] == pytest.approx([1672.80, 1674.60])
    assert result["tpFractions"] == pytest.approx([0.30, 0.30])
    assert result["tranchesFilled"] == 1
    assert result["runnerFraction"] == pytest.approx(0.4)


def test_fix_managed_fields_runner_mode_target_px_zero():
    """When all tranches fire, target_px=0 → targetPx is None but ladder fields survive."""
    record = {
        "stop_px": "1672.80",
        "target_px": "0.0",
        "r_distance": "2.60",
        "tp_targets_px": [1672.80, 1674.60],
        "tp_fractions": [0.30, 0.30],
        "tranches_filled": 2,
        "runner_fraction": 0.4,
    }
    result = _call(record)
    assert result["targetPx"] is None
    assert result["tpTargetsPx"] == pytest.approx([1672.80, 1674.60])
    assert result["tranchesFilled"] == 2
    assert result["runnerFraction"] == pytest.approx(0.4)
