"""Tests for HL account/position/order/fills response models."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from dashboard_api.models.hl_account_models import (
    HLAccountResponse,
    HLAccountState,
    HLFillRow,
    HLFillsResponse,
    HLFillsSummary,
    HLOpenOrder,
    HLOpenOrdersResponse,
    HLPositionState,
)


_VALID_POSITION = {
    "symbol": "BTC",
    "side": "long",
    "size": 0.1,
    "entryPrice": 65200.0,
    "markPrice": 65250.0,
    "unrealizedPnlUsd": 5.0,
    "unrealizedPnlPct": 0.0767,
    "marginUsedUsd": 6525.0,
    "leverage": 1.0,
    "lastUpdated": 1710000001000,
    "source": "hl_trade_log",
}

_VALID_ORDER = {
    "orderId": "manual_abc123",
    "symbol": "BTC",
    "side": "buy",
    "orderType": "market",
    "size": 0.05,
    "leverage": 3.0,
    "mode": "paper",
    "limitPrice": None,
    "status": "filled",
    "createdAt": 1710000000000,
    "updatedAt": 1710000000000,
    "executedPrice": 65250.0,
    "source": "dashboard_manual",
}

_VALID_ACCOUNT = {
    "symbol": "BTC",
    "paperMode": True,
    "liveModeEnabled": False,
    "equityUsd": 10005.0,
    "availableUsd": 3480.0,
    "marginUsedUsd": 6525.0,
    "unrealizedPnlUsd": 5.0,
    "realizedPnlUsd": 0.0,
    "openPositionCount": 1,
    "killSwitchActive": False,
    "automationStatus": "active",
}

_VALID_FILL = {
    "id": None,
    "trade_id": "hl_BTC_1",
    "ts": 1710000001000,
    "symbol": "BTC",
    "side": "BUY",
    "size": 0.1,
    "fill_px": 65200.0,
    "slippage_bps": 3.1,
    "setup_id": "hl_trend_continuation",
    "confidence": 0.77,
    "exchange_ts": 1710000000000,
    "capital_usd": 10000.0,
    "pnl_usd": None,
    "gross_pnl_usd": None,
    "fee_usd": None,
    "builder_fee_usd": None,
    "funding_usd": None,
    "net_pnl_usd": None,
    "accounting_source": None,
    "fee_token": None,
    "exchange_tid": None,
    "exchange_oid": None,
    "exchange_hash": None,
    "crossed": None,
    "liquidity_role": None,
    "raw_payload_json": None,
    "created_at": 1710000001.0,
    "pre_trade_context": None,
    "pre_trade_score": None,
    "pre_trade_blocked": 0,
    "pre_trade_block_reason": None,
}


class TestHLPositionState:
    def test_parses_long_position(self) -> None:
        position = HLPositionState.model_validate(_VALID_POSITION)
        assert position.side == "long"
        assert position.unrealizedPnlUsd == 5.0

    def test_round_trip(self) -> None:
        # A legacy 11-field snapshot still validates; its fields round-trip unchanged
        # and the additive Slice-A managed fields default to None.
        dumped = HLPositionState.model_validate(_VALID_POSITION).model_dump()
        assert {key: dumped[key] for key in _VALID_POSITION} == _VALID_POSITION
        assert dumped["stopPx"] is None
        assert dumped["rMultiple"] is None
        assert dumped["trailActive"] is None

    def test_managed_fields_round_trip(self) -> None:
        full = {
            **_VALID_POSITION, "stopPx": 64_800.0, "rDistance": 200.0,
            "lifecycle": "TRAILING", "rMultiple": 0.8, "trailActive": True,
        }
        dumped = HLPositionState.model_validate(full).model_dump()
        assert {key: dumped[key] for key in full} == full

    def test_tp_ladder_fields_survive_serialization(self) -> None:
        # Regression: the full scale-out ladder must survive model_validate rather than
        # be dropped as undeclared extras — else the terminal can only ever render TP1
        # and the operator never sees TP2/runner. (managed_fields emits these; the model
        # must declare them or Pydantic silently strips them on the way to the wire.)
        full = {
            **_VALID_POSITION, "targetPx": 64_214.5,
            "tpTargetsPx": [64_214.5, 64_516.0], "tpFractions": [0.4, 0.4],
            "tranchesFilled": 0, "runnerFraction": 0.2,
        }
        dumped = HLPositionState.model_validate(full).model_dump()
        assert dumped["tpTargetsPx"] == [64_214.5, 64_516.0]
        assert dumped["tpFractions"] == [0.4, 0.4]
        assert dumped["tranchesFilled"] == 0
        assert dumped["runnerFraction"] == 0.2

    def test_rejects_missing_required(self) -> None:
        bad = dict(_VALID_POSITION)
        del bad["entryPrice"]
        with pytest.raises(ValidationError):
            HLPositionState.model_validate(bad)


class TestHLOpenOrder:
    def test_parses_filled_order(self) -> None:
        order = HLOpenOrder.model_validate(_VALID_ORDER)
        assert order.status == "filled"
        assert order.executedPrice == 65250.0

    def test_parses_open_limit_order(self) -> None:
        payload = dict(_VALID_ORDER)
        payload["orderType"] = "limit"
        payload["status"] = "open"
        payload["limitPrice"] = 65000.0
        payload["executedPrice"] = None
        order = HLOpenOrder.model_validate(payload)
        assert order.status == "open"
        assert order.limitPrice == 65000.0
        assert order.executedPrice is None

    def test_round_trip(self) -> None:
        assert HLOpenOrder.model_validate(_VALID_ORDER).model_dump() == _VALID_ORDER


class TestHLOpenOrdersResponse:
    def test_parses_response(self) -> None:
        payload = {"orders": [_VALID_ORDER], "count": 1}
        response = HLOpenOrdersResponse.model_validate(payload)
        assert response.count == 1
        assert response.orders[0].orderId == "manual_abc123"

    def test_empty_orders(self) -> None:
        response = HLOpenOrdersResponse.model_validate({"orders": [], "count": 0})
        assert response.orders == []


class TestHLAccountState:
    def test_parses_account(self) -> None:
        account = HLAccountState.model_validate(_VALID_ACCOUNT)
        assert account.equityUsd == 10005.0
        assert account.paperMode is True

    def test_round_trip(self) -> None:
        assert HLAccountState.model_validate(_VALID_ACCOUNT).model_dump() == _VALID_ACCOUNT


class TestHLAccountResponse:
    def test_parses_response_with_position(self) -> None:
        payload = {
            "account": _VALID_ACCOUNT,
            "position": _VALID_POSITION,
            "systemStatus": {
                "automationStatus": "active",
                "paperMode": True,
                "liveModeEnabled": False,
                "stale": False,
                "hlFeedStale": False,
                "polyDataStale": False,
                "halted": False,
                "warning": None,
                "killSwitchActive": False,
                "circuitBreaker": {
                    "active": False,
                    "reason": None,
                    "consecutiveRejects": 0,
                },
                "metrics": {
                    "signalsTotal": 4,
                    "fillsTotal": 1,
                    "rejectsTotal": 0,
                    "feedLatencyMs": 1000,
                },
            },
        }
        response = HLAccountResponse.model_validate(payload)
        assert response.account.symbol == "BTC"
        assert response.position is not None
        assert response.position.side == "long"

    def test_position_can_be_null(self) -> None:
        payload = {
            "account": _VALID_ACCOUNT,
            "position": None,
            "systemStatus": {
                "automationStatus": "active",
                "paperMode": True,
                "liveModeEnabled": False,
                "stale": False,
                "hlFeedStale": False,
                "polyDataStale": False,
                "halted": False,
                "warning": None,
                "killSwitchActive": False,
                "circuitBreaker": {"active": False, "reason": None, "consecutiveRejects": 0},
                "metrics": {
                    "signalsTotal": 0,
                    "fillsTotal": 0,
                    "rejectsTotal": 0,
                    "feedLatencyMs": None,
                },
            },
        }
        response = HLAccountResponse.model_validate(payload)
        assert response.position is None


class TestHLFillRow:
    def test_parses_fill_redis_origin(self) -> None:
        row = HLFillRow.model_validate(_VALID_FILL)
        assert row.id is None
        assert row.trade_id == "hl_BTC_1"

    def test_parses_fill_db_origin(self) -> None:
        payload = dict(_VALID_FILL)
        payload["id"] = 42
        row = HLFillRow.model_validate(payload)
        assert row.id == 42

    def test_round_trip(self) -> None:
        assert HLFillRow.model_validate(_VALID_FILL).model_dump() == _VALID_FILL


class TestHLFillsResponse:
    def test_parses_list(self) -> None:
        response = HLFillsResponse.model_validate([_VALID_FILL])
        assert len(response.root) == 1
        assert response.root[0].trade_id == "hl_BTC_1"


class TestHLFillsSummary:
    def test_parses_summary(self) -> None:
        payload = {
            "total_fills": 1,
            "avg_slippage_bps": 3.1,
            "total_pnl_usd": None,
            "by_symbol": [{"symbol": "BTC", "fills": 1, "avg_slip": 3.1, "pnl": None}],
            "by_setup": [{"setup_id": "hl_trend_continuation", "fills": 1, "avg_slip": 3.1, "pnl": None}],
        }
        summary = HLFillsSummary.model_validate(payload)
        assert summary.total_fills == 1
        assert summary.by_symbol[0].symbol == "BTC"
        assert summary.by_setup[0].setup_id == "hl_trend_continuation"

    def test_empty_summary(self) -> None:
        payload = {
            "total_fills": 0,
            "avg_slippage_bps": None,
            "total_pnl_usd": None,
            "by_symbol": [],
            "by_setup": [],
        }
        summary = HLFillsSummary.model_validate(payload)
        assert summary.total_fills == 0
        assert summary.by_symbol == []
