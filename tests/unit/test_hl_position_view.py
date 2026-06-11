"""Slice A read-path: ``current_position`` reads the managed record + derives display.

The executor now publishes the full managed per-position record (stop/target/
r_distance/lifecycle/opened_at/peak/trade_id/atr/mae_r/mfe_r/regime/time_stop). The
view builder READS those and derives only display distances (it never recomputes the
engine's decisions). A legacy/flat record without the new keys must still validate.
"""

from __future__ import annotations

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "src"))

from config.schema import RedisConfig
from dashboard_api.services.hl import positions
from dashboard_api.services.hl.snapshot_views import current_position
from redis_layer.client import RedisClient
from redis_layer.keys import hl_executor_positions, hl_trade_log
from redis_layer.operations import RedisOperations

_NOW_MS = 1_800_000_000_000

_MANAGED_RECORD = {
    "side": "LONG",
    "size": 0.5,
    "entry_px": 50_000.0,
    "stop_px": 49_750.0,
    "target_px": 50_500.0,
    "r_distance": 250.0,
    "lifecycle": "TRAILING",
    "opened_at_ms": 1_700_000_000_000,
    "peak_mark_px": 50_400.0,
    "trade_id": "hl_BTC_1",
    "atr_at_entry": 100.0,
    "mae_r": -0.4,
    "mfe_r": 0.8,
    "regime_at_entry": "trending_up",
    "time_stop_sec": 3600.0,
}


def _long(**overrides):
    rec = {**_MANAGED_RECORD, **overrides}
    return current_position("BTC", 50_200.0, rec, _NOW_MS, setup_id="s1", confidence=0.77)


def test_reads_published_managed_fields():
    pos = _long()
    assert pos is not None
    assert pos["stopPx"] == 49_750.0
    assert pos["targetPx"] == 50_500.0
    assert pos["rDistance"] == 250.0
    assert pos["lifecycle"] == "TRAILING"
    assert pos["openedAtMs"] == 1_700_000_000_000
    assert pos["peakMarkPx"] == 50_400.0
    assert pos["tradeId"] == "hl_BTC_1"
    assert pos["atrAtEntry"] == 100.0
    assert pos["maeR"] == -0.4
    assert pos["mfeR"] == 0.8
    assert pos["regimeAtEntry"] == "trending_up"
    assert pos["timeStopSec"] == 3600.0


def test_joins_setup_and_confidence():
    pos = _long()
    assert pos["setupId"] == "s1"
    assert pos["confidence"] == 0.77


def test_derives_r_frame_long():
    pos = _long()
    # unrealized = (50200-50000)*0.5 = 100; initialRisk = 250*0.5 = 125; R = 0.8
    assert pos["initialRiskUsd"] == pytest.approx(125.0)
    assert pos["rMultiple"] == pytest.approx(0.8)
    # stop is -1R below entry; target is +2R above entry
    assert pos["stopDistanceR"] == pytest.approx(-1.0)
    assert pos["targetDistanceR"] == pytest.approx(2.0)
    # distance-to-level as % of mark: stop below (negative), target above (positive)
    assert pos["stopDistancePct"] == pytest.approx((49_750.0 - 50_200.0) / 50_200.0 * 100)
    assert pos["targetDistancePct"] == pytest.approx((50_500.0 - 50_200.0) / 50_200.0 * 100)
    assert pos["trailActive"] is True
    assert pos["liqPx"] is None


def test_derives_r_frame_short_side_aware():
    rec = {
        **_MANAGED_RECORD,
        "side": "SHORT",
        "entry_px": 50_000.0,
        "stop_px": 50_250.0,  # stop ABOVE entry for a short
        "target_px": 49_000.0,  # target BELOW entry
        "r_distance": 250.0,
    }
    pos = current_position("BTC", 49_800.0, rec, _NOW_MS)
    assert pos is not None
    assert pos["side"] == "short"
    # stop still -1R (risk), target still positive (reward) — side-aware
    assert pos["stopDistanceR"] == pytest.approx(-1.0)
    assert pos["targetDistanceR"] == pytest.approx(4.0)  # (49000-50000)/250 * -1
    # stop is above mark for a short → downside room is negative in the PnL frame
    assert pos["stopDistancePct"] < 0
    assert pos["targetDistancePct"] > 0
    assert pos["trailActive"] is True


def test_legacy_record_without_managed_keys_still_valid():
    pos = current_position("ETH", 2_100.0, {"side": "LONG", "size": 2.0, "entry_px": 2_000.0}, _NOW_MS)
    assert pos is not None
    assert pos["entryPrice"] == 2_000.0
    assert pos["unrealizedPnlUsd"] == pytest.approx(200.0)
    # New fields present but null — never crashes a legacy snapshot.
    for key in ("stopPx", "targetPx", "rDistance", "lifecycle", "rMultiple",
                "initialRiskUsd", "stopDistanceR", "setupId", "confidence"):
        assert pos[key] is None
    assert pos["trailActive"] is False
    assert pos["liqPx"] is None


def test_zero_target_renders_no_target():
    pos = _long(target_px=0.0)
    assert pos["targetPx"] is None
    assert pos["targetDistancePct"] is None
    assert pos["targetDistanceR"] is None


def test_zero_r_distance_guards_division():
    pos = _long(r_distance=0.0)
    assert pos["initialRiskUsd"] is None
    assert pos["rMultiple"] is None
    assert pos["stopDistanceR"] is None
    assert pos["targetDistanceR"] is None


def _redis():
    import fakeredis

    server = fakeredis.FakeServer()
    client = RedisClient(RedisConfig())
    client._client = fakeredis.FakeRedis(server=server, decode_responses=True)
    client._connected = True
    return RedisOperations(client)


def test_load_position_meta_joins_trade_log():
    ops = _redis()
    ops.string_set(hl_executor_positions(), json.dumps({"BTC": {"trade_id": "hl_BTC_1"}}))
    ops.hash_set(hl_trade_log("hl_BTC_1"), {"setup_id": "hl_mean_reversion", "confidence": "0.61"})
    meta = positions.load_position_meta(ops, {"trade_id": "hl_BTC_1"})
    assert meta["setupId"] == "hl_mean_reversion"
    assert meta["confidence"] == pytest.approx(0.61)


def test_load_position_meta_empty_without_trade_id():
    assert positions.load_position_meta(_redis(), {"side": "LONG"}) == {}
    assert positions.load_position_meta(None, {"trade_id": "x"}) == {}
