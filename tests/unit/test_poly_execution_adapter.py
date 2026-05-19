"""PolymarketExecutionAdapter — Unified Agents Phase 5."""

from adapters.types import UnifiedOrder
from executor.clob_adapter import MockClobAdapter, PlaceResult
from executor.poly_execution_adapter import PolymarketExecutionAdapter


def test_poly_adapter_success():
    clob = MockClobAdapter(success=True)
    ad = PolymarketExecutionAdapter(clob)
    o = UnifiedOrder(
        venue="polymarket",
        symbol="mid",
        direction="YES",
        size=10.0,
        price=0.55,
        order_type="MAKER_LIMIT",
        signal_id="mid",
    )
    r = ad.submit_order(o)
    assert r.filled is True
    assert r.size == 10.0
    assert r.reject_reason is None


def test_poly_adapter_failure():
    clob = MockClobAdapter(success=False)
    ad = PolymarketExecutionAdapter(clob)
    o = UnifiedOrder(
        venue="polymarket",
        symbol="mid",
        direction="YES",
        size=10.0,
        price=0.55,
        order_type="MAKER_LIMIT",
        signal_id="mid",
    )
    r = ad.submit_order(o)
    assert r.filled is False
    assert r.reject_reason == "mock failure"


def test_poly_adapter_wrong_venue():
    clob = MockClobAdapter(success=True)
    ad = PolymarketExecutionAdapter(clob)
    o = UnifiedOrder(
        venue="hyperliquid",
        symbol="BTC",
        direction="LONG",
        size=1.0,
        price=100.0,
        order_type="taker",
        signal_id="x",
    )
    r = ad.submit_order(o)
    assert r.filled is False
    assert r.reject_reason == "wrong_venue"
