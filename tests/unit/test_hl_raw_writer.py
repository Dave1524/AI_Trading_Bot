"""Tests for RawWriter (HL-PR-04) — all six acceptance criteria."""

from __future__ import annotations

import gzip
import hashlib
import json
import pathlib
import time
from datetime import datetime
from unittest.mock import MagicMock, patch

import fakeredis
import pytest

from redis_layer.client import RedisClient
from redis_layer.operations import RedisOperations
from storage.raw_writer import RawWriter


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def redis_ops():
    fake = fakeredis.FakeRedis(decode_responses=True)
    client = MagicMock(spec=RedisClient)
    client.client = fake
    return RedisOperations(client)


@pytest.fixture
def writer(tmp_path, redis_ops):
    return RawWriter(str(tmp_path), redis_ops)


# ---------------------------------------------------------------------------
# Test 1: Write 3 events → file exists with 3 lines
# ---------------------------------------------------------------------------


def test_write_3_events_creates_file(writer, tmp_path):
    for i in range(3):
        writer.write("trade", "BTC", {"price": 100 + i, "trade_id": str(i)})
    date = datetime.utcnow().strftime("%Y-%m-%d")
    gz_path = tmp_path / "trade" / "BTC" / f"{date}.jsonl.gz"
    assert gz_path.exists()
    lines = gzip.open(gz_path, "rt").readlines()
    assert len(lines) == 3


# ---------------------------------------------------------------------------
# Test 2: Duplicate trade_id → line count stays 2; dup_count == 1
# ---------------------------------------------------------------------------


def test_duplicate_trade_id_dropped(writer):
    writer.write("trade", "BTC", {"trade_id": "abc", "price": 1})
    writer.write("trade", "BTC", {"trade_id": "abc", "price": 2})  # dup
    writer.write("trade", "BTC", {"trade_id": "xyz", "price": 3})
    assert writer.get_stats()["dup_count"] == 1
    assert writer.get_stats()["write_count"] == 2


# ---------------------------------------------------------------------------
# Test 3: Snapshot event → bypasses dedupe; 4 lines written
# ---------------------------------------------------------------------------


def test_snapshot_not_deduped(writer):
    writer.write("trade", "BTC", {"trade_id": "abc", "price": 1})
    writer.write("trade", "BTC", {"trade_id": "abc", "price": 2, "_snapshot": True})
    writer.write("trade", "BTC", {"trade_id": "xyz", "price": 3})
    writer.write("trade", "BTC", {"trade_id": "xyz", "price": 4, "_snapshot": True})
    assert writer.get_stats()["write_count"] == 4
    assert writer.get_stats()["dup_count"] == 0


# ---------------------------------------------------------------------------
# Test 4: flush_manifest → manifest JSON has correct fields and record count
# ---------------------------------------------------------------------------


def test_flush_manifest_records_count(writer, tmp_path):
    for i in range(4):
        writer.write("trade", "BTC", {"trade_id": str(i), "price": i})
    writer.flush_manifest()
    date = datetime.utcnow().strftime("%Y-%m-%d")
    manifest_path = pathlib.Path(writer._base_dir) / "trade" / "BTC" / f"{date}.manifest.json"
    assert manifest_path.exists()
    data = json.loads(manifest_path.read_text())
    assert data["records"] == 4
    assert data["schema_version"] == 1
    assert "sha256" in data
    assert "captured_at" in data


# ---------------------------------------------------------------------------
# Test 5: SHA-256 in manifest matches hash of uncompressed JSONL bytes
# ---------------------------------------------------------------------------


def test_manifest_sha256_correct(writer, tmp_path):
    events = [{"trade_id": str(i), "val": i} for i in range(3)]
    for e in events:
        writer.write("trade", "BTC", e)
    writer.flush_manifest()
    date = datetime.utcnow().strftime("%Y-%m-%d")
    gz_path = tmp_path / "trade" / "BTC" / f"{date}.jsonl.gz"
    raw_bytes = gzip.open(gz_path, "rb").read()
    expected_sha = hashlib.sha256(raw_bytes).hexdigest()
    manifest = json.loads((tmp_path / "trade" / "BTC" / f"{date}.manifest.json").read_text())
    assert manifest["sha256"] == expected_sha


# ---------------------------------------------------------------------------
# Test 6: Rotation at midnight → new file created
# ---------------------------------------------------------------------------


def test_rotation_creates_new_file(writer, tmp_path):
    import datetime as dt

    day1 = "2026-03-05"
    day2 = "2026-03-06"

    with patch("storage.raw_writer.datetime") as mock_dt:
        mock_dt.utcnow.side_effect = lambda: dt.datetime(2026, 3, 5, 23, 59, 59)
        writer.write("trade", "BTC", {"trade_id": "a", "price": 1})

    with patch("storage.raw_writer.datetime") as mock_dt:
        mock_dt.utcnow.side_effect = lambda: dt.datetime(2026, 3, 6, 0, 0, 1)
        writer.rotate_if_needed()
        writer.write("trade", "BTC", {"trade_id": "b", "price": 2})

    day1_path = tmp_path / "trade" / "BTC" / f"{day1}.jsonl.gz"
    day2_path = tmp_path / "trade" / "BTC" / f"{day2}.jsonl.gz"
    assert day1_path.exists()
    assert day2_path.exists()


# ---------------------------------------------------------------------------
# Test 7: Staleness flag set when no events for >30s
# ---------------------------------------------------------------------------


def test_staleness_flag_set(redis_ops, tmp_path):
    from redis_layer.keys import system_data_stale
    from market_data.collector import MarketDataCollector

    raw_writer = RawWriter(str(tmp_path), redis_ops)
    ws_client = MagicMock()
    collector = MarketDataCollector(ws_client, raw_writer, redis_ops)
    collector._last_event_ts = time.time() - 31  # pretend stale
    collector._check_staleness()
    assert redis_ops.string_get(system_data_stale()) == "1"


def test_fix_trading_halted_data_stale_collector_recovery(redis_ops, tmp_path):
    """After collector sets stale=1, next WS event must clear to 0."""
    from redis_layer.keys import system_data_stale
    from market_data.collector import MarketDataCollector

    raw_writer = RawWriter(str(tmp_path), redis_ops)
    ws_client = MagicMock()
    collector = MarketDataCollector(ws_client, raw_writer, redis_ops)
    collector._last_event_ts = time.time() - 31
    collector._check_staleness()
    assert redis_ops.string_get(system_data_stale()) == "1"

    class _Ev:
        market = "BTC"

        def to_dict(self):
            return {"exchange_ts": "1", "price": "100.0"}

    collector._on_message(_Ev(), snapshot=False)
    assert redis_ops.string_get(system_data_stale()) == "0"
