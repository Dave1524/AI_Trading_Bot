"""HL manual paper-order book — process-local order state + create/cancel/list.

Owns the in-process manual order store (a module-level dict guarded by a lock),
exactly as the route module did before extraction. State is intentionally NOT
migrated to Redis: it stays one-instance-per-process so the SSE snapshot, the
open-orders route, and create/cancel all read the same dict (behavior preserved).

`ManualOrderStore` is the class-based encapsulation of that dict, injectable via
FastAPI `Depends`. The module-level helpers (`list_orders`, `open_orders`,
`create_order`, `cancel_order`) delegate to the process singleton and remain for
backward compat (terminal.py imports `list_orders`).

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


class ManualOrderStore:
    """Thread-safe in-process store for manual paper orders.

    One instance per process (injected via deps.get_manual_order_store which is
    @lru_cache'd) so bootstrap, open-orders, create, and cancel all share state.
    """

    def __init__(self) -> None:
        self._orders: dict[str, dict[str, Any]] = {}
        self._lock = Lock()

    # ------------------------------------------------------------------ #
    # Queries                                                              #
    # ------------------------------------------------------------------ #

    def list(self, symbol: str | None = None) -> list[HLOpenOrder]:
        """All manual orders (newest-first), optionally filtered to one symbol."""
        with self._lock:
            orders = list(self._orders.values())
        if symbol:
            orders = [o for o in orders if o["symbol"] == symbol]
        orders.sort(key=lambda o: o["updatedAt"], reverse=True)
        return [HLOpenOrder.model_validate(o) for o in orders]

    def list_open(self, symbol: str | None = None) -> list[HLOpenOrder]:
        """Manual orders still resting (status in {open, pending})."""
        return [o for o in self.list(symbol) if o.status in {"open", "pending"}]

    # ------------------------------------------------------------------ #
    # Mutations                                                            #
    # ------------------------------------------------------------------ #

    def add(
        self,
        request: HLOrderRequest,
        symbol: str,
        market_price: float | None,
        halted: bool,
        halt_warning: str | None,
        now_ms: int,
    ) -> HLOpenOrder:
        """Place a manual paper order; market orders fill at market_price when available."""
        if request.mode == "live":
            raise HTTPException(status_code=400, detail="Live manual orders are not enabled")
        if halted:
            raise HTTPException(status_code=409, detail=halt_warning or "System halted")
        if request.orderType == "limit" and request.limitPrice is None:
            raise HTTPException(status_code=422, detail="limitPrice is required for limit orders")
        status = "filled" if request.orderType == "market" and market_price is not None else "open"
        executed_price = market_price if status == "filled" else None
        record: dict[str, Any] = {
            "orderId": f"manual_{uuid.uuid4().hex[:12]}",
            "symbol": symbol,
            "side": request.side,
            "orderType": request.orderType,
            "size": request.size,
            "leverage": request.leverage,
            "mode": request.mode,
            "limitPrice": request.limitPrice,
            "status": status,
            "createdAt": now_ms,
            "updatedAt": now_ms,
            "executedPrice": executed_price,
            "source": "dashboard_manual",
        }
        with self._lock:
            self._orders[record["orderId"]] = record
        return HLOpenOrder.model_validate(record)

    def cancel(self, order_id: str, now_ms: int) -> HLOpenOrder:
        """Cancel a resting manual order; raises ValueError if unknown."""
        with self._lock:
            order = self._orders.get(order_id)
            if order is None:
                raise ValueError(f"Order {order_id!r} not found")
            if order["status"] not in {"open", "pending"}:
                raise HTTPException(
                    status_code=409,
                    detail=f"Order {order_id!r} is already {order['status']}",
                )
            order["status"] = "cancelled"
            order["updatedAt"] = now_ms
            self._orders[order_id] = order
            return HLOpenOrder.model_validate(order)


# ---------------------------------------------------------------------------
# Module-level process singleton (used by terminal.py and legacy callers).
# New code should prefer deps.get_manual_order_store() + Depends injection.
# ---------------------------------------------------------------------------

_STORE = ManualOrderStore()


def list_orders(symbol: str | None = None) -> list[dict[str, Any]]:
    """All manual orders (newest-first), optionally filtered to one symbol (raw dicts)."""
    with _STORE._lock:
        orders = list(_STORE._orders.values())
    if symbol:
        orders = [o for o in orders if o["symbol"] == symbol]
    orders.sort(key=lambda o: o["updatedAt"], reverse=True)
    return orders


def open_orders(symbol: str | None = None) -> list[dict[str, Any]]:
    """Manual orders still resting (status in {open, pending})."""
    return [o for o in list_orders(symbol) if o["status"] in {"open", "pending"}]


def create_order(
    order: HLOrderRequest,
    symbol: str,
    market_price: float | None,
    halted: bool,
    halt_warning: str | None,
    now_ms: int,
) -> HLOpenOrder:
    """Place a manual paper order using the process singleton store."""
    return _STORE.add(order, symbol, market_price, halted, halt_warning, now_ms)


def cancel_order(order_id: str, now_ms: int) -> HLOpenOrder:
    """Cancel a resting manual order using the process singleton store."""
    try:
        return _STORE.cancel(order_id, now_ms)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
