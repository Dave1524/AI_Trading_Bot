"""Unit tests for the runner-only Chandelier trail (REC 2, HL trade analysis 2026-06-15).

Once a ratchet ladder's priced rungs have all filled, the surviving runner fraction
trails off its favorable extreme each cycle (k_trail × ATR) instead of riding the
last ratcheted rung to the 1-hour time_stop. Priced-rung ratchet behavior is
untouched: the trail only acts AFTER the ladder is exhausted, on the runner.

Geometry mirrors TestTrailingStop in test_hl_executor_lifecycle.py:
  peak 51_000, atr 100, k_trail 3 -> chandelier level 50_700.
"""

from __future__ import annotations

import json
import os
import sys
import time

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "src"))

import fakeredis

from agents.hl_executor_agent import HLExecutorAgent, _OpenPosition
from config.loader import load_config
from config.schema import RedisConfig
from domain.types import Side
from execution.lifecycle import TradeLifecycle
from exits.stop_styles import STOP_STYLE_RATCHET
from redis_layer.client import RedisClient
from redis_layer.keys import hl_features
from redis_layer.operations import RedisOperations
from venues.hyperliquid.config import HLConfig


def _redis() -> tuple[RedisClient, RedisOperations]:
    server = fakeredis.FakeServer()
    client = RedisClient(RedisConfig())
    client._client = fakeredis.FakeRedis(server=server, decode_responses=True)
    client._connected = True
    return client, RedisOperations(client)


def _hl_config() -> HLConfig:
    return HLConfig(
        mainnet_api="http://mainnet",
        testnet_api="http://testnet",
        mainnet_ws="ws://mainnet",
        testnet_ws="ws://testnet",
        testnet=True,
        symbols=["BTC"],
    )


def _risk_config(**overrides: object) -> dict:
    base = {
        "daily_loss_cap_pct": 0.03,
        "max_position_pct": 0.05,
        "max_total_exposure_pct": 0.20,
        "cooldown_sec": 300,
        "risk_pct": 0.01,
        "k_atr": 2.0,
        "breakeven_at_r": 1.0,
        "runner_trail_enabled": True,
    }
    base.update(overrides)
    return base


def _feat(mark: float = 51_000.0, atr: float = 100.0) -> dict:
    return {"updated_ts_ms": 1_000_000, "mark_px": mark, "oracle_px": mark, "atr_1m": atr}


def _agent(client, **risk_overrides) -> HLExecutorAgent:
    return HLExecutorAgent(
        load_config(), _hl_config(), client, _risk_config(**risk_overrides),
        capital_usd=10_000.0,
    )


def _runner_pos(
    *,
    side: Side = Side.LONG,
    stop: float = 50_100.0,
    peak: float = 51_000.0,
    tranches_filled: int = 2,
    size: float = 0.004,
    entry: float = 50_000.0,
) -> _OpenPosition:
    """A ratchet ladder whose two priced rungs filled, runner (size) still open."""
    return _OpenPosition(
        symbol="BTC", side=side, size=size, entry_px=entry,
        stop_loss_px=stop, lifecycle=TradeLifecycle.ACTIVE,
        filled_ts=time.time(), atr_at_entry=100.0, r_distance=150.0,
        peak_mark_px=peak, trade_id="t_runner",
        initial_size=0.02, tp_targets_px=[50_100.0, 50_200.0],
        tp_fractions=[0.4, 0.4], tranches_filled=tranches_filled,
        setup_id="hl_trend_continuation", stop_style=STOP_STYLE_RATCHET,
    )


def _with_pos(pos: _OpenPosition, feat: dict | None = None, **risk_overrides):
    client, ops = _redis()
    agent = _agent(client, **risk_overrides)
    agent._open_positions["BTC"] = pos
    ops.string_set(hl_features("BTC"), json.dumps(feat or _feat()), ttl=None)
    return agent, ops


class TestIsRunnerPhase:
    def test_runner_phase_when_ladder_exhausted_and_size_remains(self):
        agent, _ = _with_pos(_runner_pos(tranches_filled=2, size=0.004))
        assert agent._is_runner_phase(agent._open_positions["BTC"]) is True

    def test_not_runner_phase_while_priced_rung_pending(self):
        agent, _ = _with_pos(_runner_pos(tranches_filled=1, size=0.012))
        assert agent._is_runner_phase(agent._open_positions["BTC"]) is False

    def test_not_runner_phase_without_priced_ladder(self):
        pos = _runner_pos()
        pos.tp_targets_px = []
        agent, _ = _with_pos(pos)
        assert agent._is_runner_phase(pos) is False


class TestRunnerTrailAdvance:
    def test_long_runner_trail_advances_and_marks_trailing(self):
        pos = _runner_pos(side=Side.LONG, stop=50_100.0, peak=51_000.0)
        agent, _ = _with_pos(pos)
        agent._maybe_advance_runner_trail(pos)
        assert pos.stop_loss_px == pytest.approx(50_700.0)  # 51_000 - 3*100
        assert pos.runner_trailing is True

    def test_short_runner_trail_advances_down(self):
        pos = _runner_pos(side=Side.SHORT, stop=49_900.0, peak=49_000.0)
        agent, _ = _with_pos(pos)
        agent._maybe_advance_runner_trail(pos)
        assert pos.stop_loss_px == pytest.approx(49_300.0)  # 49_000 + 3*100
        assert pos.runner_trailing is True

    def test_trail_never_widens_stop(self):
        # peak only 50_100 -> level 49_800 < stop 50_100 -> no move, not marked.
        pos = _runner_pos(side=Side.LONG, stop=50_100.0, peak=50_100.0)
        agent, _ = _with_pos(pos)
        agent._maybe_advance_runner_trail(pos)
        assert pos.stop_loss_px == pytest.approx(50_100.0)
        assert pos.runner_trailing is False

    def test_no_advance_while_priced_rung_pending(self):
        # tranches_filled=1 of 2 -> still in the priced ladder -> ratchet untouched.
        pos = _runner_pos(tranches_filled=1, size=0.012, stop=50_100.0, peak=51_000.0)
        agent, _ = _with_pos(pos)
        agent._maybe_advance_runner_trail(pos)
        assert pos.stop_loss_px == pytest.approx(50_100.0)
        assert pos.runner_trailing is False

    def test_disabled_flag_no_advance(self):
        pos = _runner_pos(side=Side.LONG, stop=50_100.0, peak=51_000.0)
        agent, _ = _with_pos(pos, runner_trail_enabled=False)
        agent._maybe_advance_runner_trail(pos)
        assert pos.stop_loss_px == pytest.approx(50_100.0)
        assert pos.runner_trailing is False

    def test_missing_atr_no_advance_no_crash(self):
        pos = _runner_pos(side=Side.LONG, stop=50_100.0, peak=51_000.0)
        agent, _ = _with_pos(pos, feat={"mark_px": 51_000.0, "oracle_px": 51_000.0})
        agent._maybe_advance_runner_trail(pos)
        assert pos.stop_loss_px == pytest.approx(50_100.0)
        assert pos.runner_trailing is False


class TestManageOneIntegration:
    def test_manage_one_trails_runner(self):
        pos = _runner_pos(side=Side.LONG, stop=50_100.0, peak=51_000.0)
        agent, _ = _with_pos(pos)
        agent._manage_one("BTC")
        assert agent._open_positions["BTC"].stop_loss_px == pytest.approx(50_700.0)
        assert agent._open_positions["BTC"].runner_trailing is True

    def test_manage_one_leaves_priced_ladder_alone(self):
        # TP1 filled, TP2 (50_200) still pending. Mark 50_150 sits below TP2 (no fill)
        # and above the stop; peak 51_000 WOULD trail to 50_700 if the runner trail
        # wrongly ran. It must not: priced rungs still pending -> ratchet untouched.
        pos = _runner_pos(tranches_filled=1, size=0.012, stop=50_100.0, peak=51_000.0)
        agent, _ = _with_pos(pos, feat=_feat(mark=50_150.0))
        agent._manage_one("BTC")
        assert agent._open_positions["BTC"].stop_loss_px == pytest.approx(50_100.0)
        assert agent._open_positions["BTC"].runner_trailing is False


class TestExitAttribution:
    def test_runner_trail_stop_reason(self):
        pos = _runner_pos()
        pos.runner_trailing = True
        assert HLExecutorAgent._stop_exit_reason(pos) == "runner_trail_stop"

    def test_priced_ratchet_stop_reason_when_not_trailing(self):
        pos = _runner_pos(tranches_filled=1)
        assert HLExecutorAgent._stop_exit_reason(pos) == "ratchet_stop"


class TestPayloadRoundTrip:
    def test_runner_trailing_published_and_rehydrated(self):
        pos = _runner_pos()
        pos.runner_trailing = True
        agent, _ = _with_pos(pos)
        payload = agent._position_payload(pos)
        assert payload["runner_trailing"] is True
        restored = agent._position_from_payload("BTC", payload)
        assert restored is not None
        assert restored.runner_trailing is True
