"""The time stop is ONE concept with ONE owner: ``exits/time_stop.py`` (Snag #67).

A horizon is ``N bars of the strategy's clock``, never a flat wall-clock number.
Every site that decides or enforces it must resolve through the owner:

  1. ``target_planner`` — decides, lands on ``plan.time_stop_bars``.
  2. ``HLExecutorAgent`` — enforces ``horizon_seconds(bars, pos.bar_interval)``.
  3. ``backtest.pipeline_backtester`` — enforces ``bars_held >= bars``.
  4. ``backtest.config_adapter._research_frame`` — DERIVES bars from live config,
     never declares its own (the Snag #67 fix: every prior backtest ran clockless
     while live ran a 1h clock).
  5. ``validation.walk_forward`` — enforces ``bars_held >= bars``.
  + ``research.label_generator`` — the vertical barrier reads the plan's bars.

The legacy wall-clock keys (``time_stop_sec`` / ``time_stop_sec_range``) REFUSE
loudly at load: a silent map is how flat-seconds behavior survives a rename.
These tests fail red on a one-legged edit — mutating any single site back to
flat seconds breaks the parametrized horizon table or a parity assertion.
"""

from __future__ import annotations

import time
import types

import fakeredis
import pytest

import strategy.plugins  # noqa: F401 — registration side effect (bar_interval lookup)
from agents.hl_executor_agent import HLExecutorAgent, _OpenPosition
from backtest.config_adapter import _research_frame
from backtest.pipeline_backtester import PipelineBacktester
from config import load_config
from config.hl_runtime_defaults import build_hl_runtime_defaults
from config.schema import RedisConfig
from domain.types import Side
from exits.target_planner import TargetPlan
from exits.time_stop import (
    LEGACY_TIME_STOP_KEYS,
    horizon_seconds,
    resolve_time_stop_bars,
)
from market_data.candles import bar_interval_seconds
from redis_layer.client import RedisClient
from redis_layer.keys import hl_trade_log
from redis_layer.operations import RedisOperations
from research.label_generator import max_hold_bars_from_plan
from strategy import registry
from validation.walk_forward import _SimTradeEngine, WalkForwardConfig

_INTERVALS = ("1m", "15m", "1h", "1d")


# --- the owner's arithmetic (AC1) ------------------------------------------


class TestOwnerArithmetic:
    @pytest.mark.parametrize("interval", _INTERVALS)
    def test_horizon_is_bars_times_the_strategy_clock(self, interval: str) -> None:
        assert horizon_seconds(24, interval) == 24 * bar_interval_seconds(interval)

    @pytest.mark.parametrize("interval", _INTERVALS)
    def test_zero_bars_disables_at_every_interval(self, interval: str) -> None:
        assert horizon_seconds(0, interval) == 0.0

    def test_two_bars_of_1d_is_two_days_not_a_wall_clock_constant(self) -> None:
        assert horizon_seconds(2, "1d") == 172_800.0

    def test_unknown_interval_raises(self) -> None:
        with pytest.raises(ValueError):
            horizon_seconds(1, "7m")


# --- legacy-key refusal (AC2) ----------------------------------------------


class TestLegacyKeyRefusal:
    @pytest.mark.parametrize("key", LEGACY_TIME_STOP_KEYS)
    def test_legacy_key_raises_at_resolve(self, key: str) -> None:
        with pytest.raises(ValueError, match=key):
            resolve_time_stop_bars({key: 3600})

    def test_absent_key_resolves_disabled_never_3600(self) -> None:
        assert resolve_time_stop_bars({}) == 0

    def test_config_load_refuses_legacy_key(self, tmp_path) -> None:
        legacy = tmp_path / "legacy.yaml"
        legacy.write_text(
            "hyperliquid:\n  exits:\n    target_planner:\n      time_stop_sec: 3600\n"
        )
        with pytest.raises(ValueError, match="time_stop_sec"):
            load_config(legacy)

    def test_shipped_config_carries_no_legacy_keys(self) -> None:
        cfg = load_config().hyperliquid.target_planner_config()
        assert not (set(cfg) & set(LEGACY_TIME_STOP_KEYS))

    def test_backtester_refuses_legacy_key(self) -> None:
        with pytest.raises(ValueError, match="time_stop_sec"):
            PipelineBacktester(config={"time_stop_sec": 3600}, capital_usd=10_000.0)

    def test_walk_forward_engine_refuses_legacy_key(self) -> None:
        with pytest.raises(ValueError, match="time_stop_sec"):
            _SimTradeEngine(WalkForwardConfig(), _paper_sim_stub(), {"time_stop_sec": 3600})

    def test_research_frame_refuses_legacy_live_key(self) -> None:
        with pytest.raises(ValueError, match="time_stop_sec"):
            _research_frame("1d", {"taker_fee_entry_bps": 2.5, "time_stop_sec": 3600})


# --- site 1: the planner decides in bars -----------------------------------


class TestPlannerSite:
    def test_plan_carries_bars_not_seconds(self) -> None:
        fields = {f.name for f in __import__("dataclasses").fields(TargetPlan)}
        assert "time_stop_bars" in fields
        assert "time_stop_sec" not in fields


# --- site 2: the executor enforces bars of the position's own clock --------


def _executor(time_stop_bars: int) -> HLExecutorAgent:
    from venues.hyperliquid.config import HLConfig

    config = load_config()
    config.hyperliquid.exits.setdefault("target_planner", {})["time_stop_bars"] = (
        time_stop_bars
    )
    server = fakeredis.FakeServer()
    client = RedisClient(RedisConfig())
    client._client = fakeredis.FakeRedis(server=server, decode_responses=True)
    client._connected = True
    hl_config = HLConfig(
        mainnet_api="http://mainnet",
        testnet_api="http://testnet",
        mainnet_ws="ws://mainnet",
        testnet_ws="ws://testnet",
        testnet=True,
        symbols=["BTC"],
    )
    return HLExecutorAgent(config, hl_config, client, {"risk_pct": 0.01})


def _position(interval: str, filled_ts: float, trade_id: str = "t1") -> _OpenPosition:
    return _OpenPosition(
        symbol="BTC",
        side=Side.LONG,
        size=0.01,
        entry_px=50_000.0,
        filled_ts=filled_ts,
        trade_id=trade_id,
        bar_interval=interval,
    )


class TestExecutorSite:
    @pytest.mark.parametrize("interval", _INTERVALS)
    def test_position_stops_at_n_bars_of_its_own_clock(self, interval: str) -> None:
        agent = _executor(time_stop_bars=2)
        horizon = 2 * bar_interval_seconds(interval)
        expired = _position(interval, filled_ts=time.time() - horizon - 1)
        young = _position(interval, filled_ts=time.time() - horizon / 2)
        assert agent._time_stop_elapsed(expired) is True
        assert agent._time_stop_elapsed(young) is False

    def test_disabled_bars_never_stop(self) -> None:
        agent = _executor(time_stop_bars=0)
        ancient = _position("1m", filled_ts=time.time() - 10 * 86_400)
        assert agent._time_stop_elapsed(ancient) is False

    def test_bar_interval_resolves_from_registry_at_fill(self) -> None:
        agent = _executor(time_stop_bars=0)
        meta = registry.list_registered()[0]
        assert agent._bar_interval_for_setup(meta.setup_id) == meta.bar_interval
        assert agent._bar_interval_for_setup("unknown_setup") == "1m"

    def test_bar_interval_survives_publish_and_rehydrate(self) -> None:
        agent = _executor(time_stop_bars=2)
        pos = _position("1d", filled_ts=time.time())
        payload = agent._position_payload(pos)
        assert payload["bar_interval"] == "1d"
        restored = agent._position_from_payload("BTC", payload)
        assert restored is not None
        assert restored.bar_interval == "1d"

    def test_time_stop_close_journals_its_clock(self) -> None:
        """AC4: a time_stop trade-log row carries the bars and interval that
        produced it, so the exit is explicable after the fact."""
        agent = _executor(time_stop_bars=2)
        ops = RedisOperations(agent.redis_client)
        pos = _position("1d", filled_ts=time.time() - 3 * 86_400, trade_id="t_ts")
        agent._open_positions["BTC"] = pos
        ops.hash_set(
            hl_trade_log("t_ts"),
            {
                "symbol": "BTC",
                "side": "LONG",
                "size": "0.01",
                "fill_px": "50000",
                "filled_ts": str(pos.filled_ts),
            },
        )
        agent._close_position("BTC", 50_100.0, "time_stop", "time_stop")
        row = ops.hash_get(hl_trade_log("t_ts"))
        assert row["exit_reason"] == "time_stop"
        assert row["time_stop_bars"] == "2"
        assert row["bar_interval"] == "1d"


# --- sites 3+4: the harness derives, it does not declare (Snag #67) --------


class TestHarnessSite:
    def test_research_frame_derives_bars_from_live(self) -> None:
        live = {"taker_fee_entry_bps": 2.5, "time_stop_bars": 24}
        assert _research_frame("1d", live)["time_stop_bars"] == 24

    def test_live_and_harness_resolve_the_same_horizon(self) -> None:
        """AC3 — the parity Phase E's reconciliation depends on: for a registered
        1d strategy, the duration the executor would enforce equals the duration
        the harness's bar count spans."""
        live = build_hl_runtime_defaults(load_config())
        bars = resolve_time_stop_bars(live)
        frame = _research_frame("1d", live)
        meta = registry.get_meta("hl_range_reversion")
        assert frame["time_stop_bars"] == bars
        executor_duration = horizon_seconds(bars, meta.bar_interval)
        harness_duration = frame["time_stop_bars"] * bar_interval_seconds(meta.bar_interval)
        assert executor_duration == harness_duration


# --- site 5: walk-forward counts bars --------------------------------------


def _paper_sim_stub():
    from execution.paper_sim import PaperSim

    return PaperSim()


def _candle(ts_ms: int, px: float):
    from domain.events import Candle
    from domain.types import Timeframe

    return types.SimpleNamespace(
        exchange_ts=ts_ms,
        market="BTC",
        timeframe=Timeframe.M1,
        open=px,
        high=px + 1,
        low=px - 1,
        close=px,
        volume=1.0,
        trades=1,
    )


class TestWalkForwardSite:
    def test_engine_resolves_bars_through_the_owner(self) -> None:
        engine = _SimTradeEngine(
            WalkForwardConfig(), _paper_sim_stub(), {"time_stop_bars": 3}
        )
        assert engine._time_stop_bars == 3


# --- the research vertical barrier reads the plan's bars -------------------


class TestLabelGeneratorBarrier:
    def test_barrier_is_the_plan_bars(self) -> None:
        plan = types.SimpleNamespace(time_stop_bars=24)
        assert max_hold_bars_from_plan(plan, default=60) == 24

    def test_disabled_plan_falls_back_to_default(self) -> None:
        plan = types.SimpleNamespace(time_stop_bars=0)
        assert max_hold_bars_from_plan(plan, default=60) == 60


# --- shipped state (AC5): behavior-neutral ---------------------------------


class TestShippedConfigNeutral:
    @pytest.mark.parametrize("interval", _INTERVALS)
    def test_default_config_resolves_to_disabled_at_every_interval(
        self, interval: str
    ) -> None:
        bars = resolve_time_stop_bars(load_config().hyperliquid.target_planner_config())
        assert bars == 0
        assert horizon_seconds(bars, interval) == 0.0
