"""Tests for dashboard_api.services.hl.terminal — build_snapshot + ensure_symbol."""

from __future__ import annotations

import json
import time
from typing import Any

import pytest
from fastapi import HTTPException

from dashboard_api.services.hl.terminal import build_snapshot, ensure_symbol


class _FakeRemote:
    def __init__(
        self,
        *,
        order_book: dict[str, Any] | None = None,
        mid: float | None = None,
        candles: list[dict[str, Any]] | None = None,
    ) -> None:
        self._order_book = order_book
        self._mid = mid
        self._candles = candles or []

    def fetch_order_book(self, symbol: str) -> dict[str, Any] | None:
        return self._order_book

    def fetch_mid(self, symbol: str) -> float | None:
        return self._mid

    def fetch_candles(self, symbol: str, timeframe: str, limit: int) -> list[dict[str, Any]]:
        return list(self._candles)


def _seed_minimal(ops, symbol: str = "BTC") -> int:
    """Seed the minimum Redis state for build_snapshot to return a valid response."""
    now_ms = int(time.time() * 1000)
    ops.string_set(
        f"hl:features:{symbol}:latest",
        json.dumps({"symbol": symbol, "mark_px": 65000.0, "updated_ts_ms": now_ms}),
    )
    ops.string_set("system:data_stale", "0")
    ops.string_set("hl:kill_switch", "0")
    ops.hash_set("hl:monitoring:metrics", {"signals_total": "0", "fills_total": "0", "rejects_total": "0"})
    return now_ms


class TestEnsureSymbol:
    def test_returns_first_when_none(self) -> None:
        assert ensure_symbol(None, ["BTC", "ETH"]) == "BTC"

    def test_normalizes_to_upper(self) -> None:
        assert ensure_symbol("btc", ["BTC", "ETH"]) == "BTC"

    def test_raises_404_on_unknown_symbol(self) -> None:
        with pytest.raises(HTTPException) as exc_info:
            ensure_symbol("XYZ", ["BTC", "ETH"])
        assert exc_info.value.status_code == 404


class TestBuildSnapshot:
    def test_returns_snapshot_response(self, redis_ops) -> None:
        now_ms = _seed_minimal(redis_ops, "BTC")
        snapshot = build_snapshot("BTC", redis_ops, ["BTC", "ETH"], _FakeRemote(), now_ms)
        assert snapshot.symbol == "BTC"
        assert snapshot.symbols == ["BTC", "ETH"]

    def test_snapshot_includes_system_status(self, redis_ops) -> None:
        now_ms = _seed_minimal(redis_ops, "BTC")
        snapshot = build_snapshot("BTC", redis_ops, ["BTC"], _FakeRemote(), now_ms)
        assert snapshot.systemStatus is not None
        assert snapshot.systemStatus.automationStatus in ("active", "halted")

    def test_snapshot_active_when_feed_fresh(self, redis_ops) -> None:
        now_ms = _seed_minimal(redis_ops, "BTC")
        snapshot = build_snapshot("BTC", redis_ops, ["BTC"], _FakeRemote(), now_ms)
        assert snapshot.systemStatus.automationStatus == "active"

    def test_snapshot_returns_no_position_when_no_executor_state(self, redis_ops) -> None:
        now_ms = _seed_minimal(redis_ops, "BTC")
        # No hl:executor:positions → position is None
        snapshot = build_snapshot("BTC", redis_ops, ["BTC"], _FakeRemote(), now_ms)
        assert snapshot.position is None

    def test_snapshot_with_none_ops_still_returns(self) -> None:
        """Gracefully returns a snapshot when Redis is unavailable (all fields zero/empty)."""
        now_ms = int(time.time() * 1000)
        snapshot = build_snapshot("BTC", None, ["BTC"], _FakeRemote(), now_ms)
        assert snapshot.symbol == "BTC"
        assert snapshot.systemStatus.automationStatus == "halted"

    def test_snapshot_includes_signal_summary(self, redis_ops) -> None:
        now_ms = _seed_minimal(redis_ops, "BTC")
        redis_ops.stream_add(
            "hl:signals:BTC",
            {
                "exchange_ts": str(now_ms),
                "setup_id": "hl_trend_continuation",
                "side": "BUY",
                "confidence": "0.77",
                "symbol": "BTC",
            },
        )
        snapshot = build_snapshot("BTC", redis_ops, ["BTC"], _FakeRemote(), now_ms)
        assert snapshot.signals.setupId == "hl_trend_continuation"
        assert snapshot.signals.confidence == pytest.approx(0.77)

    def test_position_reads_from_executor_positions(self, redis_ops) -> None:
        now_ms = _seed_minimal(redis_ops, "BTC")
        redis_ops.string_set(
            "hl:executor:positions",
            json.dumps({"BTC": {"side": "LONG", "size": 0.1, "entry_px": 64000.0}}),
        )
        snapshot = build_snapshot("BTC", redis_ops, ["BTC"], _FakeRemote(), now_ms)
        assert snapshot.position is not None
        assert snapshot.position.entryPrice == 64000.0
        assert snapshot.position.source == "hl_executor_positions"
