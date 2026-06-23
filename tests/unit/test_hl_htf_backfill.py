"""Unit tests for HTF (4h/1d) startup candle backfill.

The HTF re-basing epic shipped 1d strategies (hl_ewmac 64/256, hl_v_reversal,
hl_range_reversion) but they are inert: the engine's 1m backfill only seeds 6h of
1m history, so hl:closed_candles:{sym}:1d accrues one bar/day and EWMAC's 256 slow
span would take ~8 months to warm. This module covers the HTF backfill that seeds
the daily/4h history on startup from the same candleSnapshot REST path the 1m
backfill uses — WITHOUT firing phantom signals on the replayed history.
"""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from domain import Candle, Timeframe
from features.online import OnlineFeatureEngine
from redis_layer.keys import hl_closed_candles, hl_features_interval
from venues.hyperliquid.backfill import CandleBackfiller

_MIN_MS = 60_000
_1D_MS = 86_400_000
_4H_MS = 14_400_000


def _row(open_ms: int, interval_ms: int, *, close: float = 100.0) -> dict:
    """A candleSnapshot row for an arbitrary interval (WS candle `data` shape)."""
    return {
        "t": open_ms,
        "T": open_ms + interval_ms - 1,
        "s": "BTC",
        "i": "1d",
        "o": str(close),
        "h": str(close + 1.0),
        "l": str(close - 1.0),
        "c": str(close),
        "v": "10.0",
        "n": 50,
    }


# ---------------------------------------------------------------------------
# CandleBackfiller.fetch_interval — HTF history fetch
# ---------------------------------------------------------------------------


def test_fetch_interval_requests_depth_window_for_interval():
    """fetch_interval asks for `depth` bars of the given interval, oldest-first."""
    info = MagicMock()
    info.get_candle_snapshot.return_value = []
    bf = CandleBackfiller(info)
    now_ms = 100 * _1D_MS

    bf.fetch_interval("BTC", "1d", depth=300, now_ms=now_ms)

    info.get_candle_snapshot.assert_called_once_with(
        "BTC", "1d", now_ms - 300 * _1D_MS, now_ms
    )


def test_fetch_interval_returns_candles_sorted_oldest_first():
    info = MagicMock()
    info.get_candle_snapshot.return_value = [
        _row(2 * _1D_MS, _1D_MS),
        _row(0, _1D_MS),
        _row(1 * _1D_MS, _1D_MS),
    ]
    bf = CandleBackfiller(info)

    candles = bf.fetch_interval("BTC", "1d", depth=300, now_ms=100 * _1D_MS)

    assert [c.exchange_ts for c in candles] == [0, _1D_MS, 2 * _1D_MS]
    assert all(isinstance(c, Candle) for c in candles)


def test_fetch_interval_drops_in_progress_bar():
    """The still-forming daily bar (close time T in the future) is excluded so the
    live WS feed owns the current day — no duplicate / partial daily bar."""
    info = MagicMock()
    now_ms = 3 * _1D_MS + 1_000  # part-way into the 4th day
    info.get_candle_snapshot.return_value = [
        _row(0, _1D_MS),            # T = _1D_MS - 1     <= now → closed
        _row(1 * _1D_MS, _1D_MS),   # closed
        _row(2 * _1D_MS, _1D_MS),   # closed
        _row(3 * _1D_MS, _1D_MS),   # T = 4*_1D_MS-1 > now → in-progress → drop
    ]
    bf = CandleBackfiller(info)

    candles = bf.fetch_interval("BTC", "1d", depth=300, now_ms=now_ms)

    assert [c.exchange_ts for c in candles] == [0, _1D_MS, 2 * _1D_MS]


# ---------------------------------------------------------------------------
# OnlineFeatureEngine.warmup_htf_bar — per-interval warmup seam
# ---------------------------------------------------------------------------


def test_warmup_htf_bar_persists_closed_candle_and_snapshot(redis_ops):
    """Seeding a closed 1d bar persists it to hl:closed_candles:{sym}:1d and writes
    the per-interval snapshot at hl:features:{sym}:1d:latest with mark_px=close."""
    engine = OnlineFeatureEngine(redis_ops)
    from market_data.candles import ClosedBar

    bar = ClosedBar(
        symbol="BTC", timeframe="1d", open_ts_ms=_1D_MS,
        open=100.0, high=110.0, low=90.0, close=105.0,
        volume=10.0, trades=50, bar_count=1440,
    )
    engine.warmup_htf_bar("BTC", bar)

    members = redis_ops.sorted_set_range(hl_closed_candles("BTC", "1d"), "-inf", "+inf")
    assert len(members) == 1

    raw = redis_ops.string_get(hl_features_interval("BTC", "1d"))
    assert raw is not None
    import json
    snap = json.loads(raw)
    assert snap["interval"] == "1d"
    assert snap["updated_ts_ms"] == _1D_MS
    # Backfill carries the bar close as mark_px so the EWMA-accumulating strategies
    # (ewmac, v_reversal) can warm off the per-interval snapshot.
    assert snap["mark_px"] == 105.0


def test_warmup_htf_bar_does_not_touch_1m_snapshot_or_aggregator(redis_ops):
    """Seeding HTF bars must NOT write the 1m snapshot or run the 1m aggregator."""
    from redis_layer.keys import hl_features
    from market_data.candles import ClosedBar

    engine = OnlineFeatureEngine(redis_ops)
    bar = ClosedBar(
        symbol="BTC", timeframe="1d", open_ts_ms=_1D_MS,
        open=100.0, high=110.0, low=90.0, close=105.0,
        volume=10.0, trades=50, bar_count=1440,
    )
    engine.warmup_htf_bar("BTC", bar)

    # No 1m snapshot is created by an HTF-only warmup.
    assert redis_ops.string_get(hl_features("BTC")) is None


def test_warmup_htf_seeds_ewmac_slow_ema(redis_ops):
    """Given >= slow-span 1d bars seeded through the warmup path, the per-interval
    1d snapshot lets hl_ewmac compute a non-None forecast (slow EWMA populated)."""
    import json

    from strategy.plugins.ewmac import EWMACStrategy

    engine = OnlineFeatureEngine(redis_ops)
    from market_data.candles import ClosedBar

    # 300 daily bars on a clean uptrend → fast EMA leads slow → LONG forecast.
    n = 300
    for i in range(n):
        bar = ClosedBar(
            symbol="BTC", timeframe="1d", open_ts_ms=i * _1D_MS,
            open=100.0 + i, high=101.0 + i, low=99.0 + i, close=100.0 + i,
            volume=10.0, trades=50, bar_count=1440,
        )
        engine.warmup_htf_bar("BTC", bar)

    # Replay the per-interval snapshots the way the live TA agent would, one per bar.
    # (The snapshot only carries the LAST bar; to warm the strategy's own EWMAs we
    # feed each bar's snapshot. Reconstruct from closed candles for fidelity.)
    strat = EWMACStrategy(
        {"ewmac_fast_span": 64, "ewmac_slow_span": 256,
         "ewmac_bar_interval_ms": _1D_MS, "ewmac_forecast_threshold": 0.50}
    )
    closes = redis_ops.sorted_set_range(hl_closed_candles("BTC", "1d"), "-inf", "+inf")
    for member, _score in closes:
        c = json.loads(member)
        feats = {
            "symbol": "BTC",
            "updated_ts_ms": c["time"],
            "mark_px": c["close"],
            "atr": 1.0,
        }
        strat.on_bar(feats)

    # Slow EMA is populated (warm) and a forecast is computable.
    assert strat._ema_slow.value is not None
    assert strat._bars_seen >= 256


# ---------------------------------------------------------------------------
# No phantom signals on replay: TA agent seeds its HTF cursor from a snapshot
# already present at _initialize (the backfill output) so the first LIVE close
# is the next evaluation, not the replayed history.
# ---------------------------------------------------------------------------


def _fake_redis_ops():
    import fakeredis

    from redis_layer.client import RedisClient
    from redis_layer.operations import RedisOperations
    from config.schema import RedisConfig

    server = fakeredis.FakeServer()
    client = RedisClient(RedisConfig())
    client._client = fakeredis.FakeRedis(server=server, decode_responses=True)
    client._connected = True
    return client, RedisOperations(client)


def _hl_config():
    from venues.hyperliquid.config import HLConfig

    return HLConfig(
        mainnet_api="http://mainnet", testnet_api="http://testnet",
        mainnet_ws="ws://mainnet", testnet_ws="ws://testnet",
        testnet=True, symbols=["BTC"],
    )


class _FakeStrategy:
    def __init__(self, bar_interval: str) -> None:
        from strategy.meta import StrategyMeta

        self.meta = StrategyMeta(
            setup_id="hl_test", display_name="Test", family="trend",
            valid_regimes=("TRENDING",), capital_pct=0.30,
            management_profile_key="hl_test", bar_interval=bar_interval,
        )
        self.calls = 0

    def on_bar(self, features: dict):
        self.calls += 1
        return None


def test_no_phantom_signal_when_backfilled_snapshot_present_at_init():
    """If the backfill has already written the 1d snapshot before the TA agent
    initializes, the agent must NOT evaluate it (phantom) — the cursor is seeded
    from the backfilled bar so the first eval is the next LIVE close."""
    import json

    from agents.hl_ta_agent import HLTAAgent
    from config.loader import load_config
    from redis_layer.keys import hl_features_interval, system_data_stale

    global_cfg = load_config()
    client, ops = _fake_redis_ops()

    # Backfill writes the 1d snapshot BEFORE the TA agent initializes.
    backfilled = {
        "updated_ts_ms": _1D_MS, "atr": 1500.0, "interval": "1d",
        "symbol": "BTC", "mark_px": 50000.0,
    }
    ops.string_set(hl_features_interval("BTC", "1d"), json.dumps(backfilled))

    agent = HLTAAgent(global_cfg, _hl_config(), client, {"strategies_enabled": []})
    agent._initialize()
    mock_1d = _FakeStrategy("1d")
    agent._strategies["BTC"] = [mock_1d]

    ops.string_set(system_data_stale(), "0")

    # Running cycles against the SAME backfilled snapshot must NOT fire (phantom).
    agent.run_cycle()
    agent.run_cycle()
    assert mock_1d.calls == 0, (
        f"1d strategy fired {mock_1d.calls}x on the backfilled snapshot — phantom signal"
    )

    # A genuinely NEW live 1d close (later ts) fires exactly once.
    live = dict(backfilled, updated_ts_ms=2 * _1D_MS)
    ops.string_set(hl_features_interval("BTC", "1d"), json.dumps(live))
    agent.run_cycle()
    assert mock_1d.calls == 1
