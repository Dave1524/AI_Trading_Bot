"""Unit tests for HL terminal snapshot view builders.

`current_position` shapes the executor's authoritative open-position record
(hl:executor:positions) into the wire view. It must return None when flat so the
dashboard never renders a phantom position derived from old trade-log fills.
"""

from __future__ import annotations

import pytest

from dashboard_api.services.hl.snapshot_views import current_position

_NOW_MS = 1_800_000_000_000


@pytest.mark.parametrize("record", [None, {}, {"side": "LONG"}, {"size": 0.1, "side": "LONG", "entry_px": 0.0}])
def test_current_position_none_when_flat_or_incomplete(record):
    assert current_position("BTC", 67_000.0, record, _NOW_MS) is None


def test_current_position_long():
    pos = current_position("ETH", 2100.0, {"side": "LONG", "size": 2.0, "entry_px": 2000.0}, _NOW_MS)
    assert pos is not None
    assert pos["side"] == "long"
    assert pos["entryPrice"] == 2000.0
    assert pos["markPrice"] == 2100.0
    assert pos["unrealizedPnlUsd"] == pytest.approx(200.0)
    assert pos["unrealizedPnlPct"] == pytest.approx(5.0)
    assert pos["source"] == "hl_executor_positions"
    assert pos["lastUpdated"] == _NOW_MS


def test_current_position_short_regression_phantom_bug_case():
    # The reported bug: SHORT entry 73,979, mark 67,717.5, size 0.0004 → ~+8.46% / ~+$2.50.
    pos = current_position("BTC", 67_717.5, {"side": "SHORT", "size": 0.0004, "entry_px": 73_979.0}, _NOW_MS)
    assert pos is not None
    assert pos["side"] == "short"
    assert pos["unrealizedPnlPct"] == pytest.approx(8.46, abs=0.01)
    assert pos["unrealizedPnlUsd"] == pytest.approx(2.50, abs=0.05)


def test_current_position_mark_falls_back_to_entry():
    pos = current_position("BTC", None, {"side": "LONG", "size": 1.0, "entry_px": 50_000.0}, _NOW_MS)
    assert pos is not None
    assert pos["markPrice"] == 50_000.0
    assert pos["unrealizedPnlUsd"] == pytest.approx(0.0)
    assert pos["unrealizedPnlPct"] == pytest.approx(0.0)
