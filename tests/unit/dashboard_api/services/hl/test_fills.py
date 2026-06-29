"""Tests for dashboard_api.services.hl.fills — merge, summary, scan."""

from __future__ import annotations

import json
import time

import pytest

from dashboard_api.services.hl.fills import (
    _merge_hl_fill_rows,
    _hl_performance_summary_from_rows,
    get_fills,
    get_fills_summary,
    scan_trade_logs,
)


def _fill_row(trade_id: str, symbol: str = "BTC", ts: int = 1_000_000) -> dict:
    return {
        "trade_id": trade_id,
        "symbol": symbol,
        "ts": ts,
        "slippage_bps": "2.5",
        "pnl_usd": "50.0",
        "setup_id": "hl_trend",
    }


class TestMergeHlFillRows:
    def test_db_wins_on_conflict(self) -> None:
        redis_row = {**_fill_row("t1"), "slippage_bps": "10.0"}
        db_row = {**_fill_row("t1"), "slippage_bps": "2.0"}
        merged = _merge_hl_fill_rows([db_row], [redis_row], None, 100)
        assert merged[0]["slippage_bps"] == "2.0"

    def test_union_by_trade_id(self) -> None:
        rows = _merge_hl_fill_rows(
            [_fill_row("db_only")],
            [_fill_row("redis_only")],
            None,
            100,
        )
        ids = {r["trade_id"] for r in rows}
        assert ids == {"db_only", "redis_only"}

    def test_since_ts_filter(self) -> None:
        old_row = _fill_row("old", ts=500)
        new_row = _fill_row("new", ts=2_000)
        merged = _merge_hl_fill_rows([old_row], [new_row], 1_000, 100)
        assert len(merged) == 1
        assert merged[0]["trade_id"] == "new"

    def test_limit_respected(self) -> None:
        rows = _merge_hl_fill_rows(
            [],
            [_fill_row(f"t{i}", ts=i) for i in range(20)],
            None,
            5,
        )
        assert len(rows) == 5

    def test_sorted_descending_by_ts(self) -> None:
        rows = [_fill_row("a", ts=1_000), _fill_row("b", ts=3_000), _fill_row("c", ts=2_000)]
        merged = _merge_hl_fill_rows([], rows, None, 100)
        ts_vals = [r["ts"] for r in merged]
        assert ts_vals == sorted(ts_vals, reverse=True)

    def test_empty_inputs(self) -> None:
        assert _merge_hl_fill_rows([], [], None, 100) == []


class TestHlPerformanceSummaryFromRows:
    def test_empty_is_zero_summary(self) -> None:
        s = _hl_performance_summary_from_rows([])
        assert s["total_fills"] == 0
        assert s["avg_slippage_bps"] is None
        assert s["total_pnl_usd"] is None

    def test_aggregates_correctly(self) -> None:
        rows = [
            {"slippage_bps": "4.0", "pnl_usd": "100.0", "symbol": "BTC", "setup_id": "s1"},
            {"slippage_bps": "2.0", "pnl_usd": "-50.0", "symbol": "BTC", "setup_id": "s1"},
        ]
        s = _hl_performance_summary_from_rows(rows)
        assert s["total_fills"] == 2
        assert s["avg_slippage_bps"] == pytest.approx(3.0)
        assert s["total_pnl_usd"] == pytest.approx(50.0)
        assert s["by_symbol"][0]["symbol"] == "BTC"
        assert s["by_symbol"][0]["fills"] == 2


class TestScanTradeLogs:
    def test_returns_empty_on_none_ops(self) -> None:
        trades, counts = scan_trade_logs(None, "BTC")
        assert trades == []
        assert counts == {}

    def test_scans_and_filters_by_symbol(self, redis_ops) -> None:
        ts = int(time.time() * 1000)
        redis_ops.hash_set(
            "hl:trade_log:btc1",
            {
                "trade_id": "btc1", "symbol": "BTC", "side": "BUY", "size": "0.1",
                "fill_px": "65000", "exchange_ts": str(ts), "filled_ts": str(ts / 1000.0),
            },
        )
        redis_ops.hash_set(
            "hl:trade_log:eth1",
            {
                "trade_id": "eth1", "symbol": "ETH", "side": "BUY", "size": "0.02",
                "fill_px": "2000", "exchange_ts": str(ts), "filled_ts": str(ts / 1000.0),
            },
        )
        trades, counts = scan_trade_logs(redis_ops, "BTC", limit=25)
        assert len(trades) == 1
        assert trades[0]["symbol"] == "BTC"
        assert counts["ETH"] == 1

    def test_missing_fill_px_excluded(self, redis_ops) -> None:
        ts = int(time.time() * 1000)
        redis_ops.hash_set(
            "hl:trade_log:bad",
            {"trade_id": "bad", "symbol": "BTC", "side": "BUY", "size": "0.1",
             "exchange_ts": str(ts)},  # no fill_px
        )
        trades, _ = scan_trade_logs(redis_ops, "BTC", limit=25)
        assert trades == []


class TestGetFills:
    def test_returns_fills_response_from_redis_when_no_db(self, redis_ops) -> None:
        ts = int(time.time() * 1000)
        redis_ops.hash_set(
            "hl:trade_log:x1",
            {
                "trade_id": "x1", "symbol": "BTC", "side": "LONG",
                "size": "0.1", "fill_px": "65000", "slippage_bps": "3.0",
                "setup_id": "s1", "confidence": "0.7",
                "exchange_ts": str(ts), "filled_ts": str(ts / 1000.0),
                "capital_usd": "10000",
            },
        )
        result = get_fills(redis_ops, None, 100, db=None)
        rows = list(result.root)
        assert len(rows) == 1
        assert rows[0].trade_id == "x1"


class TestGetFillsSummary:
    def test_returns_summary_from_redis(self, redis_ops) -> None:
        ts = int(time.time() * 1000)
        redis_ops.hash_set(
            "hl:trade_log:s1",
            {
                "trade_id": "s1", "symbol": "ETH", "side": "LONG",
                "size": "0.05", "fill_px": "2000", "slippage_bps": "2.0",
                "setup_id": "ev", "confidence": "0.65",
                "exchange_ts": str(ts), "filled_ts": str(ts / 1000.0),
                "capital_usd": "10000",
            },
        )
        summary = get_fills_summary(redis_ops, None, db=None)
        assert summary.total_fills == 1
