"""Tests for HL terminal-domain response models — signals, events, system status, snapshot, hints."""

from __future__ import annotations

import pytest
from pydantic import TypeAdapter, ValidationError

from dashboard_api.models.hl_terminal_models import (
    HLChartMarker,
    HLCircuitBreaker,
    HLEventLogEntry,
    HLEventLogResponse,
    HLMetaResponse,
    HLSignalMetrics,
    HLSignalSummary,
    HLSnapshotResponse,
    HLStatusResponse,
    HLSystemMetrics,
    HLSystemStatus,
    HLTerminalHint,
    HLTerminalHintFillsOnOtherSymbols,
    HLTerminalHintStaleFeatures,
    HLTerminalHintStaleSignal,
)


_SYSTEM_STATUS = {
    "automationStatus": "active",
    "paperMode": True,
    "liveModeEnabled": False,
    "stale": False,
    "hlFeedStale": False,
    "polyDataStale": False,
    "halted": False,
    "paused": False,
    "warning": None,
    "killSwitchActive": False,
    "circuitBreaker": {"active": False, "reason": None, "consecutiveRejects": 0},
    "metrics": {
        "signalsTotal": 4,
        "fillsTotal": 1,
        "rejectsTotal": 0,
        "feedLatencyMs": 1000,
    },
}

_SIGNAL = {
    "setupId": "hl_trend_continuation",
    "side": "buy",
    "confidence": 0.77,
    "signalAgeSec": 12.5,
    "feedLatencyMs": 1000,
    "riskState": "ready",
    "executionStatus": "monitoring",
    "regime": "trend",
    "metrics": {
        "spreadBps": 2.8,
        "l2Imbalance": 0.24,
        "riskUtilizationPct": 0.0,
        "executionQueue": 0,
    },
}


class TestHLCircuitBreaker:
    def test_parses(self) -> None:
        cb = HLCircuitBreaker.model_validate(
            {"active": True, "reason": "consecutive_rejects", "consecutiveRejects": 5}
        )
        assert cb.active is True
        assert cb.consecutiveRejects == 5


class TestHLSystemMetrics:
    def test_parses(self) -> None:
        metrics = HLSystemMetrics.model_validate(
            {"signalsTotal": 4, "fillsTotal": 1, "rejectsTotal": 0, "feedLatencyMs": None}
        )
        assert metrics.feedLatencyMs is None


class TestHLSystemStatus:
    def test_parses_full(self) -> None:
        status = HLSystemStatus.model_validate(_SYSTEM_STATUS)
        assert status.automationStatus == "active"
        assert status.circuitBreaker.active is False
        assert status.metrics.signalsTotal == 4

    def test_round_trip(self) -> None:
        assert HLSystemStatus.model_validate(_SYSTEM_STATUS).model_dump() == _SYSTEM_STATUS


class TestHLSignalMetrics:
    def test_parses(self) -> None:
        metrics = HLSignalMetrics.model_validate(_SIGNAL["metrics"])
        assert metrics.executionQueue == 0


class TestHLSignalSummary:
    def test_parses_full(self) -> None:
        signal = HLSignalSummary.model_validate(_SIGNAL)
        assert signal.setupId == "hl_trend_continuation"
        assert signal.metrics.spreadBps == 2.8

    def test_parses_empty_signal(self) -> None:
        payload = {
            "setupId": None,
            "side": None,
            "confidence": None,
            "signalAgeSec": None,
            "feedLatencyMs": None,
            "riskState": "ready",
            "executionStatus": "monitoring",
            "regime": "range",
            "metrics": {
                "spreadBps": None,
                "l2Imbalance": None,
                "riskUtilizationPct": None,
                "executionQueue": 0,
            },
        }
        signal = HLSignalSummary.model_validate(payload)
        assert signal.setupId is None


class TestHLEventLogEntry:
    def test_parses_entry(self) -> None:
        entry = HLEventLogEntry.model_validate(
            {
                "id": "signal-BTC-hl_trend",
                "timestamp": 1710000000000,
                "symbol": "BTC",
                "kind": "signal",
                "level": "info",
                "title": "BUY signal",
                "detail": "hl_trend",
                "status": "ready",
            }
        )
        assert entry.kind == "signal"
        assert entry.level == "info"
        assert entry.symbol == "BTC"


class TestHLEventLogResponse:
    def test_parses_response(self) -> None:
        response = HLEventLogResponse.model_validate({"events": [], "count": 0})
        assert response.count == 0


class TestHLChartMarker:
    def test_parses_marker(self) -> None:
        marker = HLChartMarker.model_validate(
            {
                "id": "hl_BTC_1",
                "time": 1710000001000,
                "label": "BUY",
                "text": "0.1000 @ 65200.00",
                "color": "#00c853",
            }
        )
        assert marker.color == "#00c853"


class TestHLStatusResponse:
    def test_parses(self) -> None:
        response = HLStatusResponse.model_validate(_SYSTEM_STATUS)
        assert response.automationStatus == "active"


class TestHLMetaResponse:
    def test_parses(self) -> None:
        response = HLMetaResponse.model_validate(
            {
                "symbols": ["BTC", "ETH"],
                "timeframes": ["1m", "5m", "15m", "1h"],
                "paperMode": True,
                "liveModeEnabled": False,
            }
        )
        assert "BTC" in response.symbols


class TestHLTerminalHintFillsOnOtherSymbols:
    def test_parses(self) -> None:
        hint = HLTerminalHintFillsOnOtherSymbols.model_validate(
            {
                "kind": "fills_on_other_symbols",
                "symbols": ["ETH"],
                "counts": {"ETH": 1},
                "message": "Paper fills are logged for ETH",
            }
        )
        assert hint.kind == "fills_on_other_symbols"
        assert hint.counts == {"ETH": 1}


class TestHLTerminalHintStaleFeatures:
    def test_parses(self) -> None:
        hint = HLTerminalHintStaleFeatures.model_validate(
            {
                "kind": "stale_features",
                "feedLatencyMs": 200000,
                "message": "stale",
            }
        )
        assert hint.feedLatencyMs == 200000


class TestHLTerminalHintStaleSignal:
    def test_parses(self) -> None:
        hint = HLTerminalHintStaleSignal.model_validate(
            {
                "kind": "stale_signal",
                "signalAgeSec": 250.0,
                "message": "stale",
            }
        )
        assert hint.signalAgeSec == 250.0


class TestHLTerminalHintUnion:
    """Discriminated union by `kind` — TypeAdapter routes each payload."""

    _adapter: TypeAdapter[HLTerminalHint] = TypeAdapter(HLTerminalHint)

    def test_routes_fills_on_other_symbols(self) -> None:
        payload = {
            "kind": "fills_on_other_symbols",
            "symbols": ["ETH"],
            "counts": {"ETH": 1},
            "message": "m",
        }
        parsed = self._adapter.validate_python(payload)
        assert isinstance(parsed, HLTerminalHintFillsOnOtherSymbols)

    def test_routes_stale_features(self) -> None:
        payload = {"kind": "stale_features", "feedLatencyMs": 200000, "message": "m"}
        parsed = self._adapter.validate_python(payload)
        assert isinstance(parsed, HLTerminalHintStaleFeatures)

    def test_routes_stale_signal(self) -> None:
        payload = {"kind": "stale_signal", "signalAgeSec": 250.0, "message": "m"}
        parsed = self._adapter.validate_python(payload)
        assert isinstance(parsed, HLTerminalHintStaleSignal)

    def test_rejects_unknown_kind(self) -> None:
        with pytest.raises(ValidationError):
            self._adapter.validate_python({"kind": "comet_strike", "message": "m"})

    def test_rejects_missing_kind(self) -> None:
        with pytest.raises(ValidationError):
            self._adapter.validate_python({"feedLatencyMs": 200000, "message": "m"})


class TestHLSnapshotResponse:
    def test_parses_full_snapshot(self) -> None:
        payload = {
            "symbol": "BTC",
            "symbols": ["BTC", "ETH"],
            "timeframes": ["1m", "5m", "15m", "1h"],
            "topBar": {
                "symbol": "BTC",
                "price": 65250.0,
                "oraclePrice": 65240.0,
                "change24hPct": None,
                "change24hUsd": None,
                "high24h": 65300.0,
                "low24h": 65050.0,
                "volume24h": 128.4,
                "openInterest": 1200.0,
                "fundingRate": 0.00012,
                "mode": "paper",
                "automationStatus": "active",
            },
            "market": {
                "symbol": "BTC",
                "lastPrice": 65250.0,
                "spreadBps": 2.8,
                "l2Imbalance": 0.24,
                "vwap1m": 65190.0,
                "ema20": 65180.0,
                "ema50": 65170.0,
                "updatedTs": 1710000000000,
            },
            "orderBook": {
                "bids": [{"price": 65249.5, "size": 1.2, "total": 1.2}],
                "asks": [{"price": 65250.5, "size": 1.0, "total": 1.0}],
                "spread": 1.0,
                "spreadBps": 0.15,
                "lastUpdated": 1710000000100,
            },
            "recentTrades": [],
            "signals": _SIGNAL,
            "account": {
                "symbol": "BTC",
                "paperMode": True,
                "liveModeEnabled": False,
                "equityUsd": 10000.0,
                "availableUsd": 10000.0,
                "marginUsedUsd": 0.0,
                "unrealizedPnlUsd": 0.0,
                "realizedPnlUsd": 0.0,
                "openPositionCount": 0,
                "killSwitchActive": False,
                "automationStatus": "active",
            },
            "position": None,
            "openOrders": [],
            "eventLog": [],
            "chartMarkers": [],
            "systemStatus": _SYSTEM_STATUS,
            "terminalHints": [],
        }
        snapshot = HLSnapshotResponse.model_validate(payload)
        assert snapshot.symbol == "BTC"
        assert snapshot.account.equityUsd == 10000.0
        assert snapshot.position is None
        assert snapshot.systemStatus.automationStatus == "active"

    def test_round_trip_with_terminal_hint(self) -> None:
        payload = {
            "symbol": "BTC",
            "symbols": ["BTC"],
            "timeframes": ["1m"],
            "topBar": {
                "symbol": "BTC",
                "price": None,
                "oraclePrice": None,
                "change24hPct": None,
                "change24hUsd": None,
                "high24h": None,
                "low24h": None,
                "volume24h": None,
                "openInterest": None,
                "fundingRate": None,
                "mode": "paper",
                "automationStatus": "halted",
            },
            "market": {
                "symbol": "BTC",
                "lastPrice": None,
                "spreadBps": None,
                "l2Imbalance": None,
                "vwap1m": None,
                "ema20": None,
                "ema50": None,
                "updatedTs": None,
            },
            "orderBook": {
                "bids": [],
                "asks": [],
                "spread": None,
                "spreadBps": None,
                "lastUpdated": None,
            },
            "recentTrades": [],
            "signals": {
                "setupId": None,
                "side": None,
                "confidence": None,
                "signalAgeSec": None,
                "feedLatencyMs": None,
                "riskState": "halted",
                "executionStatus": "monitoring",
                "regime": "range",
                "metrics": {
                    "spreadBps": None,
                    "l2Imbalance": None,
                    "riskUtilizationPct": None,
                    "executionQueue": 0,
                },
            },
            "account": {
                "symbol": "BTC",
                "paperMode": True,
                "liveModeEnabled": False,
                "equityUsd": 10000.0,
                "availableUsd": 10000.0,
                "marginUsedUsd": 0.0,
                "unrealizedPnlUsd": 0.0,
                "realizedPnlUsd": 0.0,
                "openPositionCount": 0,
                "killSwitchActive": False,
                "automationStatus": "halted",
            },
            "position": None,
            "openOrders": [],
            "eventLog": [],
            "chartMarkers": [],
            "systemStatus": _SYSTEM_STATUS,
            "terminalHints": [
                {
                    "kind": "stale_features",
                    "feedLatencyMs": 200000,
                    "message": "stale features",
                }
            ],
        }
        snapshot = HLSnapshotResponse.model_validate(payload)
        assert snapshot.terminalHints[0].kind == "stale_features"
        dumped = snapshot.model_dump()
        assert dumped["terminalHints"][0]["kind"] == "stale_features"
