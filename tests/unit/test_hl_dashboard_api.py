"""Unit tests for Hyperliquid dashboard routes.

Tests inject fakes via FastAPI's `app.dependency_overrides` rather than patching
module-internal helpers; the autouse fixture clears overrides between tests.
"""

from __future__ import annotations

import json
import time
from typing import Any

import pytest
from fastapi.testclient import TestClient

from dashboard_api.deps import (
    get_clock_ms,
    get_hl_remote_info,
    get_hl_symbol_source,
    get_redis_ops,
)
from dashboard_api.main import app
from redis_layer.operations import RedisOperations


class _FakeHLRemoteInfo:
    """Test double for HLRemoteInfo; returns canned values or `None`/`[]` by default."""

    def __init__(
        self,
        *,
        order_book: dict[str, Any] | None = None,
        mid: float | None = None,
        candles: list[dict[str, Any]] | None = None,
    ) -> None:
        self._order_book = order_book
        self._mid = mid
        self._candles = candles

    def fetch_order_book(self, symbol: str) -> dict[str, Any] | None:
        return self._order_book

    def fetch_mid(self, symbol: str) -> float | None:
        return self._mid

    def fetch_candles(self, symbol: str, timeframe: str, limit: int) -> list[dict[str, Any]]:
        return list(self._candles) if self._candles is not None else []


def _override(
    *,
    ops: RedisOperations | None = None,
    symbols: list[str] | None = None,
    remote: _FakeHLRemoteInfo | None = None,
    now_ms: int | None = None,
) -> None:
    if ops is not None:
        app.dependency_overrides[get_redis_ops] = lambda: ops
    if symbols is not None:
        app.dependency_overrides[get_hl_symbol_source] = lambda: symbols
    if remote is not None:
        app.dependency_overrides[get_hl_remote_info] = lambda: remote
    if now_ms is not None:
        app.dependency_overrides[get_clock_ms] = lambda: now_ms


@pytest.fixture(autouse=True)
def _clear_overrides():
    yield
    app.dependency_overrides.clear()


def _seed_hl_data(ops: RedisOperations) -> None:
    ops.string_set(
        "hl:features:BTC:latest",
        json.dumps(
            {
                "symbol": "BTC",
                "mark_px": 65250.0,
                "open_interest": 1200.0,
                "funding_rate": 0.00012,
                "spread_bps": 2.8,
                "l2_imbalance": 0.24,
                "vwap_1m": 65190.0,
                "ema20_1m": 65180.0,
                "ema21_1m": 65170.0,
                "updated_ts_ms": int(time.time() * 1000),
            }
        ),
    )
    ops.stream_add(
        "hl:stream:BTC:l2book",
        {
            "exchange_ts": "1710000000100",
            "bids": json.dumps([[65249.5, 1.2], [65249.0, 2.0]]),
            "asks": json.dumps([[65250.5, 1.0], [65251.0, 1.7]]),
        },
    )
    ops.stream_add(
        "hl:stream:BTC:trade",
        {
            "exchange_ts": "1710000000200",
            "trade_id": "t-1",
            "price": "65250.5",
            "qty": "0.25",
            "side": "BUY",
        },
    )
    ops.sorted_set_add(
        "hl:closed_candles:BTC:5m",
        {
            json.dumps({"time": 1710000000000, "open": 65100.0, "high": 65300.0, "low": 65050.0, "close": 65250.0, "volume": 128.4}): 1710000000000.0,
        },
    )
    ops.sorted_set_add(
        "hl:closed_candles:BTC:1m",
        {
            json.dumps({"time": 1710000300000, "open": 65200.0, "high": 65280.0, "low": 65190.0, "close": 65250.0, "volume": 18.4}): 1710000300000.0,
        },
    )
    sig_ts = int(time.time() * 1000)
    ops.stream_add(
        "hl:signals:BTC",
        {
            "exchange_ts": str(sig_ts),
            "setup_id": "hl_trend_continuation",
            "side": "BUY",
            "confidence": "0.77",
            "symbol": "BTC",
        },
    )
    ops.hash_set(
        "hl:trade_log:hl_BTC_1",
        {
            "trade_id": "hl_BTC_1",
            "symbol": "BTC",
            "side": "BUY",
            "size": "0.1",
            "fill_px": "65200",
            "slippage_bps": "3.1",
            "setup_id": "hl_trend_continuation",
            "confidence": "0.77",
            "exchange_ts": "1710000000000",
            "filled_ts": "1710000001.0",
            "capital_usd": "10000",
        },
    )
    ops.hash_set(
        "hl:monitoring:metrics",
        {
            "signals_total": "4",
            "fills_total": "1",
            "rejects_total": "0",
        },
    )
    # Distinct from the trade-log fill_px (65200) so tests prove the position is
    # sourced from authoritative executor state, not the trade log.
    ops.string_set(
        "hl:executor:positions",
        json.dumps({"BTC": {"side": "LONG", "size": 0.1, "entry_px": 64000.0}}),
    )
    ops.string_set("system:data_stale", "0")
    ops.string_set("hl:kill_switch", "0")


def test_hl_bootstrap_normalizes_snapshot(redis_ops):
    _seed_hl_data(redis_ops)
    _override(ops=redis_ops, symbols=["BTC", "ETH"], remote=_FakeHLRemoteInfo())

    client = TestClient(app)
    response = client.get("/api/hl/bootstrap?symbol=BTC")

    assert response.status_code == 200
    data = response.json()
    assert data["symbol"] == "BTC"
    assert data["topBar"]["price"] == 65250.0
    assert data["orderBook"]["bids"][0]["price"] == 65249.5
    assert data["signals"]["setupId"] == "hl_trend_continuation"
    assert data["position"]["side"] == "long"
    assert data["position"]["entryPrice"] == 64000.0  # from hl:executor:positions, not trade log
    assert data["position"]["source"] == "hl_executor_positions"
    assert data["systemStatus"]["automationStatus"] == "active"


def test_hl_bootstrap_signal_carries_entry_conditions(redis_ops):
    """M2.3: per-condition {name,computed,target,met} on hl:signals surfaces as
    signals.entryConditions through build_snapshot (shared by /hl/bootstrap + SSE)."""
    _seed_hl_data(redis_ops)
    redis_ops.stream_add(
        "hl:signals:BTC",
        {
            "exchange_ts": str(int(time.time() * 1000)),
            "setup_id": "hl_trend_continuation",
            "side": "BUY",
            "confidence": "0.77",
            "symbol": "BTC",
            "entry_conditions": json.dumps(
                [
                    {"name": "is_trend", "computed": 30.0, "target": 25.0, "met": True},
                    {"name": "l2_imbalance", "computed": 0.3, "target": 0.1, "met": True},
                ]
            ),
        },
    )
    _override(ops=redis_ops, symbols=["BTC", "ETH"], remote=_FakeHLRemoteInfo())

    data = TestClient(app).get("/api/hl/bootstrap?symbol=BTC").json()
    conds = data["signals"]["entryConditions"]
    assert conds is not None
    by_name = {c["name"]: c for c in conds}
    assert by_name["is_trend"] == {"name": "is_trend", "computed": 30.0, "target": 25.0, "met": True}
    assert by_name["l2_imbalance"]["met"] is True


def test_hl_bootstrap_signal_entry_conditions_absent_is_none(redis_ops):
    """A signal stream entry without the field → entryConditions is None (back-compat)."""
    _seed_hl_data(redis_ops)  # seeds a signal WITHOUT entry_conditions
    _override(ops=redis_ops, symbols=["BTC", "ETH"], remote=_FakeHLRemoteInfo())

    data = TestClient(app).get("/api/hl/bootstrap?symbol=BTC").json()
    assert data["signals"]["entryConditions"] is None


def test_hl_bootstrap_signal_entry_conditions_malformed_is_empty(redis_ops):
    """Malformed entry_conditions JSON degrades to [] (fail-safe), never 500s."""
    _seed_hl_data(redis_ops)
    redis_ops.stream_add(
        "hl:signals:BTC",
        {
            "exchange_ts": str(int(time.time() * 1000)),
            "setup_id": "hl_trend_continuation",
            "side": "BUY",
            "confidence": "0.77",
            "symbol": "BTC",
            "entry_conditions": "{not valid json",
        },
    )
    _override(ops=redis_ops, symbols=["BTC", "ETH"], remote=_FakeHLRemoteInfo())

    response = TestClient(app).get("/api/hl/bootstrap?symbol=BTC")
    assert response.status_code == 200
    assert response.json()["signals"]["entryConditions"] == []


def test_hl_bootstrap_event_log_includes_exit_event_and_marker(redis_ops):
    """A closed trade surfaces as an exit row + chart marker through build_snapshot
    (shared by /hl/bootstrap and the /hl/stream SSE) — the original report was a
    +0.216R take-profit that never appeared in the event log."""
    _seed_hl_data(redis_ops)
    redis_ops.hash_set(
        "hl:trade_log:hl_BTC_closed",
        {
            "trade_id": "hl_BTC_closed", "symbol": "BTC", "side": "BUY", "size": "0.1",
            "fill_px": "65200", "filled_ts": "1710000050.0",
            "exit_reason": "target_hit", "lifecycle_state": "FULL_EXIT",
            "exit_ts": "1710000120000", "exit_px": "65450", "realized_r": "0.2160",
        },
    )
    _override(ops=redis_ops, symbols=["BTC", "ETH"], remote=_FakeHLRemoteInfo())

    client = TestClient(app)
    data = client.get("/api/hl/bootstrap?symbol=BTC").json()

    exits = [e for e in data["eventLog"] if e["kind"] == "exit"]
    assert any(e["reasonCode"] == "exit.target_hit" for e in exits)
    exit_event = next(e for e in exits if e["id"] == "exit-hl_BTC_closed")
    assert exit_event["level"] == "success"
    assert "+0.22R" in exit_event["detail"]
    assert any(m["id"] == "exit-hl_BTC_closed" for m in data["chartMarkers"])


def test_hl_bootstrap_position_carries_managed_read_path(redis_ops):
    """Slice A: the executor's managed per-position record + trade-log JOIN reach the
    position view through build_snapshot (shared by /hl/bootstrap and /hl/stream SSE)."""
    _seed_hl_data(redis_ops)
    # Managed record: stop 64,800 below entry 65,000 (r_distance 200), TP 65,600, TRAILING,
    # joined to hl_BTC_1 (setup hl_trend_continuation, confidence 0.77).
    redis_ops.string_set(
        "hl:executor:positions",
        json.dumps(
            {
                "BTC": {
                    "side": "LONG", "size": 0.5, "entry_px": 65_000.0, "stop_px": 64_800.0,
                    "target_px": 65_600.0, "r_distance": 200.0, "lifecycle": "TRAILING",
                    "opened_at_ms": 1_710_000_001_000, "peak_mark_px": 65_300.0,
                    "trade_id": "hl_BTC_1", "atr_at_entry": 90.0, "mae_r": -0.25,
                    "mfe_r": 1.4, "regime_at_entry": "trending_up", "time_stop_sec": 3600.0,
                }
            }
        ),
    )
    _override(ops=redis_ops, symbols=["BTC", "ETH"], remote=_FakeHLRemoteInfo())

    data = TestClient(app).get("/api/hl/bootstrap?symbol=BTC").json()
    pos = data["position"]
    assert pos["stopPx"] == 64_800.0
    assert pos["targetPx"] == 65_600.0
    assert pos["rDistance"] == 200.0
    assert pos["lifecycle"] == "TRAILING"
    assert pos["trailActive"] is True
    assert pos["regimeAtEntry"] == "trending_up"
    assert pos["stopDistanceR"] == pytest.approx(-1.0)
    assert pos["liqPx"] is None
    # JOIN via trade_id → trade-log hash.
    assert pos["setupId"] == "hl_trend_continuation"
    assert pos["confidence"] == pytest.approx(0.77)


def test_hl_market_candles_returns_filtered_timeframe(redis_ops):
    _seed_hl_data(redis_ops)
    _override(ops=redis_ops, symbols=["BTC", "ETH"], remote=_FakeHLRemoteInfo(candles=[]))

    client = TestClient(app)
    response = client.get("/api/hl/market/BTC/candles?timeframe=5m")

    assert response.status_code == 200
    data = response.json()
    assert data["timeframe"] == "5m"
    assert data["count"] == 1
    assert data["candles"][0]["close"] == 65250.0


def test_hl_market_candles_accepts_deep_history_limit(redis_ops):
    """Zoom-out depth: limit up to 5000 bars is accepted; beyond is rejected."""
    _seed_hl_data(redis_ops)
    _override(ops=redis_ops, symbols=["BTC", "ETH"], remote=_FakeHLRemoteInfo(candles=[]))

    client = TestClient(app)
    assert client.get("/api/hl/market/BTC/candles?timeframe=1h&limit=5000").status_code == 200
    assert client.get("/api/hl/market/BTC/candles?timeframe=1h&limit=5001").status_code == 422


def test_hl_market_candles_merges_remote_history_under_local_bars(redis_ops):
    """Shallow sorted set (1 bar) + REST history → merged, ascending, local freshest."""
    _seed_hl_data(redis_ops)
    remote = _FakeHLRemoteInfo(
        candles=[
            {
                "time": 1710000600000,
                "open": 65240.0,
                "high": 65350.0,
                "low": 65210.0,
                "close": 65310.0,
                "volume": 42.0,
            },
            {
                "time": 1710000900000,
                "open": 65310.0,
                "high": 65390.0,
                "low": 65280.0,
                "close": 65360.0,
                "volume": 28.0,
            },
        ],
    )
    _override(ops=redis_ops, symbols=["BTC", "ETH"], remote=remote)

    client = TestClient(app)
    response = client.get("/api/hl/market/BTC/candles?timeframe=1m")

    assert response.status_code == 200
    data = response.json()
    assert data["timeframe"] == "1m"
    # seeded local bar (ts 1710000300000) + 2 REST history bars, ascending
    assert data["count"] == 3
    times = [c["time"] for c in data["candles"]]
    assert times == sorted(times)
    assert data["candles"][-1]["close"] == 65360.0


def test_hl_market_candles_local_bar_wins_timestamp_conflict(redis_ops):
    """The sorted-set bar is fresher than REST for the same timestamp — it wins."""
    _seed_hl_data(redis_ops)
    remote = _FakeHLRemoteInfo(
        candles=[
            {
                # same ts as the seeded local 1m bar, stale close
                "time": 1710000300000,
                "open": 65200.0,
                "high": 65280.0,
                "low": 65190.0,
                "close": 60000.0,
                "volume": 1.0,
            },
        ],
    )
    _override(ops=redis_ops, symbols=["BTC", "ETH"], remote=remote)

    client = TestClient(app)
    response = client.get("/api/hl/market/BTC/candles?timeframe=1m")

    assert response.status_code == 200
    data = response.json()
    assert data["count"] == 1
    assert data["candles"][0]["close"] == 65250.0  # local value, not REST's 60000


def test_fix_5m_candle_route_serves_live_in_progress_bar(redis_ops):
    """End-to-end: the forming 5m bar reaches the candle route, beating stale REST.

    Regression for the chart-lags-mark bug. Drive the real OnlineFeatureEngine
    with 1m bars inside a single 5m bucket (no boundary crossing), then hit the
    route the chart polls. The returned 5m bar must reflect the latest 1m close
    (the live forming bar), not a stale closed REST bar at the same timestamp.
    """
    from features.online import OnlineFeatureEngine
    from tests.unit._helpers.hl_factories import make_candle

    engine = OnlineFeatureEngine(redis_ops)
    # 5m bucket 0 spans [0, 300_000); none of these cross the boundary
    engine.on_event(make_candle("BTC", ts_ms=0, close=100.0))
    engine.on_event(make_candle("BTC", ts_ms=60_000, close=110.0))
    engine.on_event(make_candle("BTC", ts_ms=120_000, close=130.0))

    # Stale REST history for the SAME bucket ts — the live local bar must win.
    remote = _FakeHLRemoteInfo(candles=[
        {"time": 0, "open": 100.0, "high": 101.0, "low": 99.0, "close": 99.0, "volume": 1.0},
    ])
    _override(ops=redis_ops, symbols=["BTC", "ETH"], remote=remote)

    client = TestClient(app)
    response = client.get("/api/hl/market/BTC/candles?timeframe=5m")

    assert response.status_code == 200
    data = response.json()
    assert data["timeframe"] == "5m"
    last = data["candles"][-1]
    assert last["time"] == 0, "forming 5m bar sits at the bucket-start ts"
    assert last["close"] == 130.0, "route serves the LIVE 5m close, not the stale REST bar"


def test_hl_status_returns_200(redis_ops):
    """Regression: GET /hl/status must return 200 with automationStatus field."""
    _seed_hl_data(redis_ops)
    _override(ops=redis_ops, symbols=["BTC", "ETH"])

    client = TestClient(app)
    response = client.get("/api/hl/status")

    assert response.status_code == 200, f"Expected 200, got {response.status_code}: {response.text}"
    data = response.json()
    assert "automationStatus" in data, f"Missing 'automationStatus' in response: {data}"


def test_hl_status_active_when_poly_stale_but_features_fresh(redis_ops):
    """HL terminal must not show halted solely from Polymarket system:data_stale."""
    _seed_hl_data(redis_ops)
    redis_ops.string_set("system:data_stale", "1")
    _override(ops=redis_ops, symbols=["BTC", "ETH"])

    client = TestClient(app)
    response = client.get("/api/hl/status")

    assert response.status_code == 200
    data = response.json()
    assert data["automationStatus"] == "active"
    assert data["polyDataStale"] is True
    assert data["hlFeedStale"] is False


def test_fix_trading_halted_data_stale_hl_features_aged_out(redis_ops):
    """Stale hl:features updated_ts_ms must halt HL status even if poly key is fresh."""
    frozen_ms = 1_800_000_000_000
    old_ms = frozen_ms - 200_000
    redis_ops.string_set(
        "hl:features:BTC:latest",
        json.dumps({"symbol": "BTC", "mark_px": 100.0, "updated_ts_ms": old_ms}),
    )
    redis_ops.string_set("system:data_stale", "0")
    redis_ops.string_set("hl:kill_switch", "0")
    _override(ops=redis_ops, symbols=["BTC", "ETH"], now_ms=frozen_ms)

    client = TestClient(app)
    response = client.get("/api/hl/status")

    assert response.status_code == 200
    data = response.json()
    assert data["automationStatus"] == "halted"
    assert data["hlFeedStale"] is True
    assert data["polyDataStale"] is False


def test_hl_meta_returns_symbols():
    """Regression: GET /hl/meta must return 200 with symbols, timeframes fields."""
    _override(symbols=["BTC", "ETH"])

    client = TestClient(app)
    response = client.get("/api/hl/meta")

    assert response.status_code == 200, f"Expected 200, got {response.status_code}: {response.text}"
    data = response.json()
    assert "symbols" in data, f"Missing 'symbols' in response: {data}"
    assert "BTC" in data["symbols"]
    assert "timeframes" in data


def test_hl_fills_includes_redis_when_db_unavailable(redis_ops, monkeypatch):
    """Paper fills live in Redis hl:trade_log:* when the API process has no local SQLite DB."""
    redis_ops.hash_set(
        "hl:trade_log:hl_ETH_9",
        {
            "trade_id": "hl_ETH_9",
            "symbol": "ETH",
            "side": "LONG",
            "size": "0.02",
            "fill_px": "2100.0",
            "slippage_bps": "1.5",
            "setup_id": "hl_mean_reversion",
            "confidence": "0.66",
            "exchange_ts": "1710000000000",
            "filled_ts": "1710000001.0",
            "capital_usd": "10000",
        },
    )
    monkeypatch.setattr("dashboard_api.services.hl.fills.get_hl_db", lambda: None)
    _override(ops=redis_ops)

    client = TestClient(app)
    response = client.get("/api/hl/fills?limit=10")

    assert response.status_code == 200
    rows = response.json()
    assert len(rows) == 1
    assert rows[0]["trade_id"] == "hl_ETH_9"
    assert rows[0]["symbol"] == "ETH"


def test_fix_hl_terminal_halted_stale_signals_cb_detail_in_warning(redis_ops):
    """Kill reason stays generic in Redis; bootstrap warning should include CB trip_reason for operators."""
    now_ms = int(time.time() * 1000)
    redis_ops.string_set(
        "hl:features:BTC:latest",
        json.dumps({"symbol": "BTC", "mark_px": 65000.0, "updated_ts_ms": now_ms}),
    )
    redis_ops.stream_add(
        "hl:signals:BTC",
        {
            "exchange_ts": str(now_ms),
            "setup_id": "hl_mean_reversion",
            "side": "BUY",
            "confidence": "0.65",
            "symbol": "BTC",
        },
    )
    redis_ops.string_set("hl:kill_switch", "1")
    redis_ops.string_set("hl:kill_switch:reason", "circuit_breaker_tripped")
    redis_ops.hash_set(
        "hl:circuit_breaker:state",
        {
            "tripped_at": str(time.time()),
            "trip_reason": "consecutive_rejects",
            "consecutive_rejects": "5",
            "slippage_history": "[]",
            "ws_disconnect_times": "[]",
        },
    )
    redis_ops.string_set("system:data_stale", "0")
    _override(ops=redis_ops, symbols=["BTC", "ETH"], remote=_FakeHLRemoteInfo())

    client = TestClient(app)
    response = client.get("/api/hl/bootstrap?symbol=BTC")

    assert response.status_code == 200
    warning = response.json()["systemStatus"]["warning"]
    assert warning is not None
    assert "consecutive_rejects" in warning
    assert "circuit_breaker_tripped" in warning


def test_hl_bootstrap_terminal_hint_fills_on_other_symbol(redis_ops):
    """Viewing BTC with fills only on ETH should surface a terminal hint (no second SCAN)."""
    now_ms = int(time.time() * 1000)
    redis_ops.string_set(
        "hl:features:BTC:latest",
        json.dumps({"symbol": "BTC", "mark_px": 65000.0, "updated_ts_ms": now_ms}),
    )
    redis_ops.stream_add(
        "hl:signals:BTC",
        {
            "exchange_ts": str(now_ms),
            "setup_id": "hl_mean_reversion",
            "side": "BUY",
            "confidence": "0.65",
            "symbol": "BTC",
        },
    )
    redis_ops.hash_set(
        "hl:trade_log:hl_ETH_only",
        {
            "trade_id": "hl_ETH_only",
            "symbol": "ETH",
            "side": "LONG",
            "size": "0.02",
            "fill_px": "2100.0",
            "slippage_bps": "2.0",
            "setup_id": "hl_mean_reversion",
            "confidence": "0.7",
            "exchange_ts": str(now_ms),
            "filled_ts": str(now_ms / 1000.0),
            "capital_usd": "10000",
        },
    )
    redis_ops.hash_set(
        "hl:monitoring:metrics",
        {"signals_total": "2", "fills_total": "1", "rejects_total": "0"},
    )
    redis_ops.string_set("system:data_stale", "0")
    redis_ops.string_set("hl:kill_switch", "0")
    _override(ops=redis_ops, symbols=["BTC", "ETH"], remote=_FakeHLRemoteInfo())

    client = TestClient(app)
    response = client.get("/api/hl/bootstrap?symbol=BTC")

    assert response.status_code == 200
    data = response.json()
    kinds = {h.get("kind") for h in data.get("terminalHints", [])}
    assert "fills_on_other_symbols" in kinds
    assert data["position"] is None


def test_hl_bootstrap_stale_signal_hint_clarifies_hl_signals_when_features_fresh(redis_ops):
    """Old last row on hl:signals must not blame the feature feed when hl:features is fresh."""
    frozen_ms = 1_800_000_000_000
    redis_ops.string_set(
        "hl:features:BTC:latest",
        json.dumps(
            {
                "symbol": "BTC",
                "mark_px": 65000.0,
                "updated_ts_ms": frozen_ms - 5_000,
            }
        ),
    )
    redis_ops.stream_add(
        "hl:signals:BTC",
        {
            "exchange_ts": str(frozen_ms - 250_000),
            "setup_id": "hl_trend_continuation",
            "side": "LONG",
            "confidence": "0.7",
            "symbol": "BTC",
        },
    )
    redis_ops.string_set("system:data_stale", "0")
    redis_ops.string_set("hl:kill_switch", "0")
    _override(
        ops=redis_ops,
        symbols=["BTC", "ETH"],
        remote=_FakeHLRemoteInfo(),
        now_ms=frozen_ms,
    )

    client = TestClient(app)
    response = client.get("/api/hl/bootstrap?symbol=BTC")

    assert response.status_code == 200
    hints = response.json().get("terminalHints", [])
    kinds = {h.get("kind") for h in hints}
    assert "stale_signal" in kinds
    assert "stale_features" not in kinds
    stale = next(h for h in hints if h.get("kind") == "stale_signal")
    assert "hl:signals" in stale["message"]
    assert "feature feed is updating" not in stale["message"]


def test_hl_bootstrap_stale_features_hint_when_feature_snapshot_aged(redis_ops):
    """Very old hl:features updated_ts_ms should surface stale_features, not conflate with signal age."""
    frozen_ms = 1_800_000_000_000
    redis_ops.string_set(
        "hl:features:BTC:latest",
        json.dumps(
            {
                "symbol": "BTC",
                "mark_px": 65000.0,
                "updated_ts_ms": frozen_ms - 200_000,
            }
        ),
    )
    redis_ops.stream_add(
        "hl:signals:BTC",
        {
            "exchange_ts": str(frozen_ms),
            "setup_id": "hl_trend_continuation",
            "side": "LONG",
            "confidence": "0.7",
            "symbol": "BTC",
        },
    )
    redis_ops.string_set("system:data_stale", "0")
    redis_ops.string_set("hl:kill_switch", "0")
    _override(
        ops=redis_ops,
        symbols=["BTC", "ETH"],
        remote=_FakeHLRemoteInfo(),
        now_ms=frozen_ms,
    )

    client = TestClient(app)
    response = client.get("/api/hl/bootstrap?symbol=BTC")

    assert response.status_code == 200
    hints = response.json().get("terminalHints", [])
    kinds = {h.get("kind") for h in hints}
    assert "stale_features" in kinds
    feat_hint = next(h for h in hints if h.get("kind") == "stale_features")
    assert "feature snapshot" in feat_hint["message"].lower()


def test_hl_manual_order_fills_in_paper_mode(redis_ops):
    _seed_hl_data(redis_ops)
    _override(ops=redis_ops, symbols=["BTC", "ETH"], remote=_FakeHLRemoteInfo())

    client = TestClient(app)
    response = client.post(
        "/api/hl/orders",
        json={
            "symbol": "BTC",
            "side": "buy",
            "orderType": "market",
            "size": 0.05,
            "leverage": 3,
            "mode": "paper",
        },
    )

    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "filled"
    assert data["executedPrice"] == 65250.0
