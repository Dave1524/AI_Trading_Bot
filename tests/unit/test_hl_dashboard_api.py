"""Unit tests for Hyperliquid dashboard routes."""

from __future__ import annotations

import json
import time
from unittest.mock import patch

import fakeredis
from fastapi.testclient import TestClient

from config.schema import RedisConfig
from dashboard_api.main import app
from redis_layer.client import RedisClient
from redis_layer.operations import RedisOperations


def _make_ops(server: fakeredis.FakeServer) -> RedisOperations:
    cfg = RedisConfig()
    client = RedisClient(cfg)
    client._client = fakeredis.FakeRedis(server=server, decode_responses=True)
    client._connected = True
    return RedisOperations(client)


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
    ops.stream_add(
        "hl:stream:BTC:candle",
        {
            "exchange_ts": "1710000000000",
            "timeframe": "5m",
            "open": "65100",
            "high": "65300",
            "low": "65050",
            "close": "65250",
            "volume": "128.4",
        },
    )
    ops.stream_add(
        "hl:stream:BTC:candle",
        {
            "exchange_ts": "1710000300000",
            "timeframe": "1m",
            "open": "65200",
            "high": "65280",
            "low": "65190",
            "close": "65250",
            "volume": "18.4",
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
    ops.string_set("system:data_stale", "0")
    ops.string_set("hl:kill_switch", "0")


def test_hl_bootstrap_normalizes_snapshot(fake_redis_server):
    ops = _make_ops(fake_redis_server)
    _seed_hl_data(ops)

    with patch("dashboard_api.routes.hyperliquid._get_redis_ops", return_value=ops), patch(
        "dashboard_api.routes.hyperliquid._load_symbols",
        return_value=["BTC", "ETH"],
    ), patch("dashboard_api.routes.hyperliquid._fetch_remote_order_book", return_value=None), patch(
        "dashboard_api.routes.hyperliquid._fetch_remote_mid", return_value=None
    ):
        client = TestClient(app)
        response = client.get("/api/hl/bootstrap?symbol=BTC")

    assert response.status_code == 200
    data = response.json()
    assert data["symbol"] == "BTC"
    assert data["topBar"]["price"] == 65250.0
    assert data["orderBook"]["bids"][0]["price"] == 65249.5
    assert data["signals"]["setupId"] == "hl_trend_continuation"
    assert data["position"]["side"] == "long"
    assert data["systemStatus"]["automationStatus"] == "active"


def test_hl_market_candles_returns_filtered_timeframe(fake_redis_server):
    ops = _make_ops(fake_redis_server)
    _seed_hl_data(ops)

    with patch("dashboard_api.routes.hyperliquid._get_redis_ops", return_value=ops), patch(
        "dashboard_api.routes.hyperliquid._load_symbols",
        return_value=["BTC", "ETH"],
    ), patch(
        "dashboard_api.routes.hyperliquid._fetch_remote_candles",
        return_value=[],
    ):
        client = TestClient(app)
        response = client.get("/api/hl/market/BTC/candles?timeframe=5m")

    assert response.status_code == 200
    data = response.json()
    assert data["timeframe"] == "5m"
    assert data["count"] == 1
    assert data["candles"][0]["close"] == 65250.0


def test_hl_market_candles_falls_back_to_remote_snapshot(fake_redis_server):
    ops = _make_ops(fake_redis_server)
    _seed_hl_data(ops)

    with patch("dashboard_api.routes.hyperliquid._get_redis_ops", return_value=ops), patch(
        "dashboard_api.routes.hyperliquid._load_symbols",
        return_value=["BTC", "ETH"],
    ), patch(
        "dashboard_api.routes.hyperliquid._fetch_remote_candles",
        return_value=[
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
    ):
        client = TestClient(app)
        response = client.get("/api/hl/market/BTC/candles?timeframe=1m")

    assert response.status_code == 200
    data = response.json()
    assert data["timeframe"] == "1m"
    assert data["count"] == 2
    assert data["candles"][-1]["close"] == 65360.0


def test_hl_status_returns_200(fake_redis_server):
    """Regression: GET /hl/status must return 200 with automationStatus field."""
    ops = _make_ops(fake_redis_server)
    _seed_hl_data(ops)

    with patch("dashboard_api.routes.hyperliquid._get_redis_ops", return_value=ops), patch(
        "dashboard_api.routes.hyperliquid._load_symbols",
        return_value=["BTC", "ETH"],
    ):
        client = TestClient(app)
        response = client.get("/api/hl/status")

    assert response.status_code == 200, f"Expected 200, got {response.status_code}: {response.text}"
    data = response.json()
    assert "automationStatus" in data, f"Missing 'automationStatus' in response: {data}"


def test_hl_status_active_when_poly_stale_but_features_fresh(fake_redis_server):
    """HL terminal must not show halted solely from Polymarket system:data_stale."""
    ops = _make_ops(fake_redis_server)
    _seed_hl_data(ops)
    ops.string_set("system:data_stale", "1")

    with patch("dashboard_api.routes.hyperliquid._get_redis_ops", return_value=ops), patch(
        "dashboard_api.routes.hyperliquid._load_symbols",
        return_value=["BTC", "ETH"],
    ):
        client = TestClient(app)
        response = client.get("/api/hl/status")

    assert response.status_code == 200
    data = response.json()
    assert data["automationStatus"] == "active"
    assert data["polyDataStale"] is True
    assert data["hlFeedStale"] is False


def test_fix_trading_halted_data_stale_hl_features_aged_out(fake_redis_server):
    """Stale hl:features updated_ts_ms must halt HL status even if poly key is fresh."""
    ops = _make_ops(fake_redis_server)
    frozen_s = 1_800_000_000.0
    old_ms = int(frozen_s * 1000) - 200_000
    ops.string_set(
        "hl:features:BTC:latest",
        json.dumps({"symbol": "BTC", "mark_px": 100.0, "updated_ts_ms": old_ms}),
    )
    ops.string_set("system:data_stale", "0")
    ops.string_set("hl:kill_switch", "0")

    with patch("dashboard_api.routes.hyperliquid._get_redis_ops", return_value=ops), patch(
        "dashboard_api.routes.hyperliquid._load_symbols",
        return_value=["BTC", "ETH"],
    ), patch("dashboard_api.routes.hyperliquid.time.time", return_value=frozen_s):
        client = TestClient(app)
        response = client.get("/api/hl/status")

    assert response.status_code == 200
    data = response.json()
    assert data["automationStatus"] == "halted"
    assert data["hlFeedStale"] is True
    assert data["polyDataStale"] is False


def test_hl_meta_returns_symbols(fake_redis_server):
    """Regression: GET /hl/meta must return 200 with symbols, timeframes fields."""
    with patch("dashboard_api.routes.hyperliquid._load_symbols", return_value=["BTC", "ETH"]):
        client = TestClient(app)
        response = client.get("/api/hl/meta")

    assert response.status_code == 200, f"Expected 200, got {response.status_code}: {response.text}"
    data = response.json()
    assert "symbols" in data, f"Missing 'symbols' in response: {data}"
    assert "BTC" in data["symbols"]
    assert "timeframes" in data


def test_hl_fills_includes_redis_when_db_unavailable(fake_redis_server):
    """Paper fills live in Redis hl:trade_log:* when the API process has no local SQLite DB."""
    ops = _make_ops(fake_redis_server)
    ops.hash_set(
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

    with patch("dashboard_api.routes.hyperliquid._get_redis_ops", return_value=ops), patch(
        "dashboard_api.routes.hyperliquid._get_hl_db", return_value=None
    ):
        client = TestClient(app)
        response = client.get("/api/hl/fills?limit=10")

    assert response.status_code == 200
    rows = response.json()
    assert len(rows) == 1
    assert rows[0]["trade_id"] == "hl_ETH_9"
    assert rows[0]["symbol"] == "ETH"


def test_fix_hl_terminal_halted_stale_signals_cb_detail_in_warning(fake_redis_server):
    """Kill reason stays generic in Redis; bootstrap warning should include CB trip_reason for operators."""
    ops = _make_ops(fake_redis_server)
    now_ms = int(time.time() * 1000)
    ops.string_set(
        "hl:features:BTC:latest",
        json.dumps({"symbol": "BTC", "mark_px": 65000.0, "updated_ts_ms": now_ms}),
    )
    ops.stream_add(
        "hl:signals:BTC",
        {
            "exchange_ts": str(now_ms),
            "setup_id": "hl_mean_reversion",
            "side": "BUY",
            "confidence": "0.65",
            "symbol": "BTC",
        },
    )
    ops.string_set("hl:kill_switch", "1")
    ops.string_set("hl:kill_switch:reason", "circuit_breaker_tripped")
    ops.hash_set(
        "hl:circuit_breaker:state",
        {
            "tripped_at": str(time.time()),
            "trip_reason": "consecutive_rejects",
            "consecutive_rejects": "5",
            "slippage_history": "[]",
            "ws_disconnect_times": "[]",
        },
    )
    ops.string_set("system:data_stale", "0")

    with patch("dashboard_api.routes.hyperliquid._get_redis_ops", return_value=ops), patch(
        "dashboard_api.routes.hyperliquid._load_symbols",
        return_value=["BTC", "ETH"],
    ), patch("dashboard_api.routes.hyperliquid._fetch_remote_order_book", return_value=None), patch(
        "dashboard_api.routes.hyperliquid._fetch_remote_mid", return_value=None
    ), patch("dashboard_api.routes.hyperliquid._fetch_remote_candles", return_value=[]):
        client = TestClient(app)
        response = client.get("/api/hl/bootstrap?symbol=BTC")

    assert response.status_code == 200
    warning = response.json()["systemStatus"]["warning"]
    assert warning is not None
    assert "consecutive_rejects" in warning
    assert "circuit_breaker_tripped" in warning


def test_hl_bootstrap_terminal_hint_fills_on_other_symbol(fake_redis_server):
    """Viewing BTC with fills only on ETH should surface a terminal hint (no second SCAN)."""
    ops = _make_ops(fake_redis_server)
    now_ms = int(time.time() * 1000)
    ops.string_set(
        "hl:features:BTC:latest",
        json.dumps({"symbol": "BTC", "mark_px": 65000.0, "updated_ts_ms": now_ms}),
    )
    ops.stream_add(
        "hl:signals:BTC",
        {
            "exchange_ts": str(now_ms),
            "setup_id": "hl_mean_reversion",
            "side": "BUY",
            "confidence": "0.65",
            "symbol": "BTC",
        },
    )
    ops.hash_set(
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
    ops.hash_set(
        "hl:monitoring:metrics",
        {"signals_total": "2", "fills_total": "1", "rejects_total": "0"},
    )
    ops.string_set("system:data_stale", "0")
    ops.string_set("hl:kill_switch", "0")

    with patch("dashboard_api.routes.hyperliquid._get_redis_ops", return_value=ops), patch(
        "dashboard_api.routes.hyperliquid._load_symbols",
        return_value=["BTC", "ETH"],
    ), patch("dashboard_api.routes.hyperliquid._fetch_remote_order_book", return_value=None), patch(
        "dashboard_api.routes.hyperliquid._fetch_remote_mid", return_value=None
    ), patch("dashboard_api.routes.hyperliquid._fetch_remote_candles", return_value=[]):
        client = TestClient(app)
        response = client.get("/api/hl/bootstrap?symbol=BTC")

    assert response.status_code == 200
    data = response.json()
    kinds = {h.get("kind") for h in data.get("terminalHints", [])}
    assert "fills_on_other_symbols" in kinds
    assert data["position"] is None


def test_hl_bootstrap_stale_signal_hint_clarifies_hl_signals_when_features_fresh(fake_redis_server):
    """Old last row on hl:signals must not blame the feature feed when hl:features is fresh."""
    ops = _make_ops(fake_redis_server)
    frozen_s = 1_800_000_000.0
    now_ms = int(frozen_s * 1000)
    ops.string_set(
        "hl:features:BTC:latest",
        json.dumps(
            {
                "symbol": "BTC",
                "mark_px": 65000.0,
                "updated_ts_ms": now_ms - 5_000,
            }
        ),
    )
    ops.stream_add(
        "hl:signals:BTC",
        {
            "exchange_ts": str(now_ms - 250_000),
            "setup_id": "hl_trend_continuation",
            "side": "LONG",
            "confidence": "0.7",
            "symbol": "BTC",
        },
    )
    ops.string_set("system:data_stale", "0")
    ops.string_set("hl:kill_switch", "0")

    with patch("dashboard_api.routes.hyperliquid._get_redis_ops", return_value=ops), patch(
        "dashboard_api.routes.hyperliquid._load_symbols",
        return_value=["BTC", "ETH"],
    ), patch("dashboard_api.routes.hyperliquid.time.time", return_value=frozen_s), patch(
        "dashboard_api.routes.hyperliquid._fetch_remote_order_book", return_value=None
    ), patch("dashboard_api.routes.hyperliquid._fetch_remote_mid", return_value=None), patch(
        "dashboard_api.routes.hyperliquid._fetch_remote_candles", return_value=[]
    ):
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


def test_hl_bootstrap_stale_features_hint_when_feature_snapshot_aged(fake_redis_server):
    """Very old hl:features updated_ts_ms should surface stale_features, not conflate with signal age."""
    ops = _make_ops(fake_redis_server)
    frozen_s = 1_800_000_000.0
    now_ms = int(frozen_s * 1000)
    ops.string_set(
        "hl:features:BTC:latest",
        json.dumps(
            {
                "symbol": "BTC",
                "mark_px": 65000.0,
                "updated_ts_ms": now_ms - 200_000,
            }
        ),
    )
    ops.stream_add(
        "hl:signals:BTC",
        {
            "exchange_ts": str(now_ms),
            "setup_id": "hl_trend_continuation",
            "side": "LONG",
            "confidence": "0.7",
            "symbol": "BTC",
        },
    )
    ops.string_set("system:data_stale", "0")
    ops.string_set("hl:kill_switch", "0")

    with patch("dashboard_api.routes.hyperliquid._get_redis_ops", return_value=ops), patch(
        "dashboard_api.routes.hyperliquid._load_symbols",
        return_value=["BTC", "ETH"],
    ), patch("dashboard_api.routes.hyperliquid.time.time", return_value=frozen_s), patch(
        "dashboard_api.routes.hyperliquid._fetch_remote_order_book", return_value=None
    ), patch("dashboard_api.routes.hyperliquid._fetch_remote_mid", return_value=None), patch(
        "dashboard_api.routes.hyperliquid._fetch_remote_candles", return_value=[]
    ):
        client = TestClient(app)
        response = client.get("/api/hl/bootstrap?symbol=BTC")

    assert response.status_code == 200
    hints = response.json().get("terminalHints", [])
    kinds = {h.get("kind") for h in hints}
    assert "stale_features" in kinds
    feat_hint = next(h for h in hints if h.get("kind") == "stale_features")
    assert "feature snapshot" in feat_hint["message"].lower()


def test_hl_manual_order_fills_in_paper_mode(fake_redis_server):
    ops = _make_ops(fake_redis_server)
    _seed_hl_data(ops)

    with patch("dashboard_api.routes.hyperliquid._get_redis_ops", return_value=ops), patch(
        "dashboard_api.routes.hyperliquid._load_symbols",
        return_value=["BTC", "ETH"],
    ), patch("dashboard_api.routes.hyperliquid._fetch_remote_order_book", return_value=None), patch(
        "dashboard_api.routes.hyperliquid._fetch_remote_mid", return_value=None
    ):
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
