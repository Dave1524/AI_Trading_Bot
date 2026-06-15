"""M1 — trade-intent enrichment of Signal (ADDITIVE, backward-compatible).

The strategy contract PRODUCES a trade intent (North Star §5): side, size hint,
confidence, stop, targets, management profile, setup_id, rationale. M0.5 already
added ``management_profile``; M1 adds ``stop_px``, ``targets``, ``rationale``.

All new fields are optional with safe defaults. ``publish_signal`` writes them to
the hl:signals stream ONLY when set, so a Signal that does not populate them puts
exactly today's fields on the wire and ``HLSignalSource`` yields the same
UnifiedSignal as before M1. When the fields ARE present the parser surfaces them
(seam completed post-M1) so the risk agent can prefer the strategy's hint over
its own ATR/regime planners — see ``exits.trade_intent_hints``.
"""

from __future__ import annotations

from config.schema import RedisConfig
from domain.types import Side
from redis_layer.client import RedisClient
from redis_layer.keys import hl_signals
from redis_layer.operations import RedisOperations
from strategy.base import Signal, publish_signal
from venues.hyperliquid.adapters import HLSignalSource


def _redis() -> tuple[RedisClient, RedisOperations]:
    import fakeredis

    server = fakeredis.FakeServer()
    client = RedisClient(RedisConfig())
    client._client = fakeredis.FakeStrictRedis(server=server)
    return client, RedisOperations(client)


def _stream_fields(ops: RedisOperations, symbol: str) -> dict[str, str]:
    entries = ops.stream_range(hl_signals(symbol), start="-", end="+")
    assert len(entries) == 1
    _, raw = entries[0]
    return {
        (k.decode() if isinstance(k, bytes) else k): (
            v.decode() if isinstance(v, bytes) else v
        )
        for k, v in raw.items()
    }


# ---------------------------------------------------------------------------
# Defaults — new fields are optional and safe
# ---------------------------------------------------------------------------

def test_new_trade_intent_fields_default_safely():
    s = Signal(symbol="BTC", side=Side.LONG, size=1.0, confidence=0.6, setup_id="x")
    assert s.stop_px is None
    assert s.targets == []
    assert s.rationale == ""


def test_targets_default_is_not_shared_between_instances():
    a = Signal(symbol="BTC", side=Side.LONG, size=1.0, confidence=0.6, setup_id="x")
    b = Signal(symbol="ETH", side=Side.LONG, size=1.0, confidence=0.6, setup_id="x")
    a.targets.append(123.0)
    assert b.targets == []


# ---------------------------------------------------------------------------
# publish_signal — writes new fields ONLY when set
# ---------------------------------------------------------------------------

def test_absent_fields_keep_wire_identical_to_today():
    _, ops = _redis()
    s = Signal(
        symbol="BTC", side=Side.LONG, size=1.0, confidence=0.6, setup_id="x",
        exchange_ts=1_700_000_000_000, price=50_000.0,
    )
    publish_signal(ops, s)
    f = _stream_fields(ops, "BTC")
    assert set(f.keys()) == {
        "exchange_ts", "setup_id", "side", "confidence", "symbol", "price"
    }
    assert "stop_px" not in f
    assert "targets" not in f
    assert "rationale" not in f


def test_set_fields_are_written_to_stream():
    _, ops = _redis()
    s = Signal(
        symbol="BTC", side=Side.LONG, size=1.0, confidence=0.6, setup_id="x",
        exchange_ts=1_700_000_000_000, price=50_000.0,
        stop_px=49_500.0, targets=[50_250.0, 50_500.0], rationale="V-Reversal snap-back",
    )
    publish_signal(ops, s)
    f = _stream_fields(ops, "BTC")
    assert f["stop_px"] == "49500.0"
    assert f["rationale"] == "V-Reversal snap-back"
    # targets serialized as JSON array
    import json

    assert json.loads(f["targets"]) == [50_250.0, 50_500.0]


def test_empty_targets_list_is_not_written():
    _, ops = _redis()
    s = Signal(
        symbol="BTC", side=Side.LONG, size=1.0, confidence=0.6, setup_id="x",
        stop_px=49_500.0, targets=[],
    )
    publish_signal(ops, s)
    f = _stream_fields(ops, "BTC")
    assert "targets" not in f
    assert f["stop_px"] == "49500.0"


# ---------------------------------------------------------------------------
# Parser — absent fields keep legacy behavior; present fields are surfaced
# ---------------------------------------------------------------------------

def test_signal_source_parses_signal_without_new_fields():
    """A Signal with no trade-intent enrichment round-trips through HLSignalSource
    exactly as before M1: identical legacy fields, safe defaults for the new ones."""
    _, ops = _redis()
    s = Signal(
        symbol="BTC", side=Side.SHORT, size=2.0, confidence=0.7, setup_id="hl_trend",
        exchange_ts=1_700_000_000_000, price=50_000.0,
    )
    publish_signal(ops, s)
    src = HLSignalSource(ops, ["BTC"])
    out = src.get_signals()
    assert len(out) == 1
    u = out[0]
    assert u.symbol == "BTC"
    assert u.direction == "SHORT"
    assert u.confidence == 0.7
    assert u.setup_id == "hl_trend"
    assert u.timestamp_ms == 1_700_000_000_000
    assert u.stop_px is None
    assert u.targets == ()
    assert u.rationale == ""


def test_signal_source_surfaces_trade_intent_fields():
    """The M1 seam completed: stop_px/targets/rationale on the wire now reach
    UnifiedSignal so the risk agent can prefer them over its own planners."""
    _, ops = _redis()
    s = Signal(
        symbol="ETH", side=Side.LONG, size=1.0, confidence=0.61, setup_id="hl_v_reversal",
        exchange_ts=1_700_000_000_001, price=3_000.0,
        stop_px=2_985.0, targets=[3_007.5, 3_015.0], rationale="apa",
    )
    publish_signal(ops, s)
    src = HLSignalSource(ops, ["ETH"])
    out = src.get_signals()
    assert len(out) == 1
    u = out[0]
    assert u.symbol == "ETH"
    assert u.direction == "LONG"
    assert u.setup_id == "hl_v_reversal"
    assert u.price == 3_000.0
    assert u.stop_px == 2_985.0
    assert u.targets == (3_007.5, 3_015.0)
    assert u.rationale == "apa"


def test_signal_source_malformed_intent_fields_fail_safe():
    """Garbage stop_px/targets on the wire must never raise in the trading path —
    they degrade to the absent-field defaults and the planners take over."""
    _, ops = _redis()
    ops.stream_add(
        hl_signals("BTC"),
        {
            "exchange_ts": "1700000000002",
            "setup_id": "x",
            "side": "LONG",
            "confidence": "0.6",
            "symbol": "BTC",
            "price": "50000.0",
            "stop_px": "not-a-float",
            "targets": "{not json",
            "rationale": "ok",
        },
        maxlen=1000,
    )
    src = HLSignalSource(ops, ["BTC"])
    out = src.get_signals()
    assert len(out) == 1
    u = out[0]
    assert u.stop_px is None
    assert u.targets == ()
    assert u.rationale == "ok"


def test_signal_source_non_numeric_targets_json_fails_safe():
    _, ops = _redis()
    ops.stream_add(
        hl_signals("BTC"),
        {
            "exchange_ts": "1700000000003",
            "setup_id": "x",
            "side": "LONG",
            "confidence": "0.6",
            "symbol": "BTC",
            "price": "50000.0",
            "targets": '["a", "b"]',
        },
        maxlen=1000,
    )
    out = HLSignalSource(ops, ["BTC"]).get_signals()
    assert len(out) == 1
    assert out[0].targets == ()
