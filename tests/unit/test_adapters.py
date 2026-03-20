"""Unified agents Phase 1: neutral adapter package (Protocols + types)."""

from pathlib import Path

import pytest

from adapters.interfaces import (
    ExecutionAdapter,
    MarketListSource,
    RiskSource,
    SignalSource,
)
from adapters.types import (
    OrderResult,
    RiskDecision,
    UnifiedOrder,
    UnifiedPosition,
    UnifiedSignal,
)


def test_import_interfaces():
    assert MarketListSource is not None
    assert SignalSource is not None
    assert RiskSource is not None
    assert ExecutionAdapter is not None


def test_import_types():
    assert UnifiedSignal is not None
    assert UnifiedPosition is not None
    assert RiskDecision is not None
    assert UnifiedOrder is not None
    assert OrderResult is not None


def test_unified_signal_frozen():
    s = UnifiedSignal(
        venue="polymarket",
        symbol="BTC",
        direction="YES",
        confidence=0.7,
        price=0.5,
        size=10.0,
        setup_id="x",
        timestamp_ms=1,
    )
    with pytest.raises(Exception):
        s.confidence = 0.8  # type: ignore[misc]


def test_execution_adapter_runtime_check():
    class Impl:
        def submit_order(self, order: UnifiedOrder) -> OrderResult:
            return OrderResult(
                filled=False,
                fill_price=None,
                size=0.0,
                reject_reason="noop",
            )

        def cancel_order(self, order_id: str) -> bool:
            return False

        def get_positions(self) -> list[UnifiedPosition]:
            return []

    assert isinstance(Impl(), ExecutionAdapter)


def test_adapters_track_boundary_no_contracts_or_hl():
    root = Path(__file__).resolve().parents[2]
    adapters_dir = root / "src" / "adapters"
    for path in sorted(adapters_dir.rglob("*.py")):
        for line in path.read_text(encoding="utf-8").splitlines():
            s = line.strip()
            if not s or s.startswith("#"):
                continue
            assert not s.startswith("from contracts"), f"{path}: {line!r}"
            assert not s.startswith("import contracts"), f"{path}: {line!r}"
            assert not s.startswith("from venues.hyperliquid"), f"{path}: {line!r}"
            assert not s.startswith("import venues.hyperliquid"), f"{path}: {line!r}"
