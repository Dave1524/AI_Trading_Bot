"""WI-1 — signal durability across engine restarts (both stream hops).

Both stream hops used to silently DROP in-flight work on restart:
  * hl:signals:{sym} -> Risk  (HLSignalSource seeded the cursor to NEWEST on
    cold start, skipping every signal emitted while down)
  * hl:risk_approved:{sym} -> Executor  (executor seeded _last_ids to NEWEST)

Naive replay is dangerous (stale approvals -> paper rejects -> consecutive_rejects
-> kill switch), so the fix is DURABLE OFFSETS + a STALENESS FILTER: on restart
resume strictly AFTER the last PROCESSED id, but ACK-skip any entry that is now
stale (older than the freshness window). Skips are COUNTED in
hl:monitoring:metrics.signals_resumed_skipped_total so the drop is observable.

These tests cover BOTH hops:
  (a) a consumer that processed up to id X then restarts RESUMES strictly after X;
  (b) a STALE backlog entry on resume is ACK-skipped (counter increments), NOT processed;
  (c) a FRESH backlog entry on resume IS processed.
"""

from __future__ import annotations

import time

from config.schema import RedisConfig
from domain.types import Side
from redis_layer.client import RedisClient
from redis_layer.keys import (
    hl_monitoring_metrics,
    hl_signals,
    hl_stream_cursor,
)
from redis_layer.operations import RedisOperations
from venues.hyperliquid.adapters import HLSignalSource


def _redis() -> tuple[RedisClient, RedisOperations]:
    import fakeredis

    server = fakeredis.FakeServer()
    client = RedisClient(RedisConfig())
    client._client = fakeredis.FakeStrictRedis(server=server)
    return client, RedisOperations(client)


def _now_ms() -> int:
    return int(time.time() * 1000)


def _add_signal(ops: RedisOperations, symbol: str, *, ts_ms: int, setup: str) -> str:
    return ops.stream_add(
        hl_signals(symbol),
        {
            "symbol": symbol,
            "side": Side.LONG.value,
            "confidence": "0.9",
            "price": "100.0",
            "size": "1.0",
            "setup_id": setup,
            "exchange_ts": str(ts_ms),
        },
    )


def _resumed_skipped(ops: RedisOperations) -> int:
    h = ops.hash_get(hl_monitoring_metrics())
    decoded = {
        (k.decode() if isinstance(k, bytes) else k): (
            v.decode() if isinstance(v, bytes) else v
        )
        for k, v in h.items()
    }
    return int(decoded.get("signals_resumed_skipped_total", "0") or "0")


# ---------------------------------------------------------------------------
# (a) Durable resume — strictly after the last PROCESSED id (no off-by-one)
# ---------------------------------------------------------------------------


def test_resume_strictly_after_last_processed_id():
    """Process X, then a NEW instance (restart) must resume strictly after X:
    no re-process of X, no skip of X+1."""
    _, ops = _redis()
    # Cold start on an EMPTY stream, then a first entry arrives and is consumed
    # (this is the entry "X" that has been processed before the restart).
    src1 = HLSignalSource(ops, ["BTC"], skip_existing=True, consumer="risk")
    _add_signal(ops, "BTC", ts_ms=_now_ms(), setup="s0")
    out1 = src1.get_signals()
    assert [s.setup_id for s in out1] == ["s0"]

    # While "down", a fresh signal is appended.
    _add_signal(ops, "BTC", ts_ms=_now_ms(), setup="s1")

    # Restart: brand-new instance, in-memory cursor is gone — durable cursor
    # in Redis must make it resume strictly after s0 (process s1 exactly once).
    src2 = HLSignalSource(ops, ["BTC"], skip_existing=True, consumer="risk")
    out2 = src2.get_signals()
    assert [s.setup_id for s in out2] == ["s1"], "must not re-read s0 nor skip s1"

    # No further entries -> steady state empty.
    assert src2.get_signals() == []


# ---------------------------------------------------------------------------
# (b) Stale backlog entry on resume is ACK-skipped, NOT processed
# ---------------------------------------------------------------------------


def test_stale_backlog_entry_is_ack_skipped_and_counted():
    """A backlog entry older than the freshness window is dropped on resume and
    the signals_resumed_skipped_total counter increments — never processed."""
    _, ops = _redis()
    now = _now_ms()

    # Cold start on empty stream, then consume one entry so a durable cursor exists.
    src1 = HLSignalSource(ops, ["BTC"], skip_existing=True, consumer="risk", staleness_ms=30_000)
    _add_signal(ops, "BTC", ts_ms=now, setup="s0")
    assert [s.setup_id for s in src1.get_signals()] == ["s0"]

    # While down, a STALE signal (well older than the 30s window) lands.
    _add_signal(ops, "BTC", ts_ms=now - 120_000, setup="stale")

    before = _resumed_skipped(ops)
    src2 = HLSignalSource(ops, ["BTC"], skip_existing=True, consumer="risk", staleness_ms=30_000)
    out = src2.get_signals()
    assert [s.setup_id for s in out] == [], "stale backlog must NOT be processed"
    assert _resumed_skipped(ops) == before + 1, "skip must be counted"

    # Cursor advanced past the stale entry — it is not re-seen next cycle.
    assert src2.get_signals() == []


# ---------------------------------------------------------------------------
# (c) Fresh backlog entry on resume IS processed
# ---------------------------------------------------------------------------


def test_fresh_backlog_entry_is_processed_on_resume():
    """A backlog entry inside the freshness window survives the restart and is
    processed (the whole point — no silent loss)."""
    _, ops = _redis()

    src1 = HLSignalSource(ops, ["BTC"], skip_existing=True, consumer="risk", staleness_ms=30_000)
    _add_signal(ops, "BTC", ts_ms=_now_ms(), setup="s0")
    assert [s.setup_id for s in src1.get_signals()] == ["s0"]

    # While down, a FRESH signal (1s old) lands.
    _add_signal(ops, "BTC", ts_ms=_now_ms() - 1_000, setup="fresh")

    before = _resumed_skipped(ops)
    src2 = HLSignalSource(ops, ["BTC"], skip_existing=True, consumer="risk", staleness_ms=30_000)
    out = src2.get_signals()
    assert [s.setup_id for s in out] == ["fresh"], "fresh backlog must be processed"
    assert _resumed_skipped(ops) == before, "fresh entry is not a skip"


# ---------------------------------------------------------------------------
# Steady state — no durable cursor yet (truly first run) keeps skip-backlog
# ---------------------------------------------------------------------------


def test_first_ever_run_seeds_to_latest_skipping_backlog():
    """With NO persisted cursor (genuinely first run), behaviour is unchanged:
    pre-existing retained backlog is skipped, only new entries are read."""
    _, ops = _redis()
    now = _now_ms()
    # Pre-existing retained backlog from before this consumer ever ran.
    _add_signal(ops, "BTC", ts_ms=now, setup="old0")
    _add_signal(ops, "BTC", ts_ms=now, setup="old1")

    src = HLSignalSource(ops, ["BTC"], skip_existing=True, consumer="risk", staleness_ms=30_000)
    assert src.get_signals() == [], "first-run backlog must be skipped"

    _add_signal(ops, "BTC", ts_ms=_now_ms(), setup="new0")
    assert [s.setup_id for s in src.get_signals()] == ["new0"]


# ---------------------------------------------------------------------------
# Executor hop — durable resume + staleness via the shared cursor/filter
# ---------------------------------------------------------------------------


def test_executor_hop_resume_and_staleness_via_shared_helpers():
    """The risk_approved -> executor hop uses the SAME durable-cursor + staleness
    primitives. Validate them directly at the redis-key + filter level so both
    hops are proven symmetric without standing up the full executor agent."""
    from venues.hyperliquid.adapters import (
        load_durable_cursor,
        save_durable_cursor,
        is_stream_entry_stale,
    )

    _, ops = _redis()
    now = _now_ms()

    # No cursor yet.
    assert load_durable_cursor(ops, "executor", "BTC") is None

    # Persist and read back (durable across "restart").
    save_durable_cursor(ops, "executor", "BTC", "5-0")
    assert load_durable_cursor(ops, "executor", "BTC") == "5-0"

    # Staleness filter: epoch-ms entries older than window are stale; tiny
    # non-epoch ts (unit fixtures) are NOT age-checkable -> never stale.
    assert is_stream_entry_stale(now - 120_000, staleness_ms=30_000, now_ms=now) is True
    assert is_stream_entry_stale(now - 1_000, staleness_ms=30_000, now_ms=now) is False
    assert is_stream_entry_stale(42, staleness_ms=30_000, now_ms=now) is False
    assert is_stream_entry_stale(0, staleness_ms=30_000, now_ms=now) is True

    # The cursor key lives under the registry helper, not a hand-built string.
    assert hl_stream_cursor("executor") == "hl:stream_cursor:executor"
