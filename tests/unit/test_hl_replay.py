"""Tests for HL-PR-05: ReplayRunner — ordering, tie-breaking, missing files, determinism, throughput."""
from __future__ import annotations

import gzip
import io
import json
import logging
import time
from datetime import date
from pathlib import Path

import pytest

from backtest.replay import ReplayRunner


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def make_gz(records: list[dict]) -> bytes:
    """Compress a list of dicts to JSONL.gz bytes with mtime=0 for reproducibility."""
    buf = io.BytesIO()
    with gzip.GzipFile(filename="", mode="wb", mtime=0, fileobj=buf) as gz:
        for rec in records:
            gz.write((json.dumps(rec) + "\n").encode())
    return buf.getvalue()


def write_gz(path: Path, records: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(make_gz(records))


def trade_dict(ts: int, idx: int = 0) -> dict:
    return {
        "exchange_ts": ts,
        "market": "BTC",
        "side": "LONG" if idx % 2 == 0 else "SHORT",
        "price": 95000.0 + idx * 0.5,
        "qty": 0.01,
        "trade_id": f"t{idx:04d}",
    }


def l2book_dict(ts: int) -> dict:
    return {
        "exchange_ts": ts,
        "market": "BTC",
        "bids": [[94999.0, 1.0]],
        "asks": [[95001.0, 1.0]],
    }


def candle_dict(ts: int) -> dict:
    return {
        "exchange_ts": ts,
        "market": "BTC",
        "timeframe": "M1",
        "open": 95000.0,
        "high": 95100.0,
        "low": 94900.0,
        "close": 95050.0,
        "volume": 1.0,
        "trades": 10,
    }


# ---------------------------------------------------------------------------
# Test 1: Strict ordering
# ---------------------------------------------------------------------------

class TestStrictOrdering:
    def test_events_emitted_in_ascending_exchange_ts_order(self, tmp_path):
        # 50 trades written in REVERSE order — runner must sort them
        trades = [trade_dict(ts=(i + 1) * 1000, idx=i) for i in range(50)]
        write_gz(tmp_path / "trades" / "BTC" / "2026-01-01.jsonl.gz", list(reversed(trades)))

        # 50 l2book events interleaved at .5k offsets (1500, 2500, ...)
        books = [l2book_dict(ts=1500 + i * 1000) for i in range(50)]
        write_gz(tmp_path / "l2Book" / "BTC" / "2026-01-01.jsonl.gz", books)

        emitted = []
        ReplayRunner(str(tmp_path)).replay(
            ["BTC"],
            (date(2026, 1, 1), date(2026, 1, 1)),
            emitted.append,
        )

        assert len(emitted) == 100
        ts_list = [e.exchange_ts for e in emitted]
        assert ts_list == sorted(ts_list), "emitted timestamps must be strictly non-decreasing"


# ---------------------------------------------------------------------------
# Test 2: Tie-breaking by stream priority
# ---------------------------------------------------------------------------

class TestTieBreaking:
    def test_same_timestamp_ordered_by_stream_priority(self, tmp_path):
        ts = 5000
        write_gz(tmp_path / "trades" / "BTC" / "2026-01-01.jsonl.gz", [trade_dict(ts)])
        write_gz(tmp_path / "l2Book" / "BTC" / "2026-01-01.jsonl.gz", [l2book_dict(ts)])
        write_gz(tmp_path / "candle" / "BTC" / "2026-01-01.jsonl.gz", [candle_dict(ts)])

        from domain import Trade, L2Book, Candle

        emitted = []
        ReplayRunner(str(tmp_path)).replay(
            ["BTC"],
            (date(2026, 1, 1), date(2026, 1, 1)),
            emitted.append,
        )

        assert len(emitted) == 3
        assert isinstance(emitted[0], Trade), f"first should be Trade, got {type(emitted[0])}"
        assert isinstance(emitted[1], L2Book), f"second should be L2Book, got {type(emitted[1])}"
        assert isinstance(emitted[2], Candle), f"third should be Candle, got {type(emitted[2])}"


# ---------------------------------------------------------------------------
# Test 3: Missing file skipped with WARNING
# ---------------------------------------------------------------------------

class TestMissingFileSkipped:
    def test_missing_stream_file_warns_and_continues(self, tmp_path, caplog):
        trades = [trade_dict(ts=(i + 1) * 1000, idx=i) for i in range(50)]
        write_gz(tmp_path / "trades" / "BTC" / "2026-01-01.jsonl.gz", trades)
        # l2Book file intentionally absent

        emitted = []
        with caplog.at_level(logging.WARNING, logger="backtest.replay"):
            ReplayRunner(str(tmp_path)).replay(
                ["BTC"],
                (date(2026, 1, 1), date(2026, 1, 1)),
                emitted.append,
            )

        assert len(emitted) == 50, "all 50 trades should still be emitted"

        l2book_warnings = [
            r for r in caplog.records
            if r.levelno == logging.WARNING and "l2Book" in r.getMessage()
        ]
        assert len(l2book_warnings) >= 1, "expected at least one WARNING mentioning l2Book"


# ---------------------------------------------------------------------------
# Test 4: Golden run determinism
# ---------------------------------------------------------------------------

class TestGoldenRunDeterminism:
    def test_three_consecutive_runs_identical(self, tmp_path):
        fixtures_dir = Path(__file__).parent.parent / "fixtures"
        golden = fixtures_dir / "golden_replay_btc_2026-01-01.jsonl.gz"
        assert golden.exists(), f"Golden fixture not found at {golden}"

        dest = tmp_path / "trades" / "BTC" / "2026-01-01.jsonl.gz"
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(golden.read_bytes())

        def run_once() -> list[tuple]:
            result = []
            ReplayRunner(str(tmp_path)).replay(
                ["BTC"],
                (date(2026, 1, 1), date(2026, 1, 1)),
                result.append,
            )
            return [(type(e).__name__, e.exchange_ts) for e in result]

        r1, r2, r3 = run_once(), run_once(), run_once()
        assert r1 == r2 == r3, "replay output must be identical across all 3 runs"
        assert len(r1) == 200, f"expected 200 events from golden fixture, got {len(r1)}"


# ---------------------------------------------------------------------------
# Test 5: Throughput ≥ 10,000 events/s
# ---------------------------------------------------------------------------

class TestThroughput:
    def test_10k_events_processed_under_1_second(self, tmp_path):
        events = [trade_dict(ts=i, idx=i) for i in range(10_000)]
        write_gz(tmp_path / "trades" / "BTC" / "2026-01-01.jsonl.gz", events)

        emitted = []
        t0 = time.perf_counter()
        ReplayRunner(str(tmp_path)).replay(
            ["BTC"],
            (date(2026, 1, 1), date(2026, 1, 1)),
            emitted.append,
        )
        elapsed = time.perf_counter() - t0

        assert len(emitted) == 10_000
        assert elapsed < 1.0, f"Throughput SLA breached: {elapsed:.3f}s for 10k events (limit: 1.0s)"
