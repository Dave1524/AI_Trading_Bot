"""RawWriter — durable raw-event writer for Hyperliquid market data.

Writes per-stream/symbol/day JSONL.gz files with SHA-256 manifests and
Redis-backed trade-ID deduplication.
"""

from __future__ import annotations

import gzip
from typing import Any
import hashlib
import json
import logging
import os
from dataclasses import dataclass, field
from datetime import datetime
from redis_layer.keys import hl_dedupe
from redis_layer.operations import RedisOperations

logger = logging.getLogger("polyscalper.storage.raw_writer")


@dataclass
class _StreamState:
    date_str: str
    gz_path: str
    hasher: Any   # hashlib._Hash
    record_count: int


class RawWriter:
    """Durable raw-event writer: per-stream/symbol/day JSONL.gz + manifest + dedupe."""

    def __init__(self, base_dir: str, redis_ops: RedisOperations) -> None:
        self._base_dir = base_dir
        self._redis_ops = redis_ops
        self._states: dict[tuple[str, str], _StreamState] = {}
        self._stats: dict[str, int] = {"write_count": 0, "dup_count": 0}

    def write(self, stream: str, symbol: str, event_dict: dict) -> None:
        """Write one event to the appropriate JSONL.gz file after dedupe check."""
        self.rotate_if_needed()

        key = (stream, symbol)
        if key not in self._states:
            self._states[key] = self._open_state(stream, symbol)

        state = self._states[key]

        # Dedupe: only for non-snapshot events that have a trade_id
        is_snapshot = "_snapshot" in event_dict
        if not is_snapshot and "trade_id" in event_dict:
            trade_id = str(event_dict["trade_id"])
            dedupe_key = hl_dedupe(stream, symbol)
            if self._redis_ops.set_is_member(dedupe_key, trade_id):
                self._stats["dup_count"] += 1
                return
            self._redis_ops.set_add(dedupe_key, trade_id)
            self._redis_ops.set_ttl(dedupe_key, 3600)

        line = json.dumps(event_dict, separators=(",", ":")) + "\n"
        raw = line.encode("utf-8")
        with gzip.open(state.gz_path, "ab") as f:
            f.write(raw)
        state.hasher.update(raw)
        state.record_count += 1
        self._stats["write_count"] += 1

    def rotate_if_needed(self) -> None:
        """Close and rotate files whose UTC date has changed."""
        current_date = datetime.utcnow().strftime("%Y-%m-%d")
        to_rotate = [
            key for key, state in self._states.items()
            if state.date_str != current_date
        ]
        for key in to_rotate:
            stream, symbol = key
            state = self._states[key]
            self._flush_manifest_for_state(stream, symbol, state)
            del self._states[key]

    def flush_manifest(self) -> None:
        """Write manifests for all currently open stream/symbol states."""
        for (stream, symbol), state in self._states.items():
            self._flush_manifest_for_state(stream, symbol, state)

    def _flush_manifest_for_state(
        self, stream: str, symbol: str, state: _StreamState
    ) -> None:
        manifest = {
            "schema_version": 1,
            "records": state.record_count,
            "sha256": state.hasher.hexdigest(),
            "captured_at": datetime.utcnow().isoformat() + "Z",
        }
        manifest_path = os.path.join(
            self._base_dir, stream, symbol, f"{state.date_str}.manifest.json"
        )
        with open(manifest_path, "w", encoding="utf-8") as f:
            json.dump(manifest, f)

    def get_stats(self) -> dict:
        """Return {"write_count": int, "dup_count": int}."""
        return dict(self._stats)

    def _open_state(self, stream: str, symbol: str) -> _StreamState:
        """Open a new stream state for the current UTC date."""
        date_str = datetime.utcnow().strftime("%Y-%m-%d")
        dir_path = os.path.join(self._base_dir, stream, symbol)
        os.makedirs(dir_path, exist_ok=True)
        gz_path = os.path.join(dir_path, f"{date_str}.jsonl.gz")
        hasher = hashlib.sha256()
        return _StreamState(
            date_str=date_str,
            gz_path=gz_path,
            hasher=hasher,
            record_count=0,
        )
