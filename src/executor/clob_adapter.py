"""CLOB adapter: interface, paper (log only), mock for tests (SPEC-004 FR-03, FR-09)."""

import logging
import uuid
from abc import ABC, abstractmethod
from dataclasses import dataclass

logger = logging.getLogger(__name__)


@dataclass
class PlaceResult:
    """Result of a place_order call."""

    success: bool
    order_id: str | None = None
    error_message: str | None = None


class ClobAdapter(ABC):
    """Abstract CLOB adapter: place, cancel; paper and mock implement this."""

    @abstractmethod
    def place_order(
        self,
        market_id: str,
        direction: str,
        size: float,
        order_intent: str,
    ) -> PlaceResult:
        """Place order (or simulate). Returns success, order_id, error_message."""
        ...

    def cancel_order(self, order_id: str) -> bool:
        """Cancel order. Default: no-op (paper/mock)."""
        return True


class PaperClobAdapter(ClobAdapter):
    """Paper mode: log intent only; no network; no real submit (FR-09)."""

    def place_order(
        self,
        market_id: str,
        direction: str,
        size: float,
        order_intent: str,
    ) -> PlaceResult:
        logger.info(
            "[PaperCLOB] place_order intent: market_id=%s direction=%s size=%s order_intent=%s",
            market_id,
            direction,
            size,
            order_intent,
        )
        order_id = f"paper-{market_id}-{uuid.uuid4().hex[:8]}"
        return PlaceResult(success=True, order_id=order_id)


class MockClobAdapter(ClobAdapter):
    """Mock for tests: configurable success/failure and optional slippage reject."""

    def __init__(
        self,
        *,
        success: bool = True,
        reject_slippage: bool = False,
        slippage_pct: float = 0.0,
        max_slippage_pct: float = 0.01,
    ):
        self.success = success
        self.reject_slippage = reject_slippage
        self.slippage_pct = slippage_pct
        self.max_slippage_pct = max_slippage_pct

    def place_order(
        self,
        market_id: str,
        direction: str,
        size: float,
        order_intent: str,
    ) -> PlaceResult:
        if self.reject_slippage and self.slippage_pct > self.max_slippage_pct:
            return PlaceResult(
                success=False,
                error_message=f"slippage {self.slippage_pct} exceeds max {self.max_slippage_pct}",
            )
        if not self.success:
            return PlaceResult(success=False, error_message="mock failure")
        return PlaceResult(success=True, order_id=f"mock-{market_id}-{uuid.uuid4().hex[:8]}")
