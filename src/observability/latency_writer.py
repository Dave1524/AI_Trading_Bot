"""LatencyWriter — emits LatencyEvents to Redis Stream, archives to SQLite."""

import json
import logging
import time
from contextlib import contextmanager
from typing import Generator, Optional

from contracts.latency_event import LatencyEvent
from redis_layer.keys import latency_events_stream
from redis_layer.operations import RedisOperations
from storage.database import DatabaseManager

logger = logging.getLogger("polyscalper.observability")

STREAM_MAXLEN = 1000


class LatencyWriter:
    """Writes LatencyEvents to Redis Stream and archives to SQLite."""

    def __init__(self, ops: RedisOperations, db: DatabaseManager) -> None:
        self._ops = ops
        self._db = db

    def emit(self, event: LatencyEvent) -> None:
        """Write one LatencyEvent to the Redis Stream."""
        try:
            self._ops.stream_add(
                latency_events_stream(), event.to_dict(), maxlen=STREAM_MAXLEN
            )
        except Exception as e:
            logger.warning("LatencyWriter.emit failed: %s", e)

    @contextmanager
    def track_stage(
        self,
        cycle_id: str,
        agent_name: str,
        stage_name: str,
        metadata: Optional[dict] = None,
    ) -> Generator[None, None, None]:
        """Context manager: times a block and emits a LatencyEvent on exit."""
        start_ms = int(time.time() * 1000)
        status = "success"
        error_msg = None
        try:
            yield
        except Exception as exc:
            status = "failure"
            error_msg = str(exc)
            raise
        finally:
            end_ms = int(time.time() * 1000)
            event = LatencyEvent(
                cycle_id=cycle_id,
                agent_name=agent_name,
                stage_name=stage_name,
                start_ms=start_ms,
                end_ms=end_ms,
                status=status,
                error_msg=error_msg,
                metadata=metadata or {},
            )
            self.emit(event)

    def archive_to_sqlite(self) -> int:
        """Read all current stream entries and write to SQLite latency_events table.

        Returns number of rows inserted.
        """
        entries = self._ops.stream_range(latency_events_stream())
        if not entries:
            return 0

        archived_at = int(time.time() * 1000)
        rows: list[tuple] = []
        for _entry_id, fields in entries:
            event = LatencyEvent.from_dict(fields)
            rows.append(
                (
                    event.cycle_id,
                    event.agent_name,
                    event.stage_name,
                    event.start_ms,
                    event.end_ms,
                    event.duration_ms,
                    event.status,
                    event.error_msg,
                    json.dumps(event.metadata) if event.metadata else None,
                    archived_at,
                )
            )

        self._db.executemany(
            """INSERT OR IGNORE INTO latency_events
               (cycle_id, agent_name, stage_name, start_ms, end_ms, duration_ms,
                status, error_msg, metadata, archived_at)
               VALUES (?,?,?,?,?,?,?,?,?,?)""",
            rows,
        )
        self._db.commit()
        return len(rows)
