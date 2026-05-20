"""StreamWriter — writes domain events to Redis Streams (hl:stream:{symbol}:{type}).

Implements the StreamWriter component from HL-Architecture.md.
Each domain event is serialized to flat string fields and appended via XADD.
Streams are auto-trimmed to maxlen entries (approximate).
"""

from __future__ import annotations

import json
import logging
from typing import Union

from domain.events import Candle, L2Book, OI, Trade
from redis_layer.keys import hl_stream
from redis_layer.operations import RedisOperations

logger = logging.getLogger("polyscalper.hl.stream_writer")

_EVENT_TYPE_MAP: dict[type, str] = {
    Trade: "trade",
    L2Book: "l2book",
    Candle: "candle",
    OI: "oi",
}

DEFAULT_MAXLEN = 10_000


class StreamWriter:
    """Writes domain events to Redis Streams.

    Key schema: hl:stream:{symbol}:{event_type}
    Trims streams to maxlen entries (approximate).
    """

    def __init__(self, redis_ops: RedisOperations, maxlen: int = DEFAULT_MAXLEN) -> None:
        self._ops = redis_ops
        self._maxlen = maxlen
        self._count = 0

    def write(self, event: Union[Trade, L2Book, Candle, OI]) -> None:
        """Serialize event and XADD to the appropriate stream."""
        event_type = _EVENT_TYPE_MAP.get(type(event))
        if event_type is None:
            return

        key = hl_stream(event.market, event_type)
        fields = _to_string_fields(event.model_dump(mode="json"))

        try:
            self._ops.stream_add(key, fields, maxlen=self._maxlen)
            self._count += 1
        except Exception:
            logger.error("StreamWriter.write failed for %s", key, exc_info=True)

    @property
    def events_written(self) -> int:
        return self._count


def _to_string_fields(d: dict) -> dict[str, str]:
    """Convert a dict to flat string values for Redis XADD."""
    result: dict[str, str] = {}
    for k, v in d.items():
        if v is None:
            result[k] = ""
        elif isinstance(v, (list, dict)):
            result[k] = json.dumps(v)
        else:
            result[k] = str(v)
    return result
