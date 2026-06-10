"""Slice B — exit events in the HL terminal snapshot.

Covers the pure view projection (``event_log`` / ``chart_markers`` emit an exit row
+ marker per closed trade) and the ``scan_trade_logs`` exit-field projection that
feeds them. The executor-side write of exit_ts/exit_px/realized_r lives in
``test_hl_executor_lifecycle.py::TestExitFacts``; the end-to-end flow through
``build_snapshot`` lives in ``test_hl_dashboard_api.py``.
"""

from __future__ import annotations

import pytest

from dashboard_api.services.hl.fills import scan_trade_logs
from dashboard_api.services.hl.snapshot_views import chart_markers, event_log


def _ops():
    import fakeredis

    from config.schema import RedisConfig
    from redis_layer.client import RedisClient
    from redis_layer.operations import RedisOperations

    client = RedisClient(RedisConfig())
    client._client = fakeredis.FakeRedis(decode_responses=True)
    client._connected = True
    return RedisOperations(client)


def _system(warning: str | None = None) -> dict:
    return {"warning": warning, "automationStatus": "active"}


def _closed_trade(**over) -> dict:
    base = {
        "tradeId": "hl_BTC_1",
        "symbol": "BTC",
        "side": "long",
        "size": 0.01,
        "fillPrice": 50_000.0,
        "slippageBps": 1.0,
        "setupId": "s1",
        "confidence": 0.65,
        "timestamp": 1_710_000_000_000,
        "exitReason": "target_hit",
        "lifecycleState": "FULL_EXIT",
        "exitTs": 1_710_000_120_000,
        "exitPx": 50_300.0,
        "realizedR": 0.216,
        "flattenReason": None,
    }
    base.update(over)
    return base


# --- event_log ---------------------------------------------------------------


def test_event_log_emits_exit_event_for_closed_trade():
    events = event_log("BTC", {}, [_closed_trade()], _system(), [])
    exits = [e for e in events if e["kind"] == "exit"]
    assert len(exits) == 1
    ev = exits[0]
    assert ev["id"] == "exit-hl_BTC_1"
    assert ev["timestamp"] == 1_710_000_120_000
    assert ev["level"] == "success"
    assert ev["reasonCode"] == "exit.target_hit"
    assert ev["status"] == "FULL_EXIT"
    assert ev["title"] == "LONG take-profit"
    assert "+0.22R" in ev["detail"]
    assert "0.0100 @ 50300.00" in ev["detail"]


def test_event_log_emits_entry_and_exit_and_no_legacy_fill():
    kinds = [e["kind"] for e in event_log("BTC", {}, [_closed_trade()], _system(), [])]
    assert "entry" in kinds
    assert "exit" in kinds
    assert "fill" not in kinds  # the old kind is gone


def test_event_log_open_trade_has_entry_only():
    trade = _closed_trade(exitReason=None, lifecycleState="ACTIVE", exitTs=None, exitPx=None, realizedR=None)
    events = event_log("BTC", {}, [trade], _system(), [])
    assert [e["kind"] for e in events if e["kind"] in ("entry", "exit")] == ["entry"]


def test_event_log_unknown_exit_reason_omits_exit():
    events = event_log("BTC", {}, [_closed_trade(exitReason="wat")], _system(), [])
    assert all(e["kind"] != "exit" for e in events)


def test_exit_event_falls_back_to_fill_timestamp_when_exit_ts_missing():
    events = event_log("BTC", {}, [_closed_trade(exitTs=None)], _system(), [])
    ev = next(e for e in events if e["kind"] == "exit")
    assert ev["timestamp"] == 1_710_000_000_000


def test_exit_detail_includes_flatten_reason_and_negative_r():
    trade = _closed_trade(
        exitReason="flatten", realizedR=-1.0, exitPx=49_850.0, flattenReason="stop_verify_failed"
    )
    ev = next(e for e in event_log("BTC", {}, [trade], _system(), []) if e["kind"] == "exit")
    assert ev["level"] == "error"
    assert "-1.00R" in ev["detail"]
    assert "(stop_verify_failed)" in ev["detail"]


# --- chart_markers -----------------------------------------------------------


def test_chart_markers_includes_exit_marker():
    markers = chart_markers([_closed_trade()], [])
    exits = [m for m in markers if m["id"] == "exit-hl_BTC_1"]
    assert len(exits) == 1
    assert exits[0]["time"] == 1_710_000_120_000
    assert exits[0]["color"] == "#00c853"
    assert exits[0]["label"] == "take-profit"


def test_chart_markers_open_trade_has_no_exit_marker():
    trade = _closed_trade(exitReason=None, exitTs=None, exitPx=None)
    markers = chart_markers([trade], [])
    assert all(not m["id"].startswith("exit-") for m in markers)


# --- scan_trade_logs projection ---------------------------------------------


def test_scan_trade_logs_projects_exit_fields():
    ops = _ops()
    ops.hash_set(
        "hl:trade_log:hl_BTC_x",
        {
            "trade_id": "hl_BTC_x", "symbol": "BTC", "side": "LONG", "size": "0.01",
            "fill_px": "50000", "filled_ts": "1710000000.0",
            "exit_reason": "target_hit", "lifecycle_state": "FULL_EXIT",
            "exit_ts": "1710000120000", "exit_px": "50300", "realized_r": "0.2160",
            "flatten_reason": "",
        },
    )
    trades, _ = scan_trade_logs(ops, "BTC")
    trade = trades[0]
    assert trade["exitReason"] == "target_hit"
    assert trade["lifecycleState"] == "FULL_EXIT"
    assert trade["exitTs"] == 1_710_000_120_000
    assert trade["exitPx"] == pytest.approx(50_300.0)
    assert trade["realizedR"] == pytest.approx(0.216)
    assert trade["flattenReason"] is None


def test_scan_trade_logs_open_trade_exit_fields_are_none():
    ops = _ops()
    ops.hash_set(
        "hl:trade_log:hl_BTC_o",
        {
            "trade_id": "hl_BTC_o", "symbol": "BTC", "side": "LONG", "size": "0.01",
            "fill_px": "50000", "filled_ts": "1710000000.0",
        },
    )
    trades, _ = scan_trade_logs(ops, "BTC")
    trade = trades[0]
    assert trade["exitReason"] is None
    assert trade["exitTs"] is None
    assert trade["exitPx"] is None
    assert trade["realizedR"] is None
