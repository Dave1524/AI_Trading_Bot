"""Unit tests for Phase A1 — HTF run loop substrate.

Covers:
  1. CandleAggregator 4h bar emission (parity with 1h logic)
  2. OnlineFeatureEngine per-interval snapshot writing
  3. StrategyMeta bar_interval field + validation
  4. HLTAAgent per-interval change-detect (HTF fires once per HTF bar, not every 1m)
  5. Regression: 1m strategies byte-identical after HTF grouping
  6. Stop-config interval overlay resolves from strategy meta in risk path
"""

from __future__ import annotations

import json
import os
import sys
import time

import fakeredis
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "src"))

from config.loader import load_config
from config.schema import RedisConfig
from domain.events import Candle
from domain.types import Side, Timeframe
from exits.stop_engine import compute_stop_plan, _resolve_interval_config
from features.online import OnlineFeatureEngine
from market_data.candles import CandleAggregator, KNOWN_BAR_INTERVALS
from redis_layer.client import RedisClient
from redis_layer.keys import hl_features, hl_features_interval, hl_signals
from redis_layer.operations import RedisOperations
from strategy.meta import KNOWN_BAR_INTERVALS as META_BAR_INTERVALS, StrategyMeta
from strategy.base import Signal
from venues.hyperliquid.config import HLConfig

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _fake_redis_ops() -> tuple[RedisClient, RedisOperations]:
    server = fakeredis.FakeServer()
    client = RedisClient(RedisConfig())
    client._client = fakeredis.FakeRedis(server=server, decode_responses=True)
    client._connected = True
    return client, RedisOperations(client)


def _make_candle(
    symbol: str = "BTC",
    ts_ms: int = 0,
    price: float = 50000.0,
) -> Candle:
    return Candle(
        market=symbol,
        timeframe=Timeframe.M1,
        exchange_ts=ts_ms,
        open=price,
        high=price + 10,
        low=price - 10,
        close=price,
        volume=100.0,
        trades=10,
    )


def _hl_config(symbols: list[str] | None = None) -> HLConfig:
    return HLConfig(
        mainnet_api="http://mainnet",
        testnet_api="http://testnet",
        mainnet_ws="ws://mainnet",
        testnet_ws="ws://testnet",
        testnet=True,
        symbols=symbols or ["BTC"],
    )


def _strategy_config() -> dict:
    return {
        "strategies_enabled": [],
        "imbalance_min": 0.10,
        "confidence": 0.65,
        "default_size": 1.0,
        "adx_trend_min": 25.0,
        "spread_bps_lockout": 20.0,
        "vol_lockout_atr_bps": 100.0,
        "z_threshold": 1.5,
        "vol_cap_bps": 100.0,
        "compression_ratio": 0.90,
        "atr_window": 20,
        "spread_cap_bps": 15.0,
        "imbalance_threshold": 0.05,
        "adx_range_max": 20.0,
        "pre_trade_min_fields": 5,
        "pre_trade_blocking": False,
    }


# ---------------------------------------------------------------------------
# 1. KNOWN_BAR_INTERVALS constant — shared across meta and aggregator
# ---------------------------------------------------------------------------

def test_known_bar_intervals_includes_4h():
    assert "4h" in KNOWN_BAR_INTERVALS
    assert "4h" in META_BAR_INTERVALS


def test_known_bar_intervals_includes_core_set():
    for iv in ("1m", "5m", "15m", "1h", "4h"):
        assert iv in KNOWN_BAR_INTERVALS


# ---------------------------------------------------------------------------
# 2. StrategyMeta bar_interval field
# ---------------------------------------------------------------------------

def _meta(**overrides) -> StrategyMeta:
    base = dict(
        setup_id="hl_test",
        display_name="Test",
        family="trend",
        valid_regimes=("TRENDING",),
        capital_pct=0.30,
        management_profile_key="hl_test",
    )
    base.update(overrides)
    return StrategyMeta(**base)


def test_strategy_meta_bar_interval_defaults_to_1m():
    m = _meta()
    assert m.bar_interval == "1m"


def test_strategy_meta_bar_interval_accepts_1h():
    m = _meta(bar_interval="1h")
    assert m.bar_interval == "1h"


def test_strategy_meta_bar_interval_accepts_4h():
    m = _meta(bar_interval="4h")
    assert m.bar_interval == "4h"


def test_strategy_meta_bar_interval_rejects_unknown():
    with pytest.raises(ValueError, match="bar_interval"):
        _meta(bar_interval="3h")


def test_strategy_meta_bar_interval_in_to_dict():
    m = _meta(bar_interval="1h")
    d = m.to_dict()
    assert d["bar_interval"] == "1h"


def test_strategy_meta_to_dict_1m_roundtrips():
    import json
    m = _meta()
    raw = json.dumps(m.to_dict())
    again = json.loads(raw)
    assert again["bar_interval"] == "1m"


# ---------------------------------------------------------------------------
# 3. CandleAggregator 4h emission
# ---------------------------------------------------------------------------

_1M_MS = 60_000
_4H_MS = 14_400_000


def _feed_candles(agg: CandleAggregator, count: int, base_ts: int = 0) -> list:
    """Feed `count` consecutive 1m candles; return all emitted ClosedBars."""
    all_bars = []
    for i in range(count):
        ts = base_ts + i * _1M_MS
        candle = _make_candle(ts_ms=ts)
        all_bars.extend(agg.on_1m_close(candle))
    return all_bars


def test_4h_bar_emits_on_241st_1m_bar():
    """The 241st 1m bar crosses the second 4h boundary — a 4h ClosedBar is emitted."""
    agg = CandleAggregator()
    # 240 bars = exactly one 4h bucket (0ms → 14_400_000ms).
    # The 241st bar (ts=14_400_000) crosses into the NEXT bucket, triggering emission.
    bars = _feed_candles(agg, 241)
    four_h_bars = [b for b in bars if b.timeframe == "4h"]
    assert len(four_h_bars) == 1


def test_4h_bar_aggregates_240_1m_bars():
    agg = CandleAggregator()
    bars = _feed_candles(agg, 241)
    four_h = [b for b in bars if b.timeframe == "4h"][0]
    assert four_h.bar_count == 240


def test_4h_bar_ohlcv_correct():
    agg = CandleAggregator()
    bars = _feed_candles(agg, 241, base_ts=0)
    four_h = [b for b in bars if b.timeframe == "4h"][0]
    assert four_h.timeframe == "4h"
    assert four_h.symbol == "BTC"
    assert four_h.volume == pytest.approx(240 * 100.0)


def test_4h_partial_in_current_partial_bars():
    agg = CandleAggregator()
    _feed_candles(agg, 5)
    partials = agg.current_partial_bars()
    assert any(b.timeframe == "4h" for b in partials)


def test_4h_emits_twice_after_480_1m_bars():
    agg = CandleAggregator()
    bars = _feed_candles(agg, 481)
    four_h_bars = [b for b in bars if b.timeframe == "4h"]
    assert len(four_h_bars) == 2


# ---------------------------------------------------------------------------
# 4. OnlineFeatureEngine per-interval snapshot
# ---------------------------------------------------------------------------

def test_htf_snapshot_written_on_1h_close(fake_redis_server):
    server = fakeredis.FakeServer()
    rc = RedisClient(RedisConfig())
    rc._client = fakeredis.FakeRedis(server=server, decode_responses=True)
    rc._connected = True
    ops = RedisOperations(rc)
    engine = OnlineFeatureEngine(ops)

    # Feed 61 1m bars to trigger a 1h close (60 bars in first bucket + 1 that crosses)
    _1H_MS = 3_600_000
    for i in range(61):
        candle = _make_candle(ts_ms=i * _1M_MS)
        engine.on_event(candle)

    raw = ops.string_get(hl_features_interval("BTC", "1h"))
    assert raw is not None, "hl:features:BTC:1h:latest should be written on 1h close"
    snap = json.loads(raw)
    # Must have generic keys (no _1h suffix)
    assert "atr" in snap
    assert "adx" in snap
    assert "interval" in snap
    assert snap["interval"] == "1h"
    assert snap["symbol"] == "BTC"


def test_htf_snapshot_written_on_4h_close(fake_redis_server):
    server = fakeredis.FakeServer()
    rc = RedisClient(RedisConfig())
    rc._client = fakeredis.FakeRedis(server=server, decode_responses=True)
    rc._connected = True
    ops = RedisOperations(rc)
    engine = OnlineFeatureEngine(ops)

    for i in range(241):
        candle = _make_candle(ts_ms=i * _1M_MS)
        engine.on_event(candle)

    raw = ops.string_get(hl_features_interval("BTC", "4h"))
    assert raw is not None, "hl:features:BTC:4h:latest should be written on 4h close"
    snap = json.loads(raw)
    assert snap["interval"] == "4h"
    assert "atr" in snap
    assert "range_high" in snap  # range_* keys present (may be None during warmup)


def test_1m_snapshot_unchanged_after_htf_close(fake_redis_server):
    """hl:features:{sym}:latest byte-identical to pre-A1 after a 1h close."""
    server = fakeredis.FakeServer()
    rc = RedisClient(RedisConfig())
    rc._client = fakeredis.FakeRedis(server=server, decode_responses=True)
    rc._connected = True
    ops = RedisOperations(rc)
    engine = OnlineFeatureEngine(ops)

    for i in range(61):
        candle = _make_candle(ts_ms=i * _1M_MS)
        engine.on_event(candle)

    raw_1m = ops.string_get(hl_features("BTC"))
    assert raw_1m is not None
    snap_1m = json.loads(raw_1m)
    # Must still carry the 1m-suffixed keys
    assert "atr_1m" in snap_1m
    assert "adx_1m" in snap_1m
    # Must NOT contain generic unsuffixed "atr" (those live in the interval snapshot)
    assert "atr" not in snap_1m


def test_htf_snapshot_updated_ts_matches_bar_close():
    """updated_ts_ms in the 1h snapshot matches the 1h bar's open_ts_ms."""
    server = fakeredis.FakeServer()
    rc = RedisClient(RedisConfig())
    rc._client = fakeredis.FakeRedis(server=server, decode_responses=True)
    rc._connected = True
    ops = RedisOperations(rc)
    engine = OnlineFeatureEngine(ops)

    _1H_MS = 3_600_000
    for i in range(61):
        candle = _make_candle(ts_ms=i * _1M_MS)
        engine.on_event(candle)

    raw = ops.string_get(hl_features_interval("BTC", "1h"))
    snap = json.loads(raw)
    # The 1h bar started at ts=0 (first bucket), so updated_ts_ms should be 0
    assert snap["updated_ts_ms"] == 0


# ---------------------------------------------------------------------------
# 5. HLTAAgent per-interval evaluation
# ---------------------------------------------------------------------------

class _FakeStrategy:
    """Minimal stand-in for a strategy in HLTAAgent tests.

    Sets meta on the INSTANCE so _strategy_interval(getattr(strategy, "meta"))
    picks it up without polluting the shared MagicMock class.
    """

    def __init__(self, bar_interval: str = "1m") -> None:
        self.meta = _meta(bar_interval=bar_interval)
        self._calls: int = 0

    def on_bar(self, features: dict):
        self._calls += 1
        return None

    @property
    def on_bar_call_count(self) -> int:
        return self._calls


def _make_htf_mock_strategy(bar_interval: str = "1h") -> _FakeStrategy:
    return _FakeStrategy(bar_interval=bar_interval)


def _make_1m_mock_strategy() -> _FakeStrategy:
    return _FakeStrategy("1m")


def test_htf_strategy_evaluates_once_per_1h_bar():
    """A 1h-bound strategy must fire once when the 1h snapshot updates, not each 1m cycle."""
    from agents.hl_ta_agent import HLTAAgent
    from redis_layer.keys import system_data_stale

    global_cfg = load_config()
    client, ops = _fake_redis_ops()
    agent = HLTAAgent(global_cfg, _hl_config(["BTC"]), client, _strategy_config())
    agent._initialize()

    htf_mock = _make_htf_mock_strategy("1h")
    agent._strategies["BTC"] = [htf_mock]

    # Mark data as fresh
    ops.string_set(system_data_stale(), "0")

    # Write a 1h snapshot (simulates OnlineFeatureEngine 1h bar close)
    snap_1h = {"updated_ts_ms": 3600000, "atr": 200.0, "adx": 30.0, "interval": "1h", "symbol": "BTC", "mark_px": 50000.0}
    ops.string_set(hl_features_interval("BTC", "1h"), json.dumps(snap_1h))

    # Run cycle 3 times without updating the 1h snapshot
    agent.run_cycle()
    agent.run_cycle()
    agent.run_cycle()
    # Strategy should have been called exactly once (change-detect blocks repeats)
    assert htf_mock.on_bar_call_count == 1


def test_htf_strategy_evaluates_again_on_new_1h_bar():
    """After a second 1h snapshot update, the HTF strategy fires a second time."""
    from agents.hl_ta_agent import HLTAAgent
    from redis_layer.keys import system_data_stale

    global_cfg = load_config()
    client, ops = _fake_redis_ops()
    agent = HLTAAgent(global_cfg, _hl_config(["BTC"]), client, _strategy_config())
    agent._initialize()

    htf_mock = _make_htf_mock_strategy("1h")
    agent._strategies["BTC"] = [htf_mock]

    ops.string_set(system_data_stale(), "0")

    snap_1h = {"updated_ts_ms": 3600000, "atr": 200.0, "adx": 30.0, "interval": "1h", "symbol": "BTC", "mark_px": 50000.0}
    ops.string_set(hl_features_interval("BTC", "1h"), json.dumps(snap_1h))
    agent.run_cycle()
    assert htf_mock.on_bar_call_count == 1

    # Second 1h bar
    snap_1h["updated_ts_ms"] = 7200000
    ops.string_set(hl_features_interval("BTC", "1h"), json.dumps(snap_1h))
    agent.run_cycle()
    assert htf_mock.on_bar_call_count == 2


def test_1m_strategy_unaffected_by_htf_grouping():
    """Regression: 1m strategies fire on every 1m snapshot update as before."""
    from agents.hl_ta_agent import HLTAAgent
    from redis_layer.keys import system_data_stale

    global_cfg = load_config()
    client, ops = _fake_redis_ops()
    agent = HLTAAgent(global_cfg, _hl_config(["BTC"]), client, _strategy_config())
    agent._initialize()

    mock_1m = _make_1m_mock_strategy()
    agent._strategies["BTC"] = [mock_1m]

    ops.string_set(system_data_stale(), "0")

    for ts in [1000, 2000, 3000]:
        ops.string_set(
            hl_features("BTC"),
            json.dumps({"updated_ts_ms": ts, "mark_px": 50000.0, "atr_1m": 100.0}),
        )
        agent.run_cycle()

    assert mock_1m.on_bar_call_count == 3


def test_1m_and_htf_strategies_coexist():
    """A 1m strategy fires on 1m updates; a 1h strategy fires only on 1h updates."""
    from agents.hl_ta_agent import HLTAAgent
    from redis_layer.keys import system_data_stale

    global_cfg = load_config()
    client, ops = _fake_redis_ops()
    agent = HLTAAgent(global_cfg, _hl_config(["BTC"]), client, _strategy_config())
    agent._initialize()

    mock_1m = _make_1m_mock_strategy()
    mock_1h = _make_htf_mock_strategy("1h")
    agent._strategies["BTC"] = [mock_1m, mock_1h]

    ops.string_set(system_data_stale(), "0")

    # Three 1m updates; only one 1h snapshot
    for ts in [1000, 2000, 3000]:
        ops.string_set(hl_features("BTC"), json.dumps({"updated_ts_ms": ts, "mark_px": 50000.0}))
        agent.run_cycle()

    snap_1h = {"updated_ts_ms": 3600000, "atr": 200.0, "adx": 30.0, "interval": "1h", "symbol": "BTC", "mark_px": 50000.0}
    ops.string_set(hl_features_interval("BTC", "1h"), json.dumps(snap_1h))
    agent.run_cycle()

    # 1m fired 3 times (ts 1000, 2000, 3000); NOT again on the 4th cycle (no 1m update)
    assert mock_1m.on_bar_call_count == 3
    # 1h fired once (on the 4th cycle after the snapshot appeared)
    assert mock_1h.on_bar_call_count == 1


# ---------------------------------------------------------------------------
# 6. Stop config interval overlay via strategy meta
# ---------------------------------------------------------------------------

def test_stop_config_interval_overlay_for_1h_strategy():
    """_resolve_interval_config applies stop_params_by_interval for a 1h entry."""
    config = {
        "bar_interval": "1h",
        "min_atr_pct": 0.0010,
        "stop_params_by_interval": {
            "1h": {"min_atr_pct": 0.0050},
        },
    }
    resolved = _resolve_interval_config(config)
    assert resolved["min_atr_pct"] == pytest.approx(0.0050)


def test_stop_config_1m_no_overlay():
    """1m (default) path: _resolve_interval_config returns config unchanged."""
    config = {
        "min_atr_pct": 0.0010,
        "stop_params_by_interval": {
            "1h": {"min_atr_pct": 0.0050},
        },
    }
    resolved = _resolve_interval_config(config)
    # No bar_interval key → 1m default → no overlay
    assert resolved["min_atr_pct"] == pytest.approx(0.0010)
    assert resolved is config  # no-op returns the same object


def test_stop_config_4h_overlay():
    config = {
        "bar_interval": "4h",
        "min_atr_pct": 0.0010,
        "stop_params_by_interval": {
            "4h": {"min_atr_pct": 0.0150},
        },
    }
    resolved = _resolve_interval_config(config)
    assert resolved["min_atr_pct"] == pytest.approx(0.0150)
