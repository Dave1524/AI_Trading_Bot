"""Unit tests for HL-PR-01: canonical domain event schemas (Pydantic v2).

Covers all 7 event types: Trade, L2Book, Candle, Funding, OI, Fill, OrderAck.
Each test verifies:
  - model_dump(mode="json") produces a JSON-serializable dict
  - Type.model_validate(obj.model_dump(mode="json")) == obj  (round-trip equality)
  - exchange_ts is int after reconstruction
  - Enum fields (Side, Timeframe) round-trip as correct enum types
"""

import json

import pytest

from domain.types import Side, Timeframe
from domain.events import Trade, L2Book, Candle, Funding, OI, Fill, OrderAck


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def assert_json_serializable(d: dict) -> None:
    """Raises if dict cannot be serialized to JSON."""
    json.dumps(d)  # will raise TypeError if any value is not serializable


# ---------------------------------------------------------------------------
# Side / Timeframe enum basics
# ---------------------------------------------------------------------------

class TestSide:
    def test_members_exist(self):
        assert Side.LONG is not None
        assert Side.SHORT is not None

    def test_values_are_strings(self):
        assert isinstance(Side.LONG.value, str)
        assert isinstance(Side.SHORT.value, str)
        assert Side.LONG.value == "LONG"
        assert Side.SHORT.value == "SHORT"

    def test_construct_from_string(self):
        assert Side("LONG") is Side.LONG
        assert Side("SHORT") is Side.SHORT


class TestTimeframe:
    def test_members_exist(self):
        assert Timeframe.M1 is not None
        assert Timeframe.M5 is not None
        assert Timeframe.M15 is not None

    def test_values(self):
        assert Timeframe.M1.value == "M1"
        assert Timeframe.M5.value == "M5"
        assert Timeframe.M15.value == "M15"

    def test_construct_from_string(self):
        assert Timeframe("M1") is Timeframe.M1
        assert Timeframe("M5") is Timeframe.M5
        assert Timeframe("M15") is Timeframe.M15


# ---------------------------------------------------------------------------
# Trade
# ---------------------------------------------------------------------------

class TestTrade:
    @pytest.fixture
    def obj(self):
        return Trade(
            exchange_ts=1700000000000,
            market="BTC",
            side=Side.LONG,
            price=42000.5,
            qty=0.01,
            trade_id="trade-abc-123",
        )

    def test_dump_json_serializable(self, obj):
        d = obj.model_dump(mode="json")
        assert_json_serializable(d)

    def test_round_trip_equality(self, obj):
        assert Trade.model_validate(obj.model_dump(mode="json")) == obj

    def test_exchange_ts_is_int(self, obj):
        reconstructed = Trade.model_validate(obj.model_dump(mode="json"))
        assert isinstance(reconstructed.exchange_ts, int)

    def test_side_round_trips_as_enum(self, obj):
        reconstructed = Trade.model_validate(obj.model_dump(mode="json"))
        assert isinstance(reconstructed.side, Side)
        assert reconstructed.side is Side.LONG

    def test_dump_side_is_string(self, obj):
        d = obj.model_dump(mode="json")
        assert d["side"] == "LONG"
        assert isinstance(d["side"], str)

    def test_short_side(self):
        t = Trade(
            exchange_ts=1700000000001,
            market="ETH",
            side=Side.SHORT,
            price=2500.0,
            qty=0.1,
            trade_id="t2",
        )
        rt = Trade.model_validate(t.model_dump(mode="json"))
        assert rt.side is Side.SHORT


# ---------------------------------------------------------------------------
# L2Book
# ---------------------------------------------------------------------------

class TestL2Book:
    @pytest.fixture
    def obj(self):
        return L2Book(
            exchange_ts=1700000001000,
            market="BTC",
            bids=[[42000.0, 1.5], [41999.0, 0.8]],
            asks=[[42001.0, 1.2], [42002.0, 2.0]],
        )

    def test_dump_json_serializable(self, obj):
        assert_json_serializable(obj.model_dump(mode="json"))

    def test_round_trip_equality(self, obj):
        assert L2Book.model_validate(obj.model_dump(mode="json")) == obj

    def test_exchange_ts_is_int(self, obj):
        assert isinstance(L2Book.model_validate(obj.model_dump(mode="json")).exchange_ts, int)

    def test_bids_asks_are_lists_not_tuples(self, obj):
        rt = L2Book.model_validate(obj.model_dump(mode="json"))
        assert isinstance(rt.bids, list)
        assert isinstance(rt.bids[0], list)
        assert isinstance(rt.asks, list)
        assert isinstance(rt.asks[0], list)

    def test_empty_book(self):
        book = L2Book(exchange_ts=1700000002000, market="ETH", bids=[], asks=[])
        rt = L2Book.model_validate(book.model_dump(mode="json"))
        assert rt == book


# ---------------------------------------------------------------------------
# Candle
# ---------------------------------------------------------------------------

class TestCandle:
    @pytest.fixture
    def obj(self):
        return Candle(
            exchange_ts=1700000003000,
            market="BTC",
            timeframe=Timeframe.M5,
            open=42000.0,
            high=42500.0,
            low=41800.0,
            close=42300.0,
            volume=150.25,
            trades=320,
        )

    def test_dump_json_serializable(self, obj):
        assert_json_serializable(obj.model_dump(mode="json"))

    def test_round_trip_equality(self, obj):
        assert Candle.model_validate(obj.model_dump(mode="json")) == obj

    def test_exchange_ts_is_int(self, obj):
        assert isinstance(Candle.model_validate(obj.model_dump(mode="json")).exchange_ts, int)

    def test_timeframe_round_trips_as_enum(self, obj):
        rt = Candle.model_validate(obj.model_dump(mode="json"))
        assert isinstance(rt.timeframe, Timeframe)
        assert rt.timeframe is Timeframe.M5

    def test_dump_timeframe_is_string(self, obj):
        d = obj.model_dump(mode="json")
        assert d["timeframe"] == "M5"
        assert isinstance(d["timeframe"], str)

    def test_all_timeframes(self):
        for tf in (Timeframe.M1, Timeframe.M5, Timeframe.M15):
            c = Candle(
                exchange_ts=1700000000000,
                market="ETH",
                timeframe=tf,
                open=2500.0,
                high=2510.0,
                low=2490.0,
                close=2505.0,
                volume=10.0,
                trades=50,
            )
            rt = Candle.model_validate(c.model_dump(mode="json"))
            assert rt.timeframe is tf

    def test_trades_is_int(self, obj):
        rt = Candle.model_validate(obj.model_dump(mode="json"))
        assert isinstance(rt.trades, int)


# ---------------------------------------------------------------------------
# Funding
# ---------------------------------------------------------------------------

class TestFunding:
    @pytest.fixture
    def obj(self):
        return Funding(
            exchange_ts=1700000004000,
            market="BTC",
            funding_rate=0.0001,
            premium=5.25,
        )

    def test_dump_json_serializable(self, obj):
        assert_json_serializable(obj.model_dump(mode="json"))

    def test_round_trip_equality(self, obj):
        assert Funding.model_validate(obj.model_dump(mode="json")) == obj

    def test_exchange_ts_is_int(self, obj):
        assert isinstance(Funding.model_validate(obj.model_dump(mode="json")).exchange_ts, int)

    def test_negative_funding(self):
        f = Funding(exchange_ts=1700000005000, market="ETH", funding_rate=-0.0002, premium=-3.1)
        assert Funding.model_validate(f.model_dump(mode="json")) == f


# ---------------------------------------------------------------------------
# OI
# ---------------------------------------------------------------------------

class TestOI:
    @pytest.fixture
    def obj(self):
        return OI(
            exchange_ts=1700000006000,
            market="BTC",
            open_interest=12345.67,
        )

    def test_dump_json_serializable(self, obj):
        assert_json_serializable(obj.model_dump(mode="json"))

    def test_round_trip_equality(self, obj):
        assert OI.model_validate(obj.model_dump(mode="json")) == obj

    def test_exchange_ts_is_int(self, obj):
        assert isinstance(OI.model_validate(obj.model_dump(mode="json")).exchange_ts, int)


# ---------------------------------------------------------------------------
# Fill
# ---------------------------------------------------------------------------

class TestFill:
    @pytest.fixture
    def obj(self):
        return Fill(
            exchange_ts=1700000007000,
            market="BTC",
            side=Side.SHORT,
            price=42100.0,
            qty=0.05,
            fee=0.21,
            order_id="ord-999",
            trade_id="fill-888",
        )

    def test_dump_json_serializable(self, obj):
        assert_json_serializable(obj.model_dump(mode="json"))

    def test_round_trip_equality(self, obj):
        assert Fill.model_validate(obj.model_dump(mode="json")) == obj

    def test_exchange_ts_is_int(self, obj):
        assert isinstance(Fill.model_validate(obj.model_dump(mode="json")).exchange_ts, int)

    def test_side_round_trips_as_enum(self, obj):
        rt = Fill.model_validate(obj.model_dump(mode="json"))
        assert isinstance(rt.side, Side)
        assert rt.side is Side.SHORT

    def test_dump_side_is_string(self, obj):
        d = obj.model_dump(mode="json")
        assert d["side"] == "SHORT"


# ---------------------------------------------------------------------------
# OrderAck
# ---------------------------------------------------------------------------

class TestOrderAck:
    @pytest.fixture
    def obj_no_error(self):
        return OrderAck(
            exchange_ts=1700000008000,
            market="ETH",
            order_id="ord-777",
            side=Side.LONG,
            price=2500.0,
            qty=0.5,
            status="open",
            error=None,
        )

    @pytest.fixture
    def obj_with_error(self):
        return OrderAck(
            exchange_ts=1700000009000,
            market="ETH",
            order_id="ord-666",
            side=Side.SHORT,
            price=2510.0,
            qty=1.0,
            status="rejected",
            error="insufficient margin",
        )

    def test_dump_json_serializable_no_error(self, obj_no_error):
        assert_json_serializable(obj_no_error.model_dump(mode="json"))

    def test_dump_json_serializable_with_error(self, obj_with_error):
        assert_json_serializable(obj_with_error.model_dump(mode="json"))

    def test_round_trip_no_error(self, obj_no_error):
        assert OrderAck.model_validate(obj_no_error.model_dump(mode="json")) == obj_no_error

    def test_round_trip_with_error(self, obj_with_error):
        assert OrderAck.model_validate(obj_with_error.model_dump(mode="json")) == obj_with_error

    def test_exchange_ts_is_int(self, obj_no_error):
        assert isinstance(OrderAck.model_validate(obj_no_error.model_dump(mode="json")).exchange_ts, int)

    def test_side_round_trips_as_enum(self, obj_no_error):
        rt = OrderAck.model_validate(obj_no_error.model_dump(mode="json"))
        assert isinstance(rt.side, Side)
        assert rt.side is Side.LONG

    def test_error_none_round_trips(self, obj_no_error):
        rt = OrderAck.model_validate(obj_no_error.model_dump(mode="json"))
        assert rt.error is None

    def test_error_string_round_trips(self, obj_with_error):
        rt = OrderAck.model_validate(obj_with_error.model_dump(mode="json"))
        assert rt.error == "insufficient margin"

    def test_dump_side_is_string(self, obj_no_error):
        d = obj_no_error.model_dump(mode="json")
        assert d["side"] == "LONG"
        assert isinstance(d["side"], str)
