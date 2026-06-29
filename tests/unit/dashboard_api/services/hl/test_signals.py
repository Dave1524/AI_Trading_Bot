"""Tests for signal-related helpers in order_book + terminal.

The public signal functions (`stream_entries`, `latest_feature_snapshot`) live in
`order_book.py` and `status.py` respectively.  The `_latest_signal` orchestrator
lives in `terminal.py` and is tested through `build_snapshot` in test_terminal.py.
This file covers the pure helpers that back signals.
"""

from __future__ import annotations

import json
import time

from dashboard_api.services.hl.order_book import stream_entries
from dashboard_api.services.hl.status import latest_feature_snapshot


class TestStreamEntries:
    """Covered also by test_order_book.TestStreamEntries; thin smoke here."""

    def test_none_ops_returns_empty(self) -> None:
        assert stream_entries(None, "hl:signals:BTC", 5) == []

    def test_reads_latest_entry_from_signal_stream(self, redis_ops) -> None:
        ts = int(time.time() * 1000)
        redis_ops.stream_add(
            "hl:signals:BTC",
            {"exchange_ts": str(ts), "setup_id": "hl_trend_continuation", "side": "BUY", "confidence": "0.77"},
        )
        entries = stream_entries(redis_ops, "hl:signals:BTC", 1)
        assert len(entries) == 1
        fields = entries[0][1]
        assert fields["setup_id"] == "hl_trend_continuation"
        assert fields["confidence"] == "0.77"

    def test_returns_most_recent_first(self, redis_ops) -> None:
        ts = int(time.time() * 1000)
        redis_ops.stream_add("hl:signals:BTC", {"exchange_ts": str(ts - 5_000), "setup_id": "old"})
        redis_ops.stream_add("hl:signals:BTC", {"exchange_ts": str(ts), "setup_id": "new"})
        entries = stream_entries(redis_ops, "hl:signals:BTC", 1)
        assert entries[0][1]["setup_id"] == "new"


class TestLatestFeatureSnapshot:
    def test_parses_feature_json(self, redis_ops) -> None:
        now = int(time.time() * 1000)
        redis_ops.string_set(
            "hl:features:ETH:latest",
            json.dumps({"symbol": "ETH", "mark_px": 2000.0, "updated_ts_ms": now}),
        )
        snap = latest_feature_snapshot(redis_ops, "ETH")
        assert snap["mark_px"] == 2000.0
        assert snap["updated_ts_ms"] == now

    def test_returns_empty_dict_on_missing(self, redis_ops) -> None:
        assert latest_feature_snapshot(redis_ops, "GHOST") == {}

    def test_returns_empty_dict_on_none_ops(self) -> None:
        assert latest_feature_snapshot(None, "BTC") == {}
