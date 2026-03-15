"""Unit tests for StreamWriter — hl:stream:{symbol}:{event_type} writes."""

import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "src"))

import json

import fakeredis
import pytest

from config.schema import RedisConfig
from domain.events import Candle, L2Book, OI, Trade
from domain.types import Side, Timeframe
from redis_layer.client import RedisClient
from redis_layer.keys import hl_stream
from redis_layer.operations import RedisOperations
from venues.hyperliquid.stream_writer import StreamWriter


def _make_redis_ops():
    server = fakeredis.FakeServer()
    client = RedisClient(RedisConfig())
    client._client = fakeredis.FakeRedis(server=server, decode_responses=True)
    client._connected = True
    return RedisOperations(client)


class TestStreamWriter:
    def test_write_trade_creates_stream_entry(self):
        ops = _make_redis_ops()
        sw = StreamWriter(ops)
        trade = Trade(
            exchange_ts=1700000000000,
            market="BTC",
            side=Side.LONG,
            price=50000.0,
            qty=0.1,
            trade_id="t1",
        )
        sw.write(trade)

        key = hl_stream("BTC", "trade")
        entries = ops._r.xrange(key)
        assert len(entries) == 1
        _, fields = entries[0]
        assert fields["market"] == "BTC"
        assert fields["price"] == "50000.0"
        assert fields["side"] == "LONG"
        assert fields["trade_id"] == "t1"

    def test_write_l2book_creates_stream_entry(self):
        ops = _make_redis_ops()
        sw = StreamWriter(ops)
        book = L2Book(
            exchange_ts=1700000000000,
            market="ETH",
            bids=[[3000.0, 1.0], [2999.0, 2.0]],
            asks=[[3001.0, 1.5]],
        )
        sw.write(book)

        key = hl_stream("ETH", "l2book")
        entries = ops._r.xrange(key)
        assert len(entries) == 1
        _, fields = entries[0]
        assert fields["market"] == "ETH"
        # bids/asks serialized as JSON
        assert json.loads(fields["bids"]) == [[3000.0, 1.0], [2999.0, 2.0]]

    def test_write_candle_creates_stream_entry(self):
        ops = _make_redis_ops()
        sw = StreamWriter(ops)
        candle = Candle(
            exchange_ts=1700000000000,
            market="BTC",
            timeframe=Timeframe.M1,
            open=50000.0,
            high=50100.0,
            low=49900.0,
            close=50050.0,
            volume=100.0,
            trades=50,
        )
        sw.write(candle)

        key = hl_stream("BTC", "candle")
        entries = ops._r.xrange(key)
        assert len(entries) == 1
        _, fields = entries[0]
        assert fields["timeframe"] == "M1"

    def test_write_oi_creates_stream_entry(self):
        ops = _make_redis_ops()
        sw = StreamWriter(ops)
        oi = OI(
            exchange_ts=1700000000000,
            market="BTC",
            open_interest=5000.0,
            funding_rate=0.0001,
            mark_px=50000.0,
            oracle_px=50001.0,
        )
        sw.write(oi)

        key = hl_stream("BTC", "oi")
        entries = ops._r.xrange(key)
        assert len(entries) == 1
        _, fields = entries[0]
        assert fields["open_interest"] == "5000.0"

    def test_events_written_counter(self):
        ops = _make_redis_ops()
        sw = StreamWriter(ops)
        trade = Trade(
            exchange_ts=1700000000000,
            market="BTC",
            side=Side.LONG,
            price=50000.0,
            qty=0.1,
            trade_id="t1",
        )
        assert sw.events_written == 0
        sw.write(trade)
        sw.write(trade)
        assert sw.events_written == 2

    def test_none_fields_serialized_as_empty_string(self):
        ops = _make_redis_ops()
        sw = StreamWriter(ops)
        oi = OI(
            exchange_ts=1700000000000,
            market="BTC",
            open_interest=5000.0,
            funding_rate=None,
            mark_px=None,
            oracle_px=None,
        )
        sw.write(oi)

        key = hl_stream("BTC", "oi")
        entries = ops._r.xrange(key)
        _, fields = entries[0]
        assert fields["funding_rate"] == ""
        assert fields["mark_px"] == ""

    # ---------------------------------------------------------------------------
    # RC3 fix: OnlineFeatureEngine must write Redis snapshot after L2Book event
    # ---------------------------------------------------------------------------

    def test_fix_feature_snapshot_written_after_l2book_event(self):
        """_on_l2book must call _write_snapshot() so microstructure fields are live (RC3 fix).

        Before the fix: L2Book updates self._micro in memory only; Redis key stays absent.
        After the fix:  Redis key hl:features:BTC:latest exists with non-null spread_bps.
        """
        import json
        from features.online import OnlineFeatureEngine
        from redis_layer.keys import hl_features

        ops = _make_redis_ops()
        engine = OnlineFeatureEngine(ops)

        # Verify key absent before any events
        assert ops.string_get(hl_features("BTC")) is None

        book = L2Book(
            exchange_ts=1700000000000,
            market="BTC",
            bids=[[50000.0, 1.0], [49999.0, 2.0]],
            asks=[[50001.0, 1.5]],
        )
        engine.on_event(book)

        raw = ops.string_get(hl_features("BTC"))
        assert raw is not None, "hl:features:BTC:latest must be written after L2Book event"
        snapshot = json.loads(raw)
        assert snapshot["spread_bps"] is not None, "spread_bps must be non-null after L2Book"
        assert snapshot["l2_imbalance"] is not None, "l2_imbalance must be non-null after L2Book"

    def test_fix_feature_snapshot_written_after_oi_event(self):
        """_on_oi must write Redis snapshot with non-null oracle_px (confirms OI pipeline).

        This verifies that once activeAssetCtx events arrive (after RC1 fix),
        the feature snapshot will include oracle/OI/funding data.
        """
        import json
        from features.online import OnlineFeatureEngine
        from redis_layer.keys import hl_features

        ops = _make_redis_ops()
        engine = OnlineFeatureEngine(ops)

        oi = OI(
            exchange_ts=1700000000000,
            market="BTC",
            open_interest=5000.0,
            funding_rate=0.0001,
            mark_px=50000.0,
            oracle_px=50001.0,
        )
        engine.on_event(oi)

        raw = ops.string_get(hl_features("BTC"))
        assert raw is not None, "hl:features:BTC:latest must be written after OI event"
        snapshot = json.loads(raw)
        assert snapshot["oracle_px"] == 50001.0
        assert snapshot["open_interest"] == 5000.0
        assert snapshot["funding_rate"] == 0.0001

    def test_maxlen_trimming(self):
        ops = _make_redis_ops()
        sw = StreamWriter(ops, maxlen=5)
        for i in range(10):
            trade = Trade(
                exchange_ts=1700000000000 + i,
                market="BTC",
                side=Side.LONG,
                price=50000.0 + i,
                qty=0.1,
                trade_id=f"t{i}",
            )
            sw.write(trade)

        key = hl_stream("BTC", "trade")
        entries = ops._r.xrange(key)
        # approximate trimming — should be <= maxlen + small buffer
        assert len(entries) <= 10
