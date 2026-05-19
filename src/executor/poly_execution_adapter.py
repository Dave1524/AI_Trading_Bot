"""Polymarket CLOB path behind the unified ExecutionAdapter protocol."""

from __future__ import annotations

from adapters.interfaces import ExecutionAdapter
from adapters.types import OrderResult, UnifiedOrder, UnifiedPosition
from executor.clob_adapter import ClobAdapter


class PolymarketExecutionAdapter:
    """Wraps ``ClobAdapter`` for ``UnifiedOrder`` / ``OrderResult`` (paper or live CLOB)."""

    def __init__(self, clob: ClobAdapter) -> None:
        self._clob = clob

    def submit_order(self, order: UnifiedOrder) -> OrderResult:
        if order.venue.strip().lower() != "polymarket":
            return OrderResult(
                filled=False,
                fill_price=None,
                size=0.0,
                reject_reason="wrong_venue",
            )
        pr = self._clob.place_order(
            order.symbol,
            order.direction,
            order.size,
            order.order_type,
        )
        if pr.success:
            fp = order.price if order.price and order.price > 0 else None
            return OrderResult(
                filled=True,
                fill_price=fp,
                size=order.size,
                reject_reason=None,
            )
        return OrderResult(
            filled=False,
            fill_price=None,
            size=0.0,
            reject_reason=(pr.error_message or "").strip() or "place_failed",
        )

    def cancel_order(self, order_id: str) -> bool:
        return self._clob.cancel_order(order_id)

    def get_positions(self) -> list[UnifiedPosition]:
        return []
