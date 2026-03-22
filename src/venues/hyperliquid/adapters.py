"""Hyperliquid venue adapters for unified agent interfaces (no Polymarket contracts)."""

from __future__ import annotations

from adapters.interfaces import MarketListSource, SignalSource
from adapters.types import UnifiedSignal
from redis_layer.keys import hl_signals
from redis_layer.operations import RedisOperations
from venues.hyperliquid.config import HLConfig


def _exclusive_start(stream_id: str) -> str:
    """Compute a stream ID that is strictly after the given one for XRANGE.

    Redis XRANGE is inclusive. To skip the last-read entry, bump the sequence.

    Special case: "0-0" means nothing consumed yet — read from the beginning.
    """
    if stream_id == "0-0":
        return "0-0"
    parts = stream_id.split("-")
    if len(parts) == 2:
        return f"{parts[0]}-{int(parts[1]) + 1}"
    return stream_id


class HLMarketListSource:
    """Returns configured HL symbols as unified market ids."""

    def __init__(self, hl_config: HLConfig) -> None:
        self._config = hl_config

    def get_active_ids(self) -> list[str]:
        return list(self._config.symbols)


class HLSignalSource:
    """SignalSource for Hyperliquid — reads new signals from hl:signals:{symbol} streams.

    Tracks last-read stream ID per symbol for incremental consumption.
    Each call to get_signals() returns only signals not yet consumed.
    """

    def __init__(self, redis_ops: RedisOperations, symbols: list[str]) -> None:
        self._ops = redis_ops
        self._symbols = symbols
        self._last_ids: dict[str, str] = {s: "0-0" for s in symbols}

    def get_signals(self) -> list[UnifiedSignal]:
        """Read new signal entries from all symbol streams since last call."""
        signals: list[UnifiedSignal] = []
        for symbol in self._symbols:
            last_id = self._last_ids[symbol]
            start = _exclusive_start(last_id)
            entries = self._ops.stream_range(hl_signals(symbol), start=start, end="+")
            for entry_id, fields in entries:
                entry_id_str = entry_id.decode() if isinstance(entry_id, bytes) else entry_id
                f = {
                    (k.decode() if isinstance(k, bytes) else k): (
                        v.decode() if isinstance(v, bytes) else v
                    )
                    for k, v in fields.items()
                }
                signals.append(
                    UnifiedSignal(
                        venue="hyperliquid",
                        symbol=f.get("symbol", symbol),
                        direction=f.get("side", "LONG"),
                        confidence=float(f.get("confidence", 0)),
                        price=float(f.get("price", 0)),
                        size=float(f.get("size", 0)),
                        setup_id=f.get("setup_id", ""),
                        timestamp_ms=int(f.get("exchange_ts", 0)),
                    )
                )
                self._last_ids[symbol] = entry_id_str
        return signals
