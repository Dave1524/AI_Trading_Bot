"""VenueExecutionRouter — Unified Agents Phase 5."""

from adapters.interfaces import ExecutionAdapter
from adapters.types import OrderResult, UnifiedOrder, UnifiedPosition
from adapters.venue_router import VenueExecutionRouter


class _OkAdapter:
    def submit_order(self, order: UnifiedOrder) -> OrderResult:
        return OrderResult(
            filled=True,
            fill_price=100.0,
            size=order.size,
            reject_reason=None,
        )

    def cancel_order(self, order_id: str) -> bool:
        return True

    def get_positions(self) -> list[UnifiedPosition]:
        return []


def test_router_venue_disabled():
    r = VenueExecutionRouter(["polymarket"])
    r.register("polymarket", _OkAdapter())
    out = r.submit(
        UnifiedOrder(
            venue="hyperliquid",
            symbol="BTC",
            direction="LONG",
            size=1.0,
            price=1.0,
            order_type="taker",
            signal_id="x",
        )
    )
    assert out.filled is False
    assert out.reject_reason == "venue_disabled"


def test_router_no_adapter():
    r = VenueExecutionRouter(["polymarket", "hyperliquid"])
    r.register("polymarket", _OkAdapter())
    out = r.submit(
        UnifiedOrder(
            venue="hyperliquid",
            symbol="BTC",
            direction="LONG",
            size=1.0,
            price=1.0,
            order_type="taker",
            signal_id="x",
        )
    )
    assert out.filled is False
    assert out.reject_reason == "no_adapter"


def test_router_delegates():
    r = VenueExecutionRouter(["Polymarket"])
    r.register("polymarket", _OkAdapter())
    out = r.submit(
        UnifiedOrder(
            venue="polymarket",
            symbol="m1",
            direction="YES",
            size=2.0,
            price=0.5,
            order_type="MAKER_LIMIT",
            signal_id="m1",
        )
    )
    assert out.filled is True
    assert out.size == 2.0


def test_router_isinstance_execution_adapter():
    assert isinstance(_OkAdapter(), ExecutionAdapter)
