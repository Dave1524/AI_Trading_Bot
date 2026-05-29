"""HL manual paper-order book — process-local order state + create/cancel/list.

Owns the in-process manual order store (a module-level dict guarded by a lock),
exactly as the route module did before extraction. State is intentionally NOT
migrated to Redis: it stays one-instance-per-process so the SSE snapshot, the
open-orders route, and create/cancel all read the same dict (behavior preserved).

create_order / cancel_order raise fastapi.HTTPException with the same status
codes + detail strings as the original handlers; FastAPI propagates these when
raised from a service called inside a route handler.
"""

from __future__ import annotations

import uuid
from threading import Lock
from typing import Any

from fastapi import HTTPException

from dashboard_api.models.hl_account_models import HLOpenOrder
from dashboard_api.models.hl_request_models import HLOrderRequest

_MANUAL_ORDERS: dict[str, dict[str, Any]] = {}
_MANUAL_ORDERS_LOCK = Lock()


def list_orders(symbol: str | None = None) -> list[dict[str, Any]]:
    """All manual orders (newest-first), optionally filtered to one symbol."""
    with _MANUAL_ORDERS_LOCK:
        orders = list(_MANUAL_ORDERS.values())
    if symbol:
        orders = [order for order in orders if order["symbol"] == symbol]
    orders.sort(key=lambda order: order["updatedAt"], reverse=True)
    return orders


def open_orders(symbol: str | None = None) -> list[dict[str, Any]]:
    """Manual orders still resting (status in {open, pending})."""
    return [order for order in list_orders(symbol) if order["status"] in {"open", "pending"}]


def create_order(
    order: HLOrderRequest,
    symbol: str,
    market_price: float | None,
    halted: bool,
    halt_warning: str | None,
    now_ms: int,
) -> HLOpenOrder:
    """Place a manual paper order; market orders fill at market_price when available."""
    if order.mode == "live":
        raise HTTPException(status_code=400, detail="Live manual orders are not enabled")
    if halted:
        raise HTTPException(status_code=409, detail=halt_warning or "System halted")
    if order.orderType == "limit" and order.limitPrice is None:
        raise HTTPException(status_code=422, detail="limitPrice is required for limit orders")
    status = "filled" if order.orderType == "market" and market_price is not None else "open"
    executed_price = market_price if status == "filled" else None
    order_record = {
        "orderId": f"manual_{uuid.uuid4().hex[:12]}",
        "symbol": symbol,
        "side": order.side,
        "orderType": order.orderType,
        "size": order.size,
        "leverage": order.leverage,
        "mode": order.mode,
        "limitPrice": order.limitPrice,
        "status": status,
        "createdAt": now_ms,
        "updatedAt": now_ms,
        "executedPrice": executed_price,
        "source": "dashboard_manual",
    }
    with _MANUAL_ORDERS_LOCK:
        _MANUAL_ORDERS[order_record["orderId"]] = order_record
    return HLOpenOrder.model_validate(order_record)


def cancel_order(order_id: str, now_ms: int) -> HLOpenOrder:
    """Cancel a resting manual order; 404 if missing, 409 if already terminal."""
    with _MANUAL_ORDERS_LOCK:
        order = _MANUAL_ORDERS.get(order_id)
        if order is None:
            raise HTTPException(status_code=404, detail=f"Order {order_id!r} not found")
        if order["status"] not in {"open", "pending"}:
            raise HTTPException(status_code=409, detail=f"Order {order_id!r} is already {order['status']}")
        order["status"] = "cancelled"
        order["updatedAt"] = now_ms
        _MANUAL_ORDERS[order_id] = order
        return HLOpenOrder.model_validate(order)
