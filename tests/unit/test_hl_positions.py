"""Regression tests for HL positions — all-symbol read and build_snapshot.allPositions fix."""

from __future__ import annotations

import json
import time
from unittest.mock import MagicMock, patch

import pytest

from dashboard_api.services.hl import positions
from dashboard_api.services.hl.terminal import build_snapshot
from redis_layer.operations import RedisOperations


def _write_positions(ops: RedisOperations, records: dict) -> None:
    ops.string_set("hl:executor:positions", json.dumps(records))


_BTC_RECORD = {"side": "LONG", "size": "0.1", "entry_px": "65000.0"}
_ETH_RECORD = {"side": "LONG", "size": "1.0", "entry_px": "3500.0"}


class TestLoadAllOpenPositions:
    def test_fix_load_all_open_positions_returns_all_symbols(
        self, redis_ops: RedisOperations
    ) -> None:
        _write_positions(redis_ops, {"BTC": _BTC_RECORD, "ETH": _ETH_RECORD})

        result = positions.load_all_open_positions(redis_ops)

        assert set(result.keys()) == {"BTC", "ETH"}
        assert result["BTC"] == _BTC_RECORD
        assert result["ETH"] == _ETH_RECORD

    def test_fix_load_all_open_positions_returns_empty_when_flat(
        self, redis_ops: RedisOperations
    ) -> None:
        _write_positions(redis_ops, {})

        result = positions.load_all_open_positions(redis_ops)

        assert result == {}

    def test_load_all_open_positions_returns_empty_when_ops_none(self) -> None:
        assert positions.load_all_open_positions(None) == {}


_EMPTY_BOOK = {"bids": [], "asks": [], "spread": None, "spreadBps": None, "lastUpdated": None}


class TestBuildSnapshotAllPositions:
    def test_fix_build_snapshot_all_positions_includes_non_current_symbol(
        self, redis_ops: RedisOperations
    ) -> None:
        """Snapshot for BTC when ETH also open must include ETH in allPositions."""
        _write_positions(redis_ops, {"BTC": _BTC_RECORD, "ETH": _ETH_RECORD})

        remote = MagicMock()
        remote.fetch_mid.return_value = None
        now_ms = int(time.time() * 1000)

        with (
            patch("dashboard_api.services.hl.terminal.order_book.load_candles", return_value=[]),
            patch("dashboard_api.services.hl.terminal.order_book.load_order_book", return_value=_EMPTY_BOOK),
            patch("dashboard_api.services.hl.terminal.order_book.load_recent_trades", return_value=[]),
            patch("dashboard_api.services.hl.terminal.order_book.stream_entries", return_value=[]),
            patch("dashboard_api.services.hl.terminal.fills.scan_trade_logs", return_value=([], {})),
            patch("dashboard_api.services.hl.terminal.fills.day_realized_pnl_usd", return_value=0.0),
            patch("dashboard_api.services.hl.terminal.list_orders", return_value=[]),
        ):
            snapshot = build_snapshot("BTC", redis_ops, ["BTC", "ETH"], remote, now_ms)

        assert "ETH" in snapshot.allPositions
        assert snapshot.allPositions["ETH"].symbol == "ETH"

    def test_build_snapshot_all_positions_current_symbol_included(
        self, redis_ops: RedisOperations
    ) -> None:
        """Current symbol's position must also appear in allPositions."""
        _write_positions(redis_ops, {"BTC": _BTC_RECORD, "ETH": _ETH_RECORD})

        remote = MagicMock()
        remote.fetch_mid.return_value = None
        now_ms = int(time.time() * 1000)

        with (
            patch("dashboard_api.services.hl.terminal.order_book.load_candles", return_value=[]),
            patch("dashboard_api.services.hl.terminal.order_book.load_order_book", return_value=_EMPTY_BOOK),
            patch("dashboard_api.services.hl.terminal.order_book.load_recent_trades", return_value=[]),
            patch("dashboard_api.services.hl.terminal.order_book.stream_entries", return_value=[]),
            patch("dashboard_api.services.hl.terminal.fills.scan_trade_logs", return_value=([], {})),
            patch("dashboard_api.services.hl.terminal.fills.day_realized_pnl_usd", return_value=0.0),
            patch("dashboard_api.services.hl.terminal.list_orders", return_value=[]),
        ):
            snapshot = build_snapshot("BTC", redis_ops, ["BTC", "ETH"], remote, now_ms)

        assert "BTC" in snapshot.allPositions
        assert snapshot.allPositions["BTC"].symbol == "BTC"

    def test_build_snapshot_all_positions_empty_when_flat(
        self, redis_ops: RedisOperations
    ) -> None:
        """When no positions are open, allPositions must be empty."""
        _write_positions(redis_ops, {})

        remote = MagicMock()
        remote.fetch_mid.return_value = None
        now_ms = int(time.time() * 1000)

        with (
            patch("dashboard_api.services.hl.terminal.order_book.load_candles", return_value=[]),
            patch("dashboard_api.services.hl.terminal.order_book.load_order_book", return_value=_EMPTY_BOOK),
            patch("dashboard_api.services.hl.terminal.order_book.load_recent_trades", return_value=[]),
            patch("dashboard_api.services.hl.terminal.order_book.stream_entries", return_value=[]),
            patch("dashboard_api.services.hl.terminal.fills.scan_trade_logs", return_value=([], {})),
            patch("dashboard_api.services.hl.terminal.fills.day_realized_pnl_usd", return_value=0.0),
            patch("dashboard_api.services.hl.terminal.list_orders", return_value=[]),
        ):
            snapshot = build_snapshot("BTC", redis_ops, ["BTC", "ETH"], remote, now_ms)

        assert snapshot.allPositions == {}
