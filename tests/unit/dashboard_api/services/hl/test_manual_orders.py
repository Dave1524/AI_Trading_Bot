"""Tests for dashboard_api.services.hl.manual_orders.ManualOrderStore."""

from __future__ import annotations

import threading
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException

from dashboard_api.models.hl_request_models import HLOrderRequest
from dashboard_api.services.hl.manual_orders import ManualOrderStore


def _market_order(symbol: str = "BTC") -> HLOrderRequest:
    return HLOrderRequest(
        symbol=symbol,
        side="buy",
        orderType="market",
        size=0.05,
        leverage=3,
        mode="paper",
    )


def _limit_order(symbol: str = "BTC", limit_price: float = 60_000.0) -> HLOrderRequest:
    return HLOrderRequest(
        symbol=symbol,
        side="sell",
        orderType="limit",
        size=0.01,
        leverage=1,
        mode="paper",
        limitPrice=limit_price,
    )


class TestManualOrderStoreAdd:
    def test_market_order_fills_immediately(self) -> None:
        store = ManualOrderStore()
        order = _market_order()
        result = store.add(order, "BTC", market_price=65_000.0, halted=False, halt_warning=None, now_ms=1_000)
        assert result.status == "filled"
        assert result.executedPrice == 65_000.0

    def test_market_order_stays_open_when_no_price(self) -> None:
        store = ManualOrderStore()
        order = _market_order()
        result = store.add(order, "BTC", market_price=None, halted=False, halt_warning=None, now_ms=1_000)
        assert result.status == "open"
        assert result.executedPrice is None

    def test_limit_order_stays_open(self) -> None:
        store = ManualOrderStore()
        order = _limit_order()
        result = store.add(order, "BTC", market_price=65_000.0, halted=False, halt_warning=None, now_ms=1_000)
        assert result.status == "open"

    def test_live_mode_rejected(self) -> None:
        store = ManualOrderStore()
        live_order = HLOrderRequest(symbol="BTC", side="buy", orderType="market", size=0.1, leverage=1, mode="live")
        with pytest.raises(HTTPException) as exc_info:
            store.add(live_order, "BTC", market_price=65_000.0, halted=False, halt_warning=None, now_ms=1_000)
        assert exc_info.value.status_code == 400

    def test_halted_system_rejected_with_409(self) -> None:
        store = ManualOrderStore()
        order = _market_order()
        with pytest.raises(HTTPException) as exc_info:
            store.add(order, "BTC", market_price=65_000.0, halted=True, halt_warning="kill switch", now_ms=1_000)
        assert exc_info.value.status_code == 409
        assert "kill switch" in exc_info.value.detail

    def test_limit_order_without_price_rejected(self) -> None:
        store = ManualOrderStore()
        no_price = HLOrderRequest(symbol="BTC", side="buy", orderType="limit", size=0.1, leverage=1, mode="paper")
        with pytest.raises(HTTPException) as exc_info:
            store.add(no_price, "BTC", market_price=None, halted=False, halt_warning=None, now_ms=1_000)
        assert exc_info.value.status_code == 422

    def test_symbol_matches_normalized(self) -> None:
        store = ManualOrderStore()
        result = store.add(_market_order("eth"), "ETH", market_price=2_000.0, halted=False, halt_warning=None, now_ms=1)
        assert result.symbol == "ETH"


class TestManualOrderStoreList:
    def test_list_all_orders(self) -> None:
        store = ManualOrderStore()
        store.add(_market_order("BTC"), "BTC", market_price=65_000.0, halted=False, halt_warning=None, now_ms=1)
        store.add(_market_order("ETH"), "ETH", market_price=2_000.0, halted=False, halt_warning=None, now_ms=2)
        assert len(store.list()) == 2

    def test_list_filters_by_symbol(self) -> None:
        store = ManualOrderStore()
        store.add(_market_order("BTC"), "BTC", market_price=65_000.0, halted=False, halt_warning=None, now_ms=1)
        store.add(_market_order("ETH"), "ETH", market_price=2_000.0, halted=False, halt_warning=None, now_ms=2)
        btc_orders = store.list(symbol="BTC")
        assert all(o.symbol == "BTC" for o in btc_orders)
        assert len(btc_orders) == 1

    def test_list_open_filters_by_status(self) -> None:
        store = ManualOrderStore()
        filled = store.add(_market_order("BTC"), "BTC", market_price=65_000.0, halted=False, halt_warning=None, now_ms=1)
        # Add a limit order that stays open
        store.add(_limit_order("ETH"), "ETH", market_price=2_000.0, halted=False, halt_warning=None, now_ms=2)
        open_orders = store.list_open()
        # Market BTC is filled; limit ETH is open
        assert not any(o.orderId == filled.orderId for o in open_orders)
        assert len(open_orders) == 1


class TestManualOrderStoreCancel:
    def test_cancel_resting_order(self) -> None:
        store = ManualOrderStore()
        order = store.add(_limit_order(), "BTC", market_price=None, halted=False, halt_warning=None, now_ms=1)
        cancelled = store.cancel(order.orderId, now_ms=2)
        assert cancelled.status == "cancelled"
        assert cancelled.updatedAt == 2

    def test_cancel_unknown_raises_value_error(self) -> None:
        store = ManualOrderStore()
        with pytest.raises(ValueError, match="not found"):
            store.cancel("nonexistent_id", now_ms=1)

    def test_cancel_already_terminal_raises_409(self) -> None:
        store = ManualOrderStore()
        order = store.add(_market_order(), "BTC", market_price=65_000.0, halted=False, halt_warning=None, now_ms=1)
        with pytest.raises(HTTPException) as exc_info:
            store.cancel(order.orderId, now_ms=2)
        assert exc_info.value.status_code == 409


class TestManualOrderStoreThreadSafety:
    def test_concurrent_add_and_list(self) -> None:
        store = ManualOrderStore()
        errors: list[Exception] = []

        def _add():
            try:
                for i in range(10):
                    store.add(_market_order(), "BTC", market_price=float(i), halted=False, halt_warning=None, now_ms=i)
            except Exception as exc:
                errors.append(exc)

        def _list():
            try:
                for _ in range(20):
                    store.list()
            except Exception as exc:
                errors.append(exc)

        threads = [threading.Thread(target=_add), threading.Thread(target=_list)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        assert errors == []
