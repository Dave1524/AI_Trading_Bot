"""Unit tests for bounded SCAN in get_trade_logs_since (AC-H-01, AC-H-02)."""

import math
import time

from contracts import OrderIntent, TradeOutcome
from risk.trade_log_reader import get_trade_logs_since, TRADE_LOG_PATTERN


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _write_trade_key(r, key: str, ts: float) -> None:
    """Write a minimal trade:log hash so get_trade_logs_since can parse it."""
    r.hset(key, mapping={
        "market_id": key.split(":")[-1],
        "direction": "YES",
        "size": "10.0",
        "outcome": TradeOutcome.WIN.value,
        "pnl_pct": "0.01",
        "timestamp_placed": str(ts),
        "expected_cost_bps": "50.0",
        "realized_cost_bps": "50.0",
        "order_intent": OrderIntent.MAKER_LIMIT.value,
        "filled": "1",
        "timestamp_fill": str(ts + 1),
    })


# ---------------------------------------------------------------------------
# AC-H-01 / AC-H-02: early-exit stops scan at max_keys
# ---------------------------------------------------------------------------

class TestKeysScanBounded:
    """keys_scan never materialises more than max_keys entries."""

    def test_returns_no_more_than_max_keys(self, redis_ops):
        """With 1000 keys in Redis, max_keys=500 returns exactly 500."""
        r = redis_ops._r

        now = time.time()
        for i in range(1000):
            _write_trade_key(r, f"trade:log:t{i:04d}", now)

        results = redis_ops.keys_scan(TRADE_LOG_PATTERN, count=500, page_size=100)
        assert len(results) == 500

    def test_scan_call_count_bounded(self, redis_ops):
        """Number of SCAN calls is no more than ceil(max_keys / page_size) + 1."""
        r = redis_ops._r

        now = time.time()
        for i in range(1000):
            _write_trade_key(r, f"trade:log:t{i:04d}", now)

        page_size = 100
        max_keys = 500
        scan_call_count = 0
        original_scan = r.scan

        def counting_scan(*args, **kwargs):
            nonlocal scan_call_count
            scan_call_count += 1
            return original_scan(*args, **kwargs)

        r.scan = counting_scan
        redis_ops.keys_scan(TRADE_LOG_PATTERN, count=max_keys, page_size=page_size)

        max_expected_calls = math.ceil(max_keys / page_size) + 1
        assert scan_call_count <= max_expected_calls, (
            f"Expected ≤{max_expected_calls} scan calls, got {scan_call_count}"
        )

    def test_fewer_keys_than_max_returns_all(self, redis_ops):
        """With only 10 keys in Redis, all 10 are returned."""
        r = redis_ops._r

        now = time.time()
        for i in range(10):
            _write_trade_key(r, f"trade:log:t{i:02d}", now)

        results = redis_ops.keys_scan(TRADE_LOG_PATTERN, count=500, page_size=100)
        assert len(results) == 10

    def test_empty_keyspace_returns_empty(self, redis_ops):
        """With no matching keys, returns empty list."""
        results = redis_ops.keys_scan(TRADE_LOG_PATTERN, count=500, page_size=100)
        assert results == []


# ---------------------------------------------------------------------------
# get_trade_logs_since integration with bounded scan
# ---------------------------------------------------------------------------

class TestGetTradeLogsSince:
    """get_trade_logs_since respects max_keys bound and filters by timestamp."""

    def test_returns_at_most_max_keys_entries(self, redis_ops):
        """With 1000 trade logs, max_keys=500 returns at most 500 TradeLogs."""
        r = redis_ops._r

        now = time.time()
        for i in range(1000):
            _write_trade_key(r, f"trade:log:t{i:04d}", now)

        logs = get_trade_logs_since(redis_ops, since_ts=now - 1, max_keys=500)
        assert len(logs) <= 500

    def test_filters_old_entries(self, redis_ops):
        """Entries older than since_ts are excluded."""
        r = redis_ops._r

        now = time.time()
        _write_trade_key(r, "trade:log:old", now - 7200)
        _write_trade_key(r, "trade:log:new", now)

        logs = get_trade_logs_since(redis_ops, since_ts=now - 3600, max_keys=100)
        assert len(logs) == 1
        assert logs[0].market_id == "new"

    def test_sorted_by_timestamp_ascending(self, redis_ops):
        """Returned logs are sorted oldest-first."""
        r = redis_ops._r

        now = time.time()
        for i in range(5):
            _write_trade_key(r, f"trade:log:t{i}", now - (5 - i) * 60)

        logs = get_trade_logs_since(redis_ops, since_ts=now - 7200, max_keys=100)
        timestamps = [lg.timestamp_placed for lg in logs]
        assert timestamps == sorted(timestamps)
