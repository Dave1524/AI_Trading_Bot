"""Singleton guard: at most one HL engine per Redis.

2026-06-12 incident: the Docker hl_engine container and a local run_hl.py both
consumed hl:signals:* and executed every signal twice. A pgrep pre-start check
cannot see across the container boundary, so mutual exclusion lives in the
shared resource itself: a lock key with TTL plus heartbeat refresh, so a
crashed holder self-clears within the TTL.
"""

from __future__ import annotations

import json
import logging
import os
import socket
import threading
import uuid
from datetime import datetime, timezone
from typing import Any

from redis_layer.keys import hl_engine_lock

logger = logging.getLogger("polyscalper.hl.engine_lock")

DEFAULT_TTL_SEC = 30
DEFAULT_HEARTBEAT_INTERVAL_SEC = 10.0


class EngineLockHeldError(RuntimeError):
    """Another engine instance already holds hl:engine:lock."""

    def __init__(self, holder: dict[str, Any] | None) -> None:
        self.holder = holder or {}
        super().__init__(_held_message(self.holder))


class HLEngineLock:
    """SET-NX lock with TTL + heartbeat; the comparisons are best-effort.

    GET-compare-then-EXPIRE/DEL has a sub-millisecond race window, which is
    acceptable for a single-operator guard: losing it costs one extra TTL wait,
    never a duplicated trade.
    """

    def __init__(
        self,
        redis_client: Any,
        *,
        ttl_sec: int = DEFAULT_TTL_SEC,
        heartbeat_interval_sec: float = DEFAULT_HEARTBEAT_INTERVAL_SEC,
    ) -> None:
        self._redis = redis_client
        self._ttl_sec = ttl_sec
        self._heartbeat_interval_sec = heartbeat_interval_sec
        self._identity = json.dumps(_identity_fields())
        self._stop = threading.Event()
        self._heartbeat: threading.Thread | None = None

    @property
    def key(self) -> str:
        return hl_engine_lock()

    def acquire(self, *, steal: bool = False) -> None:
        if self._redis.set(self.key, self._identity, nx=True, ex=self._ttl_sec):
            return
        if not steal:
            raise EngineLockHeldError(self.holder())
        logger.warning("Stealing %s from %s", self.key, self.holder())
        self._redis.set(self.key, self._identity, ex=self._ttl_sec)

    def holder(self) -> dict[str, Any] | None:
        raw = self._redis.get(self.key)
        if raw is None:
            return None
        try:
            return json.loads(raw)
        except (json.JSONDecodeError, TypeError):
            return {"raw": str(raw)}

    def refresh_if_owned(self) -> bool:
        if self._redis.get(self.key) != self._identity:
            return False
        self._redis.expire(self.key, self._ttl_sec)
        return True

    def start_heartbeat(self) -> None:
        if self._heartbeat is not None:
            return
        self._heartbeat = threading.Thread(
            target=self._heartbeat_loop, daemon=True, name="hl-engine-lock-heartbeat"
        )
        self._heartbeat.start()

    def release(self) -> None:
        self._stop.set()
        if self._redis.get(self.key) == self._identity:
            self._redis.delete(self.key)

    def _heartbeat_loop(self) -> None:
        while not self._stop.wait(self._heartbeat_interval_sec):
            if not self.refresh_if_owned():
                logger.warning(
                    "%s no longer ours (stolen or expired) — heartbeat stopping", self.key
                )
                return


def _identity_fields() -> dict[str, Any]:
    return {
        "hostname": socket.gethostname(),
        "pid": os.getpid(),
        "started_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        # Distinguishes lock instances even within one process/second, so
        # value-compare ownership checks never mistake a stolen lock for ours.
        "token": uuid.uuid4().hex,
    }


def _held_message(holder: dict[str, Any]) -> str:
    who = f"{holder.get('hostname', 'unknown-host')} pid={holder.get('pid', '?')}"
    since = holder.get("started_at", "unknown")
    return (
        f"Another HL engine already holds {hl_engine_lock()} ({who}, started {since}). "
        "Stop it first — `docker compose stop hl_engine` for the container, Ctrl+C for a "
        "local run_hl.py — or pass --steal-lock ONLY if the holder crashed."
    )
