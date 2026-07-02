"""Post-stop same-side cooldown + fee-inclusive session drawdown (2026-07-02 fix).

Root cause of the -$300 drawdown day: hl_mean_reversion re-shorted the same
symbol seconds after a genuine stop-out (12-32s holds), and the session
drawdown pause fired on GROSS PnL so ~$81 of fees were invisible to the guard.
Replay over 7 days of live trades validated a 15-min post-stop same-side
cooldown (+3.34R -> +11.41R kept) and refuted entry-side trend filters.
"""

from __future__ import annotations

import json
import logging
import os
import sys
import time

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "src"))

from agents.hl_executor_agent import HLExecutorAgent, _OpenPosition
from config.app_timezone import current_trading_day
from config.loader import load_config
from config.schema import RedisConfig
from domain.types import Side
from exits.stop_styles import STOP_STYLE_RATCHET
from redis_layer.client import RedisClient
from redis_layer.keys import hl_executor_paused, hl_trade_log
from redis_layer.operations import RedisOperations
from strategy.base import Signal
from venues.hyperliquid.config import HLConfig


def _redis() -> tuple[RedisClient, RedisOperations]:
    import fakeredis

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
        symbols=["BTC", "ETH"],
    )


def _risk_config(**overrides) -> dict:
    cfg = {
        "daily_loss_cap_pct": 0.03,
        "session_drawdown_pause_pct": 0.02,
        "max_position_pct": 0.05,
        "max_total_exposure_pct": 0.20,
        "cooldown_sec": 300,
        "max_consecutive_rejects": 5,
        "max_slippage_breaches_in_window": 3,
        "slippage_window": 10,
        "max_ws_disconnects_in_window": 3,
        "ws_disconnect_window_sec": 60,
        "risk_pct": 0.01,
        "k_atr": 2.0,
        "stop_cooldown_sec": 900,
    }
    cfg.update(overrides)
    return cfg


def _agent(client, risk_config: dict | None = None) -> HLExecutorAgent:
    agent = HLExecutorAgent(
        load_config(),
        _hl_config(),
        client,
        risk_config or _risk_config(),
        capital_usd=10_000.0,
    )
    agent._initialize()
    return agent


def _signal(symbol: str = "ETH", side: Side = Side.SHORT) -> Signal:
    return Signal(
        symbol=symbol, side=side, size=0.1, confidence=0.65,
        setup_id="hl_mean_reversion",
    )


def _stopped_pos(symbol: str = "ETH", side: Side = Side.SHORT) -> _OpenPosition:
    return _OpenPosition(
        symbol=symbol, side=side, size=0.1, entry_px=1_600.0,
        stop_loss_px=1_610.0, trade_id="t1",
    )


class TestStopCooldown:
    def test_same_side_reentry_blocked_after_genuine_stop(self):
        client, _ = _redis()
        agent = _agent(client)
        agent._open_positions["ETH"] = _stopped_pos()
        agent._on_stop_hit(agent._open_positions["ETH"], 1_610.0)
        assert agent._churn_skip_reason(_signal("ETH", Side.SHORT)) == "stop_cooldown"

    def test_opposite_side_and_other_symbol_not_blocked(self):
        client, _ = _redis()
        agent = _agent(client)
        agent._open_positions["ETH"] = _stopped_pos()
        agent._on_stop_hit(agent._open_positions["ETH"], 1_610.0)
        assert agent._churn_skip_reason(_signal("ETH", Side.LONG)) is None
        assert agent._churn_skip_reason(_signal("BTC", Side.SHORT)) is None

    def test_cooldown_expires_after_window(self):
        client, _ = _redis()
        agent = _agent(client)
        agent._last_stop_exit_ts[("ETH", Side.SHORT.value)] = time.time() - 901.0
        assert agent._churn_skip_reason(_signal("ETH", Side.SHORT)) is None

    def test_disabled_at_zero(self):
        client, _ = _redis()
        agent = _agent(client, _risk_config(stop_cooldown_sec=0))
        agent._open_positions["ETH"] = _stopped_pos()
        agent._on_stop_hit(agent._open_positions["ETH"], 1_610.0)
        assert agent._churn_skip_reason(_signal("ETH", Side.SHORT)) is None

    @pytest.mark.parametrize(
        "mutate",
        [
            lambda p: setattr(p, "runner_trailing", True),
            lambda p: (
                setattr(p, "stop_style", STOP_STYLE_RATCHET),
                setattr(p, "tranches_filled", 1),
            ),
        ],
        ids=["runner_trail_stop", "ratchet_stop"],
    )
    def test_profit_protective_stops_do_not_arm_cooldown(self, mutate):
        client, _ = _redis()
        agent = _agent(client)
        pos = _stopped_pos()
        mutate(pos)
        agent._open_positions["ETH"] = pos
        agent._on_stop_hit(pos, 1_610.0)
        assert agent._churn_skip_reason(_signal("ETH", Side.SHORT)) is None


class TestFeeInclusiveDrawdownPause:
    def test_session_equity_subtracts_fees(self):
        client, _ = _redis()
        agent = _agent(client)
        agent._realized_pnl_usd = -150.0
        agent._session_fees_usd = 60.0
        assert agent._session_equity() == pytest.approx(-210.0)

    def test_pause_fires_on_net_not_gross(self):
        """Gross -150 alone stays under the $200 threshold; fees push net over."""
        client, ops = _redis()
        agent = _agent(client)
        agent._session_baseline_equity = 0.0
        agent._session_trading_day = str(current_trading_day())
        agent._realized_pnl_usd = -150.0
        agent._session_fees_usd = 60.0
        agent._session_drawdown_guard()
        assert ops.string_get(hl_executor_paused()) == "1"

    def test_close_accounting_accumulates_session_fees(self):
        client, ops = _redis()
        agent = _agent(client)
        ops.hash_set(
            hl_trade_log("t9"),
            {
                "size": "0.1", "fill_px": "1600.0", "side": "SHORT",
                "fee_usd": "0.40", "trade_id": "t9",
            },
        )
        before = agent._session_fees_usd
        agent._update_trade_log_exit("t9", "stop_hit", "", 1_610.0, "-1.0")
        total_fee = float(ops.hash_get(hl_trade_log("t9"))["fee_usd"])
        assert total_fee > 0.40  # entry + exit leg
        assert agent._session_fees_usd == pytest.approx(before + total_fee)

    def test_pause_warning_logged_once_per_day(self, caplog):
        client, _ = _redis()
        agent = _agent(client)
        agent._session_baseline_equity = 0.0
        agent._session_trading_day = str(current_trading_day())
        agent._realized_pnl_usd = -250.0
        with caplog.at_level(logging.WARNING):
            agent._session_drawdown_guard()
            agent._session_drawdown_guard()
            agent._session_drawdown_guard()
        warnings = [r for r in caplog.records if "Session drawdown" in r.message]
        assert len(warnings) == 1
