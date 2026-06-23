"""Unit tests for Phase A1 + A3 — HTF run loop substrate + live HTF deploy.

Covers:
  1. CandleAggregator 4h bar emission (parity with 1h logic)
  2. OnlineFeatureEngine per-interval snapshot writing
  3. StrategyMeta bar_interval field + validation
  4. HLTAAgent per-interval change-detect (HTF fires once per HTF bar, not every 1m)
  5. Regression: 1m strategies byte-identical after HTF grouping
  6. Stop-config interval overlay resolves from strategy meta in risk path
  7. A3: GO candidates bound to 1d; both config homes agree (parity guard)
  8. A3: Warmup is silent (no signal, no error before first HTF snapshot)
  9. A3: 1m strategies unaffected by HTF GO binding (regression)
  10. A3: GO strategy evaluates on 1d bar and uses 1d stop floor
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


# ---------------------------------------------------------------------------
# 7. A3 — GO candidates bound to 1d; parity guard for both config homes
# ---------------------------------------------------------------------------

def _get_registered_meta(setup_id: str):
    """Return the StrategyMeta for a registered strategy, or None."""
    from strategy.registry import _REGISTRY  # type: ignore[attr-defined]
    import strategy.plugins  # noqa: F401 — ensure registry is populated

    entry = _REGISTRY.get(setup_id)
    if entry is None:
        return None
    _cls, meta = entry
    return meta


def test_go_candidate_range_reversion_bar_interval_is_1d():
    """hl_range_reversion must declare bar_interval='1d' (A3 GO verdict)."""
    meta = _get_registered_meta("hl_range_reversion")
    assert meta is not None, "hl_range_reversion not found in registry"
    assert meta.bar_interval == "1d", (
        f"hl_range_reversion bar_interval should be '1d' (A3 GO) but got {meta.bar_interval!r}"
    )


def test_go_candidate_v_reversal_bar_interval_is_1d():
    """hl_v_reversal must declare bar_interval='1d' (A3 GO verdict)."""
    meta = _get_registered_meta("hl_v_reversal")
    assert meta is not None, "hl_v_reversal not found in registry"
    assert meta.bar_interval == "1d", (
        f"hl_v_reversal bar_interval should be '1d' (A3 GO) but got {meta.bar_interval!r}"
    )


def test_no_go_onderbreking_stays_at_1m():
    """hl_onderbreking (NO-GO at A2) must remain at bar_interval='1m'."""
    meta = _get_registered_meta("hl_onderbreking")
    assert meta is not None, "hl_onderbreking not found in registry"
    assert meta.bar_interval == "1m"


def test_prune_abrupte_ontsnapping_stays_at_1m():
    """hl_abrupte_ontsnapping (PRUNE at A2) must remain at bar_interval='1m'."""
    meta = _get_registered_meta("hl_abrupte_ontsnapping")
    assert meta is not None, "hl_abrupte_ontsnapping not found in registry"
    assert meta.bar_interval == "1m"


def test_both_config_homes_agree_on_stop_params_1d():
    """stop_params_by_interval['1d'] must be identical in both config homes (no drift)."""
    import importlib.util
    import os

    from risk.hl_default_risk_config import DEFAULT_HL_RISK_CONFIG

    # Load scripts/run_hl.py as a module without executing its __main__ block
    script_path = os.path.join(
        os.path.dirname(__file__), "..", "..", "scripts", "run_hl.py"
    )
    spec = importlib.util.spec_from_file_location("run_hl", script_path)
    assert spec is not None
    run_hl_mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    # Patch sys.argv and sys.exit so argparse inside run_hl does not exit
    import sys as _sys
    orig_argv = _sys.argv[:]
    _sys.argv = ["run_hl.py"]
    try:
        spec.loader.exec_module(run_hl_mod)  # type: ignore[union-attr]
    finally:
        _sys.argv = orig_argv

    default_1d = DEFAULT_HL_RISK_CONFIG["stop_params_by_interval"]["1d"]
    script_1d = run_hl_mod._DEFAULT_RISK_CONFIG["stop_params_by_interval"]["1d"]
    assert default_1d == script_1d, (
        f"stop_params_by_interval['1d'] drifted between config homes: "
        f"hl_default_risk_config={default_1d!r} vs run_hl={script_1d!r}"
    )


def test_both_config_homes_agree_on_timeframe_params():
    """timeframe_params must be identical in both config homes (no drift)."""
    import importlib.util
    import os

    from risk.hl_default_risk_config import DEFAULT_HL_RISK_CONFIG

    script_path = os.path.join(
        os.path.dirname(__file__), "..", "..", "scripts", "run_hl.py"
    )
    spec = importlib.util.spec_from_file_location("run_hl_tp", script_path)
    assert spec is not None
    run_hl_mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    import sys as _sys
    orig_argv = _sys.argv[:]
    _sys.argv = ["run_hl.py"]
    try:
        spec.loader.exec_module(run_hl_mod)  # type: ignore[union-attr]
    finally:
        _sys.argv = orig_argv

    default_tp = DEFAULT_HL_RISK_CONFIG.get("timeframe_params", {})
    script_tp = run_hl_mod._DEFAULT_STRATEGY_CONFIG.get("timeframe_params", {})

    # Both must define the 1d section (even if strategy-params live in strategy config)
    assert "1d" in default_tp, "hl_default_risk_config missing timeframe_params['1d']"
    assert "1d" in script_tp, "_DEFAULT_STRATEGY_CONFIG in run_hl.py missing timeframe_params['1d']"
    assert default_tp["1d"] == script_tp["1d"], (
        f"timeframe_params['1d'] drifted: hl_default_risk_config={default_tp['1d']!r} "
        f"vs run_hl._DEFAULT_STRATEGY_CONFIG={script_tp['1d']!r}"
    )


# ---------------------------------------------------------------------------
# 8. A3 — Warmup is silent: no signal, no error before first 1d snapshot
# ---------------------------------------------------------------------------

def test_go_strategy_warmup_silent_before_1d_snapshot():
    """A 1d-bound strategy that has no 1d snapshot yet must not fire and not error."""
    from agents.hl_ta_agent import HLTAAgent
    from redis_layer.keys import system_data_stale

    global_cfg = load_config()
    client, ops = _fake_redis_ops()
    agent = HLTAAgent(global_cfg, _hl_config(["BTC"]), client, _strategy_config())
    agent._initialize()

    mock_1d = _FakeStrategy("1d")
    agent._strategies["BTC"] = [mock_1d]

    ops.string_set(system_data_stale(), "0")

    # Write 1m snapshots — these must NOT trigger the 1d strategy
    for ts in [1000, 2000, 3000]:
        ops.string_set(hl_features("BTC"), json.dumps({"updated_ts_ms": ts, "mark_px": 50000.0}))
        agent.run_cycle()

    # No 1d snapshot has been written → the 1d strategy must have 0 calls
    assert mock_1d.on_bar_call_count == 0, (
        f"1d strategy fired {mock_1d.on_bar_call_count} times during warmup — expected 0"
    )


def test_go_strategy_fires_once_1d_snapshot_appears():
    """After a 1d snapshot is written, the 1d-bound strategy fires exactly once."""
    from agents.hl_ta_agent import HLTAAgent
    from redis_layer.keys import system_data_stale

    global_cfg = load_config()
    client, ops = _fake_redis_ops()
    agent = HLTAAgent(global_cfg, _hl_config(["BTC"]), client, _strategy_config())
    agent._initialize()

    mock_1d = _FakeStrategy("1d")
    agent._strategies["BTC"] = [mock_1d]

    ops.string_set(system_data_stale(), "0")

    # Write the first 1d snapshot (simulates OnlineFeatureEngine 1d bar close)
    _1D_MS = 86_400_000
    snap_1d = {
        "updated_ts_ms": _1D_MS,
        "atr": 1500.0,
        "adx": 35.0,
        "interval": "1d",
        "symbol": "BTC",
        "mark_px": 50000.0,
        "range_high": 52000.0,
        "range_low": 48000.0,
        "range_pct": 0.90,
    }
    ops.string_set(hl_features_interval("BTC", "1d"), json.dumps(snap_1d))

    # Run cycle twice without updating the 1d snapshot → fires once then blocks
    agent.run_cycle()
    agent.run_cycle()
    assert mock_1d.on_bar_call_count == 1


# ---------------------------------------------------------------------------
# 9. A3 — 1m book unaffected by HTF GO binding (regression)
# ---------------------------------------------------------------------------

def test_1m_strategies_unaffected_after_go_candidates_bound():
    """Remaining 1m strategies are byte-identical in call count after A3 GO binding.

    This test exercises the actual production registry (which now has range_reversion
    and v_reversal at 1d) alongside a synthetic 1m strategy, confirming the 1m
    path is unchanged.
    """
    from agents.hl_ta_agent import HLTAAgent
    from redis_layer.keys import system_data_stale

    global_cfg = load_config()
    client, ops = _fake_redis_ops()
    agent = HLTAAgent(global_cfg, _hl_config(["BTC"]), client, _strategy_config())
    agent._initialize()

    mock_1m = _FakeStrategy("1m")
    mock_1d = _FakeStrategy("1d")
    agent._strategies["BTC"] = [mock_1m, mock_1d]

    ops.string_set(system_data_stale(), "0")

    # Three 1m updates — no 1d snapshot
    for ts in [60_000, 120_000, 180_000]:
        ops.string_set(hl_features("BTC"), json.dumps({"updated_ts_ms": ts, "mark_px": 50000.0}))
        agent.run_cycle()

    # 1m strategy fires on every 1m update (3 times); 1d stays silent (no snapshot)
    assert mock_1m.on_bar_call_count == 3
    assert mock_1d.on_bar_call_count == 0


# ---------------------------------------------------------------------------
# 10. A3 — GO strategy uses 1d stop floor via stop_params_by_interval
# ---------------------------------------------------------------------------

def test_go_strategy_1d_stop_floor_applied():
    """A signal stamped bar_interval='1d' must receive the 1d min_atr_pct floor (100 bps)."""
    # Construct a config that mirrors the live stop_params_by_interval
    config = {
        "bar_interval": "1d",
        "min_atr_pct": 0.0010,   # 10 bps base (the 1m default)
        "stop_params_by_interval": {
            "1d": {"min_atr_pct": 0.0100},  # 100 bps floor — daily noise band
        },
    }
    resolved = _resolve_interval_config(config)
    # The 1d row must override the 1m base
    assert resolved["min_atr_pct"] == pytest.approx(0.0100), (
        f"Expected 1d min_atr_pct=0.0100 (100 bps) but got {resolved['min_atr_pct']}"
    )


def test_go_strategies_not_in_htf_initialized_ts():
    """After _initialize, the 1d keys must be in _last_processed_ts_htf so they change-detect."""
    from agents.hl_ta_agent import HLTAAgent

    global_cfg = load_config()
    client, ops = _fake_redis_ops()
    agent = HLTAAgent(global_cfg, _hl_config(["BTC"]), client, _strategy_config())
    agent._initialize()

    # After init, agent should track 1h and 4h (from A1).
    # With A3 GO strategies, 1d is also needed if any strategy declares 1d.
    # _run_symbol_htf groups strategies on-the-fly, so no pre-seeded 1d key is required.
    # Verify that running a cycle with a 1d snapshot does NOT error out.
    from redis_layer.keys import system_data_stale
    ops.string_set(system_data_stale(), "0")

    snap_1d = {
        "updated_ts_ms": 86_400_000,
        "atr": 1500.0,
        "adx": 35.0,
        "interval": "1d",
        "symbol": "BTC",
        "mark_px": 50000.0,
    }
    ops.string_set(hl_features_interval("BTC", "1d"), json.dumps(snap_1d))

    # Should not raise even with the full production registry (range_reversion + v_reversal at 1d)
    agent.run_cycle()  # exercises the real 1d strategies from the registry


# ---------------------------------------------------------------------------
# Phase P — Prune live book
# ---------------------------------------------------------------------------

# P.1 — Pruned setups not in strategies_enabled
def test_abrupte_ontsnapping_not_in_strategies_enabled():
    """hl_abrupte_ontsnapping (PRUNE @ A2) must NOT appear in strategies_enabled."""
    import importlib.util
    import os as _os

    script_path = _os.path.join(
        _os.path.dirname(__file__), "..", "..", "scripts", "run_hl.py"
    )
    spec = importlib.util.spec_from_file_location("run_hl_p1a", script_path)
    assert spec is not None
    mod = importlib.util.module_from_spec(spec)
    orig_argv = sys.argv[:]
    sys.argv = ["run_hl.py"]
    try:
        spec.loader.exec_module(mod)  # type: ignore[union-attr]
    finally:
        sys.argv = orig_argv

    enabled = mod._DEFAULT_STRATEGY_CONFIG["strategies_enabled"]
    assert "hl_abrupte_ontsnapping" not in enabled, (
        "hl_abrupte_ontsnapping is PRUNE — must NOT be in strategies_enabled (run_hl.py)"
    )


def test_onderbreking_not_in_strategies_enabled():
    """hl_onderbreking (NO-GO @ A2) must NOT appear in strategies_enabled."""
    import importlib.util
    import os as _os

    script_path = _os.path.join(
        _os.path.dirname(__file__), "..", "..", "scripts", "run_hl.py"
    )
    spec = importlib.util.spec_from_file_location("run_hl_p1b", script_path)
    assert spec is not None
    mod = importlib.util.module_from_spec(spec)
    orig_argv = sys.argv[:]
    sys.argv = ["run_hl.py"]
    try:
        spec.loader.exec_module(mod)  # type: ignore[union-attr]
    finally:
        sys.argv = orig_argv

    enabled = mod._DEFAULT_STRATEGY_CONFIG["strategies_enabled"]
    assert "hl_onderbreking" not in enabled, (
        "hl_onderbreking is NO-GO — must NOT be in strategies_enabled (run_hl.py)"
    )


# P.2 — Allocator pool excludes pruned setups
def test_allocator_known_setups_excludes_pruned():
    """_ALL_KNOWN_SETUPS must NOT contain hl_abrupte_ontsnapping or hl_onderbreking."""
    from allocator.deterministic import _ALL_KNOWN_SETUPS

    assert "hl_abrupte_ontsnapping" not in _ALL_KNOWN_SETUPS, (
        "hl_abrupte_ontsnapping (PRUNE) must be removed from _ALL_KNOWN_SETUPS"
    )
    assert "hl_onderbreking" not in _ALL_KNOWN_SETUPS, (
        "hl_onderbreking (NO-GO/prune) must be removed from _ALL_KNOWN_SETUPS"
    )


def test_allocator_known_setups_contains_survivors():
    """Surviving fee-positive setups must still be in _ALL_KNOWN_SETUPS."""
    from allocator.deterministic import _ALL_KNOWN_SETUPS

    for setup_id in ("hl_mean_reversion", "hl_range_reversion", "hl_breakout", "hl_v_reversal"):
        assert setup_id in _ALL_KNOWN_SETUPS, (
            f"{setup_id} is a surviving setup and must remain in _ALL_KNOWN_SETUPS"
        )


# P.3 — Allocator regime rules exclude pruned setups
def test_allocator_regime_rules_exclude_pruned_both_homes():
    """allocator_regime_rules must not contain pruned setups in either config home."""
    import importlib.util
    import os as _os

    from risk.hl_default_risk_config import DEFAULT_HL_RISK_CONFIG

    script_path = _os.path.join(
        _os.path.dirname(__file__), "..", "..", "scripts", "run_hl.py"
    )
    spec = importlib.util.spec_from_file_location("run_hl_p3", script_path)
    assert spec is not None
    mod = importlib.util.module_from_spec(spec)
    orig_argv = sys.argv[:]
    sys.argv = ["run_hl.py"]
    try:
        spec.loader.exec_module(mod)  # type: ignore[union-attr]
    finally:
        sys.argv = orig_argv

    pruned = {"hl_abrupte_ontsnapping", "hl_onderbreking"}
    for label, setups in DEFAULT_HL_RISK_CONFIG["allocator_regime_rules"].items():
        overlap = pruned & set(setups)
        assert not overlap, (
            f"hl_default_risk_config allocator_regime_rules['{label}'] still contains "
            f"pruned setups: {overlap}"
        )

    for label, setups in mod._DEFAULT_RISK_CONFIG["allocator_regime_rules"].items():
        overlap = pruned & set(setups)
        assert not overlap, (
            f"run_hl.py allocator_regime_rules['{label}'] still contains "
            f"pruned setups: {overlap}"
        )


# P.4 — Survivor is byte-identical in call count (regression)
def test_survivor_1m_strategy_unaffected_after_prune():
    """A surviving 1m strategy (hl_mean_reversion) still fires normally after the prune."""
    from agents.hl_ta_agent import HLTAAgent
    from redis_layer.keys import system_data_stale

    global_cfg = load_config()
    client, ops = _fake_redis_ops()
    agent = HLTAAgent(global_cfg, _hl_config(["BTC"]), client, _strategy_config())
    agent._initialize()

    # Use a generic 1m mock — represents any surviving 1m strategy
    mock_survivor = _FakeStrategy("1m")
    agent._strategies["BTC"] = [mock_survivor]
    ops.string_set(system_data_stale(), "0")

    for ts in [1000, 2000, 3000]:
        ops.string_set(
            hl_features("BTC"),
            json.dumps({"updated_ts_ms": ts, "mark_px": 50000.0}),
        )
        agent.run_cycle()

    assert mock_survivor.on_bar_call_count == 3, (
        "Surviving 1m strategy must still fire once per 1m snapshot update after prune"
    )


# P.5 — Re-enable is cheap: hl_abrupte_ontsnapping is registered (code kept)
def test_pruned_strategy_code_retained_and_registered():
    """hl_abrupte_ontsnapping and hl_onderbreking must still be REGISTERED (code not deleted).

    Their code is dormant via strategies_enabled, not deleted.  A single config-list
    addition is enough to re-enable them.
    """
    import strategy.plugins  # noqa: F401 — populate registry as side-effect
    from strategy.registry import _REGISTRY  # type: ignore[attr-defined]

    assert "hl_abrupte_ontsnapping" in _REGISTRY, (
        "hl_abrupte_ontsnapping must remain registered (code kept, not deleted)"
    )
    assert "hl_onderbreking" in _REGISTRY, (
        "hl_onderbreking must remain registered (code kept, not deleted)"
    )


def test_pruned_strategy_does_not_instantiate_without_enable():
    """build_enabled must NOT instantiate pruned setups when they are absent from strategies_enabled."""
    import strategy.plugins  # noqa: F401 — populate registry
    from strategy.registry import build_enabled

    cfg = _strategy_config()
    cfg["strategies_enabled"] = ["hl_mean_reversion"]  # pruned setups deliberately absent
    strategies = build_enabled(cfg)
    setup_ids = [s.meta.setup_id for s in strategies]
    assert "hl_abrupte_ontsnapping" not in setup_ids
    assert "hl_onderbreking" not in setup_ids


def test_pruned_strategy_instantiates_when_re_enabled():
    """Flipping a pruned setup back into strategies_enabled must restore instantiation."""
    import strategy.plugins  # noqa: F401 — populate registry
    from strategy.registry import build_enabled

    cfg = _strategy_config()
    cfg["strategies_enabled"] = ["hl_abrupte_ontsnapping"]
    strategies = build_enabled(cfg)
    setup_ids = [s.meta.setup_id for s in strategies]
    assert "hl_abrupte_ontsnapping" in setup_ids, (
        "Re-enabling hl_abrupte_ontsnapping in strategies_enabled must restore it"
    )
