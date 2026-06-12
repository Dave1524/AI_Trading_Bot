"""Regression tests for scan_trade_logs display-layer deduplication (Fix B)."""

from __future__ import annotations

import pytest

from dashboard_api.services.hl.fills import scan_trade_logs
from redis_layer.operations import RedisOperations


def _write_trade(ops: RedisOperations, trade_id: str, fill_px: str, size: str) -> None:
    ops.hash_set(
        f"hl:trade_log:{trade_id}",
        {
            "trade_id": trade_id,
            "symbol": "BTC",
            "side": "LONG",
            "size": size,
            "fill_px": fill_px,
            "slippage_bps": "5.0",
            "exchange_ts": "1781254896149",
            "filled_ts": "1781254.896",
        },
    )


class TestScanTradeLogsDedup:
    def test_fix_scan_trade_logs_deduplicates_twin_records(
        self, redis_ops: RedisOperations
    ) -> None:
        """Two records with same (symbol, fillPrice, size) must collapse to one."""
        _write_trade(redis_ops, "hl_BTC_1781254898159728000", "63450.0", "0.1")
        _write_trade(redis_ops, "hl_BTC_1781254897763523094", "63450.0", "0.1")

        trades, _ = scan_trade_logs(redis_ops, "BTC")

        assert len(trades) == 1

    def test_distinct_fills_both_returned(self, redis_ops: RedisOperations) -> None:
        """Records with different prices are not collapsed."""
        _write_trade(redis_ops, "hl_BTC_111", "63450.0", "0.1")
        _write_trade(redis_ops, "hl_BTC_222", "64000.0", "0.1")

        trades, _ = scan_trade_logs(redis_ops, "BTC")

        assert len(trades) == 2
