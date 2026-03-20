"""Protocol interfaces for unified venue adapters."""

from typing import Protocol, runtime_checkable

from .types import OrderResult, RiskDecision, UnifiedOrder, UnifiedPosition, UnifiedSignal


@runtime_checkable
class MarketListSource(Protocol):
    def get_active_ids(self) -> list[str]: ...


@runtime_checkable
class SignalSource(Protocol):
    def get_signals(self) -> list[UnifiedSignal]: ...


@runtime_checkable
class RiskSource(Protocol):
    def get_risk_state(self) -> RiskDecision: ...


@runtime_checkable
class ExecutionAdapter(Protocol):
    def submit_order(self, order: UnifiedOrder) -> OrderResult: ...

    def cancel_order(self, order_id: str) -> bool: ...

    def get_positions(self) -> list[UnifiedPosition]: ...
