"""Tests for HLOrderRequest — request body parsed by POST /hl/orders."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from dashboard_api.models.hl_request_models import HLOrderRequest


_VALID_MARKET = {
    "symbol": "BTC",
    "side": "buy",
    "orderType": "market",
    "size": 0.05,
    "leverage": 3,
    "mode": "paper",
}

_VALID_LIMIT = {
    "symbol": "ETH",
    "side": "sell",
    "orderType": "limit",
    "size": 0.10,
    "leverage": 1.0,
    "mode": "paper",
    "limitPrice": 2100.0,
}


class TestHLOrderRequest:
    def test_parses_valid_market_order(self) -> None:
        order = HLOrderRequest.model_validate(_VALID_MARKET)
        assert order.symbol == "BTC"
        assert order.side == "buy"
        assert order.orderType == "market"
        assert order.size == 0.05
        assert order.leverage == 3.0
        assert order.mode == "paper"
        assert order.limitPrice is None

    def test_parses_valid_limit_order(self) -> None:
        order = HLOrderRequest.model_validate(_VALID_LIMIT)
        assert order.orderType == "limit"
        assert order.limitPrice == 2100.0

    def test_round_trip_preserves_wire_shape(self) -> None:
        dumped = HLOrderRequest.model_validate(_VALID_MARKET).model_dump()
        assert dumped["symbol"] == _VALID_MARKET["symbol"]
        assert dumped["orderType"] == _VALID_MARKET["orderType"]
        assert "limitPrice" in dumped

    @pytest.mark.parametrize(
        "field, bad_value",
        [
            ("side", "hold"),
            ("orderType", "iceberg"),
            ("mode", "ghost"),
            ("size", 0),
            ("size", -0.5),
            ("leverage", 0),
            ("limitPrice", 0),
        ],
    )
    def test_rejects_invalid_value(self, field: str, bad_value: object) -> None:
        bad = dict(_VALID_LIMIT)
        bad[field] = bad_value
        with pytest.raises(ValidationError):
            HLOrderRequest.model_validate(bad)

    def test_leverage_defaults_to_one(self) -> None:
        minimal = {
            "symbol": "BTC",
            "side": "buy",
            "orderType": "market",
            "size": 0.05,
        }
        order = HLOrderRequest.model_validate(minimal)
        assert order.leverage == 1.0
        assert order.mode == "paper"
