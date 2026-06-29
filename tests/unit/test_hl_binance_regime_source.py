"""WI-4 — regime ADX sourced from Binance USD-M perp klines (HL track).

Fully offline: the Binance network seam is injected as a fake ``fetch`` callable so
no test ever touches ``fapi.binance.com``. Covers the three mandated cases:

(a) injected fake klines → adx_15m matches a direct ``features.ta.StreamingADX(14)``
    fed the same bars (PARITY — one shared indicator, no fork), and the agent injects
    it into ``features[regime_adx_key]`` (the key the classifier actually reads — the
    live config sets ``regime_adx_key='adx_15m'``, NOT ``adx_1m``);
(b) fetch failure (the seam raises) → the regime agent falls back to the HL-derived
    value already in ``hl:features:{sym}:latest`` for THAT SAME KEY so regime never
    goes dark — only degrades;
(c) boot backfill warms ADX on the FIRST cycle — adx_15m is a number, not None,
    immediately after start (closes the ~28-bar warm-up gap);
(d) default regime_source ('hl') ignores Binance entirely — behavior unchanged.

Named ``test_hl_*`` so ``make test-hl`` (-k "test_hl") collects it.
"""

from __future__ import annotations

import json

import fakeredis

from config.schema import RedisConfig
from features.ta import StreamingADX
from redis_layer.client import RedisClient
from redis_layer.keys import hl_features, regime_current
from redis_layer.operations import RedisOperations
from strategy.binance_regime_source import BinanceRegimeSource

_PERIOD = 14


def _synthetic_klines(n: int, *, start_ms: int = 1_700_000_000_000) -> list[list]:
    """``n`` Binance 15m kline rows with a gently trending, wiggling OHLC.

    Row shape mirrors the documented 12-element array; only [0..5] and [8] matter.
    """
    rows: list[list] = []
    px = 100.0
    for i in range(n):
        # deterministic trend + alternating wiggle so ADX is well-defined
        px += 0.5
        wiggle = 0.3 if i % 2 == 0 else -0.2
        open_ = px
        high = px + 0.4 + (wiggle if wiggle > 0 else 0)
        low = px - 0.4 + (wiggle if wiggle < 0 else 0)
        close = px + wiggle
        ts = start_ms + i * 900_000
        rows.append(
            [ts, open_, high, low, close, 10.0, ts + 899_999, 0.0, 5, 0.0, 0.0, "0"]
        )
    return rows


def _expected_adx(rows: list[list]) -> float | None:
    """Parity oracle: feed the SAME bars to a fresh StreamingADX(14)."""
    adx = StreamingADX(_PERIOD)
    prev_close: float | None = None
    last: float | None = None
    for row in rows:
        high, low, close = float(row[2]), float(row[3]), float(row[4])
        out = adx.update(high, low, prev_close)
        if out is not None:
            last = out
        prev_close = close
    return last


# ---------------------------------------------------------------------------
# (a) injected fake klines → correct adx_15m (parity vs StreamingADX)
# ---------------------------------------------------------------------------
def test_hl_binance_regime_source_parity_with_streaming_adx() -> None:
    rows = _synthetic_klines(60)

    def fake_fetch(symbol: str, interval: str, limit: int) -> list[list]:
        assert symbol == "BTC"
        assert interval == "15m"
        return rows[-limit:]

    source = BinanceRegimeSource(["BTC"], interval="15m", period=_PERIOD, fetch=fake_fetch)
    got = source.adx_15m("BTC")

    expected = _expected_adx(rows)
    assert expected is not None
    assert got is not None
    assert abs(got - expected) < 1e-9, f"parity broken: {got} != {expected}"


# ---------------------------------------------------------------------------
# (c) boot backfill warms ADX on the first cycle (no None window)
# ---------------------------------------------------------------------------
def test_hl_binance_regime_source_boot_backfill_warm_on_first_call() -> None:
    rows = _synthetic_klines(60)

    def fake_fetch(symbol: str, interval: str, limit: int) -> list[list]:
        return rows[-limit:]

    source = BinanceRegimeSource(["BTC"], interval="15m", period=_PERIOD, fetch=fake_fetch)
    # FIRST call must already be warm — backfill fetched trailing history.
    assert source.adx_15m("BTC") is not None


def test_hl_binance_regime_source_returns_none_when_history_insufficient() -> None:
    """Too few bars to warm StreamingADX(14) → None (caller then falls back)."""
    rows = _synthetic_klines(5)

    def fake_fetch(symbol: str, interval: str, limit: int) -> list[list]:
        return rows

    source = BinanceRegimeSource(["BTC"], interval="15m", period=_PERIOD, fetch=fake_fetch)
    assert source.adx_15m("BTC") is None


# ---------------------------------------------------------------------------
# (b) fetch failure → falls back to HL-derived adx_1m from hl:features (MANDATORY)
# ---------------------------------------------------------------------------
def _agent_with_source(regime_source: str, fetch):
    """Build a RegimeClassifierAgent wired with regime_source + an injected fetch."""
    from config.loader import load_config
    from agents.hl_regime_classifier_agent import RegimeClassifierAgent
    from venues.hyperliquid.config import HLConfig

    server = fakeredis.FakeServer()
    client = RedisClient(RedisConfig())
    client._client = fakeredis.FakeRedis(server=server, decode_responses=True)
    client._connected = True
    ops = RedisOperations(client)
    ops.string_set("system:data_stale", "0")

    hl_cfg = HLConfig(
        mainnet_api="http://mainnet",
        testnet_api="http://testnet",
        mainnet_ws="ws://mainnet",
        testnet_ws="ws://testnet",
        testnet=True,
        symbols=["BTC"],
    )

    regime_config = {
        # The gated live config reads the 15m ADX (HL-PR-06), NOT adx_1m. WI-4 must
        # inject the Binance value into THIS key, whatever it is — never hardcode adx_1m.
        "regime_adx_key": "adx_15m",
        "adx_trend_min": 25.0,
        "adx_range_max": 20.0,
        "regime_source": regime_source,
        "regime_binance_interval": "15m",
        "regime_atr_min_samples": 1,
        "regime_atr_window": 5,
    }
    agent = RegimeClassifierAgent(
        config=load_config(),
        hl_config=hl_cfg,
        redis_client=client,
        regime_config=regime_config,
        binance_fetch=fetch,
    )
    return agent, ops


def test_hl_regime_falls_back_to_hl_adx_on_binance_failure() -> None:
    """Binance fetch raises → agent uses adx_1m already in hl:features, still publishes."""

    def boom_fetch(symbol: str, interval: str, limit: int) -> list[list]:
        raise TimeoutError("binance unreachable")

    agent, ops = _agent_with_source("binance", boom_fetch)
    agent._initialize()  # build per-symbol classifiers + sources

    hl_adx = 31.5
    features = {
        # HL-derived value already present under the regime key the classifier reads.
        "adx_15m": hl_adx,
        "atr_1m": 0.5,
        "oracle_px": 100.0,
        "updated_ts_ms": 1_700_000_000_000,
    }
    ops.string_set(hl_features("BTC"), json.dumps(features))

    agent._classify_symbol("BTC")

    raw = ops.string_get(regime_current("BTC"))
    assert raw is not None, "regime must still publish on Binance failure (fail-degrade, not dark)"
    published = json.loads(raw)
    # On fallback the regime ADX is the HL-derived value for the SAME key — never dark.
    assert abs(published["adx"] - hl_adx) < 1e-9


def test_hl_regime_uses_binance_adx_when_source_succeeds() -> None:
    """regime_source=binance + healthy fetch → published adx is the Binance 15m ADX, not adx_1m."""
    rows = _synthetic_klines(60)

    def ok_fetch(symbol: str, interval: str, limit: int) -> list[list]:
        return rows[-limit:]

    agent, ops = _agent_with_source("binance", ok_fetch)
    agent._initialize()

    features = {
        # HL-derived value under the regime key; Binance must OVERWRITE this key.
        "adx_15m": 5.0,  # deliberately different from the Binance-derived value
        "atr_1m": 0.5,
        "oracle_px": 100.0,
        "updated_ts_ms": 1_700_000_000_000,
    }
    ops.string_set(hl_features("BTC"), json.dumps(features))

    agent._classify_symbol("BTC")

    published = json.loads(ops.string_get(regime_current("BTC")))
    expected = _expected_adx(rows)
    assert expected is not None
    assert abs(published["adx"] - expected) < 1e-6
    assert abs(published["adx"] - 5.0) > 1.0  # definitely not the stale HL adx_15m


def test_hl_regime_default_source_preserves_hl_behavior() -> None:
    """Default regime_source (hl) ignores Binance entirely — adx == adx_1m."""

    def never_called(symbol: str, interval: str, limit: int) -> list[list]:
        raise AssertionError("Binance must not be fetched when regime_source='hl'")

    agent, ops = _agent_with_source("hl", never_called)
    agent._initialize()

    features = {
        "adx_15m": 27.0,
        "atr_1m": 0.5,
        "oracle_px": 100.0,
        "updated_ts_ms": 1_700_000_000_000,
    }
    ops.string_set(hl_features("BTC"), json.dumps(features))
    agent._classify_symbol("BTC")

    published = json.loads(ops.string_get(regime_current("BTC")))
    assert abs(published["adx"] - 27.0) < 1e-9
