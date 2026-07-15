"""Unit tests for HLRiskAgent, HLRiskSource, and related HL risk stream keys."""

from __future__ import annotations

import ast
import json
import os
import sys
import time
from collections import deque
from pathlib import Path
from unittest.mock import patch

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "src"))

from adapters.interfaces import ExecutionAdapter, RiskSource
from adapters.types import UnifiedOrder, UnifiedSignal
from agents.hl_risk_agent import HLRiskAgent
from allocator.config import AllocationConfig
from config.loader import load_config
from config.schema import RedisConfig
from domain.types import Side
from redis_layer.client import RedisClient
from redis_layer.keys import (
    hl_allocator_config,
    hl_executor_paused,
    hl_executor_positions,
    hl_executor_realized_pnl,
    hl_features,
    hl_kill_switch,
    hl_monitoring_metrics,
    hl_risk_approved,
    hl_risk_feedback,
    hl_signals,
    regime_current,
    system_data_stale,
    system_health,
)
from redis_layer.operations import RedisOperations
from risk.hl_kill_switch import HLKillSwitch
from strategy.base import Signal, publish_signal
from venues.hyperliquid.adapters import HLExecutionAdapter, HLRiskSource
from venues.hyperliquid.config import HLConfig
from venues.hyperliquid.meta import AssetConfig, HLMeta


def _redis() -> tuple[RedisClient, RedisOperations]:
    import fakeredis

    server = fakeredis.FakeServer()
    client = RedisClient(RedisConfig())
    client._client = fakeredis.FakeRedis(server=server, decode_responses=True)
    client._connected = True
    return client, RedisOperations(client)


def _hl_config(symbols: list[str] | None = None) -> HLConfig:
    return HLConfig(
        mainnet_api="http://mainnet",
        testnet_api="http://testnet",
        mainnet_ws="ws://mainnet",
        testnet_ws="ws://testnet",
        testnet=True,
        symbols=symbols or ["BTC"],
    )


def _meta() -> HLMeta:
    btc = AssetConfig(
        symbol="BTC",
        asset_id=0,
        tick_size=0.01,
        lot_size=0.001,
        decimals=3,
        min_notional=10.0,
    )
    return HLMeta({"BTC": btc})


def _risk_config(**overrides: float | int) -> dict:
    base = {
        "daily_loss_cap_pct": 0.03,
        # Phase 0 re-cohered cap stack (leverage multiples of capital): a genuinely
        # risk-based 1%/3x position is ~$30k notional, which the old 0.05/0.20
        # backstops would reject downstream. See test_hl_phase0_sizing.py.
        "max_position_pct": 3.0,
        "max_total_exposure_pct": 6.0,
        "cooldown_sec": 300,
        "max_consecutive_rejects": 5,
        "max_slippage_breaches_in_window": 3,
        "slippage_window": 10,
        "max_ws_disconnects_in_window": 3,
        "ws_disconnect_window_sec": 60,
        "risk_pct": 0.01,
        "k_atr": 2.0,
    }
    base.update(overrides)
    return base


def _strategy_config(**overrides: object) -> dict:
    base = {
        "imbalance_min": 0.10,
        "confidence": 0.65,
        "default_size": 1.0,
        "pre_trade_min_fields": 5,
        "pre_trade_blocking": False,
    }
    base.update(overrides)
    return base


def _features(ts: int = 1_000_000, atr: float | None = 100.0, **extra: object) -> dict:
    d = {
        "updated_ts_ms": ts,
        "mark_px": 50_000.0,
        "oracle_px": 50_000.0,
        "atr_1m": atr,
    }
    d.update(extra)
    return d


@pytest.fixture
def global_config():
    return load_config()


class TestHLRiskAgent:
    def test_lifecycle_heartbeat(self, global_config):
        client, ops = _redis()
        agent = HLRiskAgent(
            global_config,
            _hl_config(),
            client,
            _risk_config(),
            _strategy_config(),
        )
        agent._initialize()  # starts heartbeat via concern
        time.sleep(0.25)
        hb = ops.string_get(system_health("hl_risk"))
        assert hb is not None
        assert "hl_risk" in hb
        agent._heartbeat.stop()

    def test_signal_consumption_writes_risk_approved(self, global_config):
        client, ops = _redis()
        agent = HLRiskAgent(
            global_config,
            _hl_config(),
            client,
            _risk_config(),
            _strategy_config(),
        )
        agent._initialize()
        ops.string_set(hl_features("BTC"), json.dumps(_features()), ttl=None)
        publish_signal(
            ops,
            Signal(
                symbol="BTC",
                side=Side.LONG,
                size=1.0,
                confidence=0.65,
                setup_id="hl_trend_continuation",
                exchange_ts=111,
            ),
        )
        agent.run_cycle()
        assert ops.stream_len(hl_risk_approved("BTC")) >= 1

    def test_duplicate_signal_only_writes_one_risk_approval(self, global_config):
        client, ops = _redis()
        agent = HLRiskAgent(
            global_config,
            _hl_config(),
            client,
            _risk_config(),
            _strategy_config(),
        )
        agent._initialize()
        ops.string_set(hl_features("BTC"), json.dumps(_features()), ttl=None)
        signal = Signal(
            symbol="BTC",
            side=Side.LONG,
            size=1.0,
            confidence=0.65,
            setup_id="hl_trend_continuation",
            exchange_ts=111,
        )
        publish_signal(ops, signal)
        publish_signal(ops, signal)

        agent.run_cycle()

        assert ops.stream_len(hl_risk_approved("BTC")) == 1
        metrics = ops.hash_get(hl_monitoring_metrics()) or {}
        assert int(metrics.get("risk_duplicate_approvals_suppressed_total", 0)) == 1

    def test_sizing_includes_computed_size(self, global_config):
        client, ops = _redis()
        agent = HLRiskAgent(
            global_config,
            _hl_config(),
            client,
            _risk_config(),
            _strategy_config(),
        )
        agent._initialize()
        ops.string_set(hl_features("BTC"), json.dumps(_features(atr=200.0)), ttl=None)
        publish_signal(
            ops,
            Signal(
                symbol="BTC",
                side=Side.LONG,
                size=1.0,
                confidence=0.65,
                setup_id="s1",
                exchange_ts=222,
            ),
        )
        agent.run_cycle()
        entries = ops._r.xrange(hl_risk_approved("BTC"))
        assert entries
        fields = entries[-1][1]
        sz = float(fields.get("size", 0))
        assert sz > 0

    def test_pre_trade_blocking_rejects(self, global_config):
        client, ops = _redis()
        agent = HLRiskAgent(
            global_config,
            _hl_config(),
            client,
            _risk_config(),
            _strategy_config(pre_trade_min_fields=9, pre_trade_blocking=True),
        )
        agent._initialize()
        ops.string_set(hl_features("BTC"), json.dumps(_features()), ttl=None)
        publish_signal(
            ops,
            Signal(
                symbol="BTC",
                side=Side.LONG,
                size=1.0,
                confidence=0.65,
                setup_id="s1",
                exchange_ts=333,
            ),
        )
        agent.run_cycle()
        assert ops.stream_len(hl_risk_approved("BTC")) == 0
        m = ops.hash_get(hl_monitoring_metrics()) or {}
        assert int(m.get("rejects_total", 0) or 0) >= 1

    def test_daily_loss_cap_rejects(self, global_config):
        client, ops = _redis()
        agent = HLRiskAgent(
            global_config,
            _hl_config(),
            client,
            _risk_config(),
            _strategy_config(),
        )
        agent._initialize()
        ops.string_set(hl_executor_realized_pnl(), "-310", ttl=None)
        ops.string_set(hl_features("BTC"), json.dumps(_features()), ttl=None)
        publish_signal(
            ops,
            Signal(
                symbol="BTC",
                side=Side.LONG,
                size=1.0,
                confidence=0.65,
                setup_id="s1",
                exchange_ts=444,
            ),
        )
        agent.run_cycle()
        assert ops.stream_len(hl_risk_approved("BTC")) == 0

    def test_position_size_gate(self, global_config):
        client, ops = _redis()
        agent = HLRiskAgent(
            global_config,
            _hl_config(),
            client,
            _risk_config(),
            _strategy_config(),
        )
        agent._initialize()
        ops.string_set(hl_features("BTC"), json.dumps(_features(atr=1.0)), ttl=None)
        publish_signal(
            ops,
            Signal(
                symbol="BTC",
                side=Side.LONG,
                size=1.0,
                confidence=0.65,
                setup_id="s1",
                exchange_ts=555,
            ),
        )
        with patch("agents.hl_risk_agent.compute_size_from_stop", return_value=10.0):
            agent.run_cycle()
        assert ops.stream_len(hl_risk_approved("BTC")) == 0

    def test_exposure_gate(self, global_config):
        client, ops = _redis()
        agent = HLRiskAgent(
            global_config,
            _hl_config(),
            client,
            _risk_config(max_total_exposure_pct=0.20),
            _strategy_config(),
        )
        agent._initialize()
        heavy = {"BTC": {"side": "LONG", "size": 100.0, "entry_px": 50_000.0}}
        ops.string_set(hl_executor_positions(), json.dumps(heavy), ttl=None)
        ops.string_set(hl_features("BTC"), json.dumps(_features()), ttl=None)
        publish_signal(
            ops,
            Signal(
                symbol="BTC",
                side=Side.LONG,
                size=1.0,
                confidence=0.65,
                setup_id="s1",
                exchange_ts=666,
            ),
        )
        agent.run_cycle()
        assert ops.stream_len(hl_risk_approved("BTC")) == 0

    def test_kill_switch_skips_processing(self, global_config):
        client, ops = _redis()
        agent = HLRiskAgent(
            global_config,
            _hl_config(),
            client,
            _risk_config(),
            _strategy_config(),
        )
        agent._initialize()
        HLKillSwitch(ops).activate("test")
        ops.string_set(hl_features("BTC"), json.dumps(_features()), ttl=None)
        publish_signal(
            ops,
            Signal(
                symbol="BTC",
                side=Side.LONG,
                size=1.0,
                confidence=0.65,
                setup_id="s1",
                exchange_ts=777,
            ),
        )
        agent.run_cycle()
        assert ops.stream_len(hl_risk_approved("BTC")) == 0
        assert ops.stream_len(hl_signals("BTC")) >= 1

    def test_data_stale_abstains_from_approving(self, global_config):
        # Same approvable signal as test_signal_consumption_writes_risk_approved...
        client, ops = _redis()
        agent = HLRiskAgent(
            global_config,
            _hl_config(),
            client,
            _risk_config(),
            _strategy_config(),
        )
        agent._initialize()
        ops.string_set(hl_features("BTC"), json.dumps(_features()), ttl=None)
        publish_signal(
            ops,
            Signal(
                symbol="BTC",
                side=Side.LONG,
                size=1.0,
                confidence=0.65,
                setup_id="hl_trend_continuation",
                exchange_ts=111,
            ),
        )
        # ...but the shared staleness flag flipped to "1" before this cycle fires.
        ops.string_set(system_data_stale(), "1")
        agent.run_cycle()
        # Fail-safe HALT: the gate short-circuits before consuming the signal.
        assert ops.stream_len(hl_risk_approved("BTC")) == 0

    def test_stale_signal_timestamp_is_rejected(self, global_config):
        client, ops = _redis()
        agent = HLRiskAgent(
            global_config,
            _hl_config(),
            client,
            _risk_config(),
            _strategy_config(),
        )
        agent._initialize()
        ops.string_set(hl_features("BTC"), json.dumps(_features()), ttl=None)
        # A 1m setup aged 5 minutes is well past its interval-aware window (90s),
        # so staleness still vetoes it end-to-end.
        publish_signal(
            ops,
            Signal(
                symbol="BTC",
                side=Side.LONG,
                size=1.0,
                confidence=0.65,
                setup_id="hl_trend_continuation",
                exchange_ts=int(time.time() * 1000) - (300 * 1000),
            ),
        )

        agent.run_cycle()

        assert ops.stream_len(hl_risk_approved("BTC")) == 0
        m = ops.hash_get(hl_monitoring_metrics()) or {}
        assert int(m.get("rejects_total", 0) or 0) >= 1

    @pytest.mark.parametrize(
        "setup_id, age_sec, expected_stale",
        [
            # 1d strategies (HTF re-basing): a signal is ~86,400s old the instant its
            # bar closes, so a 5-minute-old one must NOT be judged stale.
            ("hl_ewmac", 300, False),
            ("hl_v_reversal", 300, False),
            ("hl_range_reversion", 300, False),
            # 1m strategies: the window is 1.5 bars (90s), so 5 minutes IS stale.
            ("hl_trend_continuation", 300, True),
            ("hl_mean_reversion", 300, True),
            # 1m fresh (10s) is not stale; 1d fresh trivially is not either.
            ("hl_trend_continuation", 10, False),
        ],
    )
    def test_stale_window_is_interval_aware(
        self, global_config, setup_id, age_sec, expected_stale
    ):
        # Importing the plugin package registers every strategy so get_meta can
        # resolve each setup's declared bar_interval.
        import strategy.plugins  # noqa: F401

        client, _ops = _redis()
        agent = HLRiskAgent(
            global_config,
            _hl_config(),
            client,
            _risk_config(),
            _strategy_config(),
        )
        unified = UnifiedSignal(
            venue="hyperliquid",
            symbol="BTC",
            direction="LONG",
            confidence=0.65,
            price=50_000.0,
            size=1.0,
            setup_id=setup_id,
            timestamp_ms=int(time.time() * 1000) - age_sec * 1000,
        )

        assert agent._is_stale_signal(unified) is expected_stale

    def test_multiple_symbols(self, global_config):
        client, ops = _redis()
        agent = HLRiskAgent(
            global_config,
            _hl_config(["BTC", "ETH"]),
            client,
            _risk_config(),
            _strategy_config(),
        )
        agent._initialize()
        for sym in ("BTC", "ETH"):
            ops.string_set(hl_features(sym), json.dumps(_features(ts=1000 if sym == "BTC" else 2000)), ttl=None)
            publish_signal(
                ops,
                Signal(
                    symbol=sym,
                    side=Side.LONG,
                    size=1.0,
                    confidence=0.65,
                    setup_id="s1",
                    exchange_ts=888 if sym == "BTC" else 889,
                ),
            )
        agent.run_cycle()
        assert ops.stream_len(hl_risk_approved("BTC")) >= 1
        assert ops.stream_len(hl_risk_approved("ETH")) >= 1

    def test_no_features_skips_without_crash(self, global_config):
        client, ops = _redis()
        agent = HLRiskAgent(
            global_config,
            _hl_config(),
            client,
            _risk_config(),
            _strategy_config(),
        )
        agent._initialize()
        publish_signal(
            ops,
            Signal(
                symbol="BTC",
                side=Side.LONG,
                size=1.0,
                confidence=0.65,
                setup_id="s1",
                exchange_ts=999,
            ),
        )
        agent.run_cycle()
        assert ops.stream_len(hl_risk_approved("BTC")) == 0

    def test_cycle_interval_one_second(self, global_config):
        client, ops = _redis()
        agent = HLRiskAgent(
            global_config,
            _hl_config(),
            client,
            _risk_config(),
            _strategy_config(),
        )
        assert agent._get_cycle_interval_sec() == 1.0


class TestExecutorPausedVeto:
    """Story 221 — risk vetoes new entries while hl:executor:paused is set."""

    def _agent(self, client) -> HLRiskAgent:
        return HLRiskAgent(
            load_config(),
            _hl_config(),
            client,
            _risk_config(),
            _strategy_config(),
        )

    def _publish_approvable(self, ops, exchange_ts: int = 4321) -> None:
        ops.string_set(hl_features("BTC"), json.dumps(_features()), ttl=None)
        publish_signal(
            ops,
            Signal(
                symbol="BTC",
                side=Side.LONG,
                size=1.0,
                confidence=0.65,
                setup_id="hl_trend_continuation",
                exchange_ts=exchange_ts,
            ),
        )

    def test_paused_vetoes_new_entry_with_reason(self, global_config):
        client, ops = _redis()
        agent = self._agent(client)
        agent._initialize()
        ops.string_set(hl_executor_paused(), "1", ttl=None)
        self._publish_approvable(ops)
        agent.run_cycle()
        # No entry streamed while paused.
        assert ops.stream_len(hl_risk_approved("BTC")) == 0
        # Feedback hash carries the exact reject reason.
        fb = ops.hash_get(hl_risk_feedback("BTC"))
        assert fb.get("reason") == "executor_paused"
        # rejects_total incremented.
        m = ops.hash_get(hl_monitoring_metrics()) or {}
        assert int(m.get("rejects_total", 0) or 0) >= 1

    def test_not_paused_allows_normal_approval(self, global_config):
        client, ops = _redis()
        agent = self._agent(client)
        agent._initialize()
        # Flag absent → veto must NOT fire; normal sizing/gates approve.
        self._publish_approvable(ops)
        agent.run_cycle()
        assert ops.stream_len(hl_risk_approved("BTC")) >= 1

    def test_paused_zero_value_allows_approval(self, global_config):
        client, ops = _redis()
        agent = self._agent(client)
        agent._initialize()
        # Only the literal "1" pauses; "0" (or any other value) does not.
        ops.string_set(hl_executor_paused(), "0", ttl=None)
        self._publish_approvable(ops)
        agent.run_cycle()
        assert ops.stream_len(hl_risk_approved("BTC")) >= 1

    def test_paused_never_blocks_exits_only_entries_traverse_risk(self, global_config):
        """Exits are executor-internal: _process_signal only consumes hl:signals (entries).

        With paused set, the approved stream stays empty across multiple cycles — there
        is no exit path through risk that the blanket veto could block.
        """
        client, ops = _redis()
        agent = self._agent(client)
        agent._initialize()
        ops.string_set(hl_executor_paused(), "1", ttl=None)
        self._publish_approvable(ops)
        agent.run_cycle()
        agent.run_cycle()
        agent.run_cycle()
        assert ops.stream_len(hl_risk_approved("BTC")) == 0


class TestNoTradeZoneVeto:
    """DoopieCash structural no-trade-zone veto (snag #50) — reads range_pct from the
    OnlineFeatureEngine structural range (North Star M1), replacing the %B proxy.

    range_pct = (price - range_low) / (range_high - range_low); None during warmup.
    Default thresholds: mid-range [0.40, 0.60] vetoed side-agnostically (Level 3);
    LONG vetoed if range_pct >= 0.70 (top 30%); SHORT vetoed if range_pct <= 0.30 (bottom 30%).
    """

    def _agent(self, client, **risk_overrides) -> HLRiskAgent:
        return HLRiskAgent(
            load_config(),
            _hl_config(),
            client,
            _risk_config(**risk_overrides),
            _strategy_config(),
        )

    def _publish(self, ops, side, range_pct: float | None, exchange_ts=7001) -> None:
        ops.string_set(
            hl_features("BTC"),
            json.dumps(_features(range_pct=range_pct)),
            ttl=None,
        )
        publish_signal(
            ops,
            Signal(
                symbol="BTC",
                side=side,
                size=1.0,
                confidence=0.65,
                setup_id="hl_trend_continuation",
                exchange_ts=exchange_ts,
            ),
        )

    def test_long_at_range_top_vetoed_with_reason(self, global_config):
        # range_pct=1.0 >= long_max (0.70) → vetoed as long_extended.
        client, ops = _redis()
        agent = self._agent(client, no_trade_zone_enabled=True)
        agent._initialize()
        self._publish(ops, Side.LONG, range_pct=1.0)
        agent.run_cycle()
        assert ops.stream_len(hl_risk_approved("BTC")) == 0
        fb = ops.hash_get(hl_risk_feedback("BTC"))
        assert fb.get("reason") == "no_trade_zone_long_extended"
        m = ops.hash_get(hl_monitoring_metrics()) or {}
        assert int(m.get("rejects_total", 0) or 0) >= 1

    def test_short_at_range_bottom_vetoed_with_reason(self, global_config):
        # range_pct=0.0 <= short_min (0.30) → vetoed as short_extended.
        client, ops = _redis()
        agent = self._agent(client, no_trade_zone_enabled=True)
        agent._initialize()
        self._publish(ops, Side.SHORT, range_pct=0.0)
        agent.run_cycle()
        assert ops.stream_len(hl_risk_approved("BTC")) == 0
        fb = ops.hash_get(hl_risk_feedback("BTC"))
        assert fb.get("reason") == "no_trade_zone_short_extended"

    def test_long_in_mid_range_vetoed_side_agnostic(self, global_config):
        # range_pct=0.50 in [0.40, 0.60] → vetoed as mid_range (Level 3).
        client, ops = _redis()
        agent = self._agent(client, no_trade_zone_enabled=True)
        agent._initialize()
        self._publish(ops, Side.LONG, range_pct=0.50)
        agent.run_cycle()
        assert ops.stream_len(hl_risk_approved("BTC")) == 0
        fb = ops.hash_get(hl_risk_feedback("BTC"))
        assert fb.get("reason") == "no_trade_zone_mid_range"

    def test_long_below_mid_range_and_below_long_max_allowed(self, global_config):
        # range_pct=0.33 → outside mid-range [0.40,0.60], below long_max (0.70) → allowed.
        client, ops = _redis()
        agent = self._agent(client, no_trade_zone_enabled=True)
        agent._initialize()
        self._publish(ops, Side.LONG, range_pct=0.33)
        agent.run_cycle()
        assert ops.stream_len(hl_risk_approved("BTC")) >= 1

    def test_missing_range_pct_fails_open(self, global_config):
        # range_pct absent (warmup) → fail-open → signal passes no-trade-zone.
        client, ops = _redis()
        agent = self._agent(client, no_trade_zone_enabled=True)
        agent._initialize()
        self._publish(ops, Side.LONG, range_pct=None)
        agent.run_cycle()
        assert ops.stream_len(hl_risk_approved("BTC")) >= 1

    def test_disabled_gate_allows_range_top(self, global_config):
        client, ops = _redis()
        agent = self._agent(client)  # knob absent → gate off by default
        agent._initialize()
        self._publish(ops, Side.LONG, range_pct=1.0)
        agent.run_cycle()
        assert ops.stream_len(hl_risk_approved("BTC")) >= 1


class TestPositionSizeAnomaly:
    """Story 222 — reject a proposed size > 3x the rolling median of approved sizes.

    Sizing arithmetic (shared by these tests): mark_px=50_000, capital=10_000,
    max_position_pct=3.0 → absolute cap = $30k. A full window of 50x$100 gives
    median $100 → 3x band = $300. compute_size→0.008 makes size_usd = 0.008 *
    50_000 = $400, which is > $300 (anomalous) AND < $30k (clears the absolute
    cap, so the earlier position_size gate does NOT fire first).
    """

    def _agent(self, client) -> HLRiskAgent:
        return HLRiskAgent(
            load_config(),
            _hl_config(),
            client,
            _risk_config(),
            _strategy_config(),
        )

    def _publish_btc(self, ops, exchange_ts: int = 5000) -> None:
        ops.string_set(hl_features("BTC"), json.dumps(_features()), ttl=None)
        publish_signal(
            ops,
            Signal(
                symbol="BTC",
                side=Side.LONG,
                size=1.0,
                confidence=0.65,
                setup_id="hl_trend_continuation",
                exchange_ts=exchange_ts,
            ),
        )

    def test_size_over_3x_median_rejected_with_anomaly_reason(self, global_config):
        client, ops = _redis()
        agent = self._agent(client)
        agent._initialize()
        # Full window of small approved sizes → median 100 → 3x band = 300.
        agent._recent_sizes["BTC"] = deque(
            [100.0] * agent._anomaly_window, maxlen=agent._anomaly_window
        )
        self._publish_btc(ops)
        # size_usd = 0.008 * 50_000 = 400 → > 300 (anomalous), < 30k (under cap).
        with patch("agents.hl_risk_agent.compute_size_from_stop", return_value=0.008):
            agent.run_cycle()
        # Vetoed: nothing approved.
        assert ops.stream_len(hl_risk_approved("BTC")) == 0
        # Exact reject reason on the feedback hash.
        fb = ops.hash_get(hl_risk_feedback("BTC"))
        assert fb.get("reason") == "position_size_anomaly"
        assert fb.get("confidence") == "0.65"
        # rejects_total incremented.
        m = ops.hash_get(hl_monitoring_metrics()) or {}
        assert int(m.get("rejects_total", 0) or 0) >= 1

    def test_window_not_full_is_noop_large_size_still_approved(self, global_config):
        client, ops = _redis()
        agent = self._agent(client)
        agent._initialize()
        # Under-full window (5 of 50) → anomaly gate must NOT fire.
        agent._recent_sizes["BTC"] = deque(
            [100.0] * 5, maxlen=agent._anomaly_window
        )
        self._publish_btc(ops)
        # Same $400 size_usd that WOULD be anomalous if the window were full;
        # still under the $30k absolute cap, so it reaches approval.
        with patch("agents.hl_risk_agent.compute_size_from_stop", return_value=0.008):
            agent.run_cycle()
        # Approved — the anomaly rule did not reject.
        assert ops.stream_len(hl_risk_approved("BTC")) >= 1
        # No anomaly feedback was written.
        fb = ops.hash_get(hl_risk_feedback("BTC"))
        assert fb.get("reason") != "position_size_anomaly"

    def test_fresh_agent_empty_window_approves_normally(self, global_config):
        client, ops = _redis()
        agent = self._agent(client)
        agent._initialize()
        # No deque seeded → gate is a pure no-op; normal sizing/gates approve.
        self._publish_btc(ops)
        agent.run_cycle()
        assert ops.stream_len(hl_risk_approved("BTC")) >= 1

    def test_approve_path_records_size_into_window(self, global_config):
        client, ops = _redis()
        agent = self._agent(client)
        agent._initialize()
        self._publish_btc(ops)
        # Deterministic size: 0.002 * 50_000 = $100 recorded on approval.
        with patch("agents.hl_risk_agent.compute_size_from_stop", return_value=0.002):
            agent.run_cycle()
        assert ops.stream_len(hl_risk_approved("BTC")) >= 1
        # The approved USD size landed in the per-symbol rolling window.
        sizes = agent._recent_sizes.get("BTC")
        assert sizes is not None
        assert len(sizes) == 1
        assert sizes[-1] == pytest.approx(100.0)


class TestHLAdaptersRiskExecution:
    def test_hl_risk_source_protocol(self):
        _, ops = _redis()
        src = HLRiskSource(ops, 10_000.0, _risk_config())
        assert isinstance(src, RiskSource)

    def test_hl_risk_source_kill_switch(self):
        _, ops = _redis()
        src = HLRiskSource(ops, 10_000.0, _risk_config())
        d = src.get_risk_state()
        assert d.approved is True
        HLKillSwitch(ops).activate("t")
        d2 = src.get_risk_state()
        assert d2.approved is False
        assert d2.reason == "kill_switch"

    def test_hl_execution_adapter_protocol(self):
        _, ops = _redis()
        ad = HLExecutionAdapter(ops, ["BTC"])
        assert isinstance(ad, ExecutionAdapter)

    def test_hl_execution_adapter_get_positions(self):
        _, ops = _redis()
        ad = HLExecutionAdapter(ops, ["BTC"])
        ops.string_set(
            hl_executor_positions(),
            json.dumps({"BTC": {"side": "LONG", "size": 0.1, "entry_px": 100.0}}),
            ttl=None,
        )
        pos = ad.get_positions()
        assert len(pos) == 1
        assert pos[0].symbol == "BTC"
        assert pos[0].size == 0.1

    def test_hl_execution_adapter_cancel_order(self):
        _, ops = _redis()
        ad = HLExecutionAdapter(ops, ["BTC"])
        assert ad.cancel_order("any") is True

    def test_hl_execution_adapter_submit_order_fills(self):
        _, ops = _redis()
        ad = HLExecutionAdapter(ops, ["BTC"])
        r = ad.submit_order(
            UnifiedOrder(
                venue="hyperliquid",
                symbol="BTC",
                direction="LONG",
                size=0.01,
                price=50_000.0,
                order_type="market",
                signal_id="sig1",
            )
        )
        assert r.filled is True
        assert r.fill_price is not None


class TestComputeOpenMtm:
    """Unit tests for HLRiskAgent._compute_open_mtm."""

    def _make_agent(self) -> HLRiskAgent:
        client, _ = _redis()
        return HLRiskAgent(
            load_config(),
            _hl_config(),
            client,
            _risk_config(),
            _strategy_config(),
            capital_usd=10_000.0,
        )

    def test_long_position_crashed_mark_returns_negative_mtm(self):
        """LONG 0.02 BTC entered at 50_000, mark crashed to 20_000 → -$600."""
        agent = self._make_agent()
        positions = {
            "BTC": {"side": Side.LONG.value, "size": 0.02, "entry_px": 50_000.0}
        }
        result = agent._compute_open_mtm(positions, 20_000.0)
        assert result == pytest.approx(-600.0)

    def test_short_position_crashed_mark_returns_positive_mtm(self):
        """SHORT 0.02 BTC entered at 50_000, mark crashed to 20_000 → +$600."""
        agent = self._make_agent()
        positions = {
            "BTC": {"side": Side.SHORT.value, "size": 0.02, "entry_px": 50_000.0}
        }
        result = agent._compute_open_mtm(positions, 20_000.0)
        assert result == pytest.approx(600.0)

    def test_empty_positions_returns_zero(self):
        """No open positions → MTM is exactly 0.0."""
        agent = self._make_agent()
        result = agent._compute_open_mtm({}, 20_000.0)
        assert result == pytest.approx(0.0)

    def test_non_dict_position_value_is_skipped(self):
        """A corrupted position entry (non-dict value) is skipped; MTM stays 0.0."""
        agent = self._make_agent()
        positions = {"BTC": "corrupted"}
        result = agent._compute_open_mtm(positions, 20_000.0)
        assert result == pytest.approx(0.0)


class TestStopPlanSizing:
    """SPEC-009 Story 03 wiring — size from the real StopPlan stop_distance.

    The live path computes a StopPlan (ATR + regime-adaptive k) before sizing and
    feeds StopPlan.stop_distance to compute_size_from_stop. The legacy ATR-proxy
    compute_size is reached ONLY when no StopPlan is available (warmup), with a
    WARNING. The PreTradeContext carries the real stop_loss (= StopPlan.stop_px).

    Sizing arithmetic shared below: mark_px/oracle_px=50_000, atr_1m=100. With no
    regime key the engine falls back to k_atr_range=1.5 -> stop_distance=150; a
    VOLATILE regime uses k_atr_volatile=3.0 -> stop_distance=300.
    """

    def _agent(self, client) -> HLRiskAgent:
        return HLRiskAgent(
            load_config(),
            _hl_config(),
            client,
            _risk_config(),
            _strategy_config(),
        )

    def _publish_btc(self, ops, atr: float | None = 100.0, exchange_ts: int = 7000) -> None:
        ops.string_set(hl_features("BTC"), json.dumps(_features(atr=atr)), ttl=None)
        publish_signal(
            ops,
            Signal(
                symbol="BTC",
                side=Side.LONG,
                size=1.0,
                confidence=0.65,
                setup_id="hl_trend_continuation",
                exchange_ts=exchange_ts,
            ),
        )

    def test_primary_path_sizes_from_real_stop_distance(self, global_config):
        client, ops = _redis()
        agent = self._agent(client)
        agent._initialize()
        self._publish_btc(ops)  # atr=100, no regime -> unknown k=1.5 -> stop_distance=150
        with patch(
            "agents.hl_risk_agent.compute_size_from_stop", return_value=0.001
        ) as primary, patch("agents.hl_risk_agent.compute_size") as legacy:
            agent.run_cycle()
        assert primary.called
        _sig, capital, stop_distance, cfg = primary.call_args.args
        assert capital == agent._capital_usd
        assert stop_distance == pytest.approx(150.0)
        # Phase 0: sizing_cfg carries the HL-isolated risk%/leverage cap (NOT the
        # shared RiskConfig, which the validator caps at <=1x) + VOLATILE reduce flag.
        assert cfg["risk_per_trade_pct"] == pytest.approx(0.01)
        assert cfg["max_leverage"] == pytest.approx(3.0)
        assert cfg["risk_per_trade_pct"] != global_config.risk.risk_per_trade_pct
        assert cfg["reduce_size"] is False
        # Legacy ATR proxy is NOT consulted when a StopPlan is present.
        legacy.assert_not_called()

    def test_volatile_regime_widens_k_and_sets_reduce_size(self, global_config):
        client, ops = _redis()
        agent = self._agent(client)
        agent._initialize()
        ops.string_set(hl_features("BTC"), json.dumps(_features(atr=100.0)), ttl=None)
        ops.string_set(regime_current("BTC"), json.dumps({"regime": "VOLATILE"}), ttl=None)
        publish_signal(
            ops,
            Signal(
                symbol="BTC",
                side=Side.LONG,
                size=1.0,
                confidence=0.65,
                setup_id="s1",
                exchange_ts=7001,
            ),
        )
        with patch(
            "agents.hl_risk_agent.compute_size_from_stop", return_value=0.001
        ) as primary:
            agent.run_cycle()
        _sig, _capital, stop_distance, cfg = primary.call_args.args
        assert stop_distance == pytest.approx(300.0)  # k_atr_volatile(3.0) * atr(100)
        assert cfg["reduce_size"] is True

    def test_fallback_to_legacy_when_stop_plan_absent(self, global_config):
        client, ops = _redis()
        agent = self._agent(client)
        agent._initialize()
        # ATR missing -> compute_stop_plan returns None -> legacy fallback + WARNING.
        self._publish_btc(ops, atr=None, exchange_ts=7002)
        with patch("agents.hl_risk_agent.compute_size_from_stop") as primary, patch(
            "agents.hl_risk_agent.compute_size", return_value=0.0
        ) as legacy, patch("agents.hl_risk_agent.logger") as mock_logger:
            agent.run_cycle()
        legacy.assert_called_once()
        primary.assert_not_called()
        assert any(
            "legacy" in str(call.args[0]).lower()
            for call in mock_logger.warning.call_args_list
        )

    def test_pre_trade_context_carries_real_stop_loss(self, global_config):
        client, ops = _redis()
        agent = self._agent(client)
        agent._initialize()
        self._publish_btc(ops)  # LONG atr=100 unknown k=1.5 -> stop_px = 50_000-150 = 49_850
        agent.run_cycle()
        entries = ops._r.xrange(hl_risk_approved("BTC"))
        assert entries
        ctx = json.loads(entries[-1][1]["pre_trade_context"])
        assert ctx["stop_loss"] == pytest.approx(49_850.0)
        assert ctx["exit_rules"]["invalidation_price"] == pytest.approx(49_850.0)

    def test_pre_trade_context_carries_target(self, global_config):
        # Follow-up: HLRiskAgent now wires compute_target_plan -> exit_rules.targets, so
        # the executor's TP path actually fires. LONG atr=100 unknown->RANGE planner;
        # costs are small so the net target clears min_net_r and lands above entry.
        client, ops = _redis()
        agent = self._agent(client)
        agent._initialize()
        self._publish_btc(ops)
        agent.run_cycle()
        entries = ops._r.xrange(hl_risk_approved("BTC"))
        assert entries
        ctx = json.loads(entries[-1][1]["pre_trade_context"])
        assert ctx["exit_rules"]["targets"], "expected a populated take-profit target"
        assert ctx["exit_rules"]["targets"][0] > 50_000.0  # LONG target above entry

    def test_malformed_regime_key_does_not_crash(self, global_config):
        client, ops = _redis()
        agent = self._agent(client)
        agent._initialize()
        # Unparseable regime payload -> regime treated as unknown; still sizes/approves.
        ops.string_set(regime_current("BTC"), "not-json{", ttl=None)
        self._publish_btc(ops)
        agent.run_cycle()
        assert ops.stream_len(hl_risk_approved("BTC")) >= 1


class TestTradeIntentHintWiring:
    """M1 seam completed — the risk agent PREFERS a signal's stop_px/targets hint.

    Strategies publish trade-intent hints on hl:signals (M1); HLSignalSource now
    surfaces them and _compute_stop_plan/_compute_target_plan apply them via
    exits.trade_intent_hints — valid hints replace the planner prices, invalid
    hints fall back to the ATR/regime planners (never loosening safety).

    Shared arithmetic (mirrors TestStopPlanSizing): mark/oracle=50_000, atr=100,
    no regime key -> k_atr_range=1.5 -> planner stop 49_850 (distance 150).
    """

    def _agent(self, client) -> HLRiskAgent:
        return HLRiskAgent(
            load_config(),
            _hl_config(),
            client,
            _risk_config(),
            _strategy_config(),
        )

    def _publish(
        self,
        ops,
        *,
        exchange_ts: int,
        stop_px: float | None = None,
        targets: list[float] | None = None,
    ) -> None:
        ops.string_set(hl_features("BTC"), json.dumps(_features(atr=100.0)), ttl=None)
        publish_signal(
            ops,
            Signal(
                symbol="BTC",
                side=Side.LONG,
                size=1.0,
                confidence=0.65,
                setup_id="hl_trend_continuation",
                exchange_ts=exchange_ts,
                stop_px=stop_px,
                targets=targets or [],
            ),
        )

    def _approved_ctx(self, ops) -> dict:
        entries = ops._r.xrange(hl_risk_approved("BTC"))
        assert entries, "expected an approved signal"
        return json.loads(entries[-1][1]["pre_trade_context"])

    def test_stop_hint_preferred_end_to_end(self, global_config):
        client, ops = _redis()
        agent = self._agent(client)
        agent._initialize()
        self._publish(ops, exchange_ts=8100, stop_px=49_700.0)
        agent.run_cycle()
        ctx = self._approved_ctx(ops)
        assert ctx["stop_loss"] == pytest.approx(49_700.0)
        assert ctx["exit_rules"]["invalidation_price"] == pytest.approx(49_700.0)

    def test_stop_hint_drives_stop_derived_sizing(self, global_config):
        client, ops = _redis()
        agent = self._agent(client)
        agent._initialize()
        self._publish(ops, exchange_ts=8101, stop_px=49_700.0)
        with patch(
            "agents.hl_risk_agent.compute_size_from_stop", return_value=0.001
        ) as primary:
            agent.run_cycle()
        _sig, _capital, stop_distance, _cfg = primary.call_args.args
        assert stop_distance == pytest.approx(300.0)  # hint distance, not planner 150

    def test_wrong_side_stop_hint_falls_back_to_planner(self, global_config):
        client, ops = _redis()
        agent = self._agent(client)
        agent._initialize()
        self._publish(ops, exchange_ts=8102, stop_px=50_300.0)  # above entry on LONG
        agent.run_cycle()
        ctx = self._approved_ctx(ops)
        assert ctx["stop_loss"] == pytest.approx(49_850.0)  # planner stop retained

    def test_too_tight_stop_hint_falls_back_to_planner(self, global_config):
        client, ops = _redis()
        agent = self._agent(client)
        agent._initialize()
        # 10 pts from entry — under the min_atr_pct floor (50 pts at 50k).
        self._publish(ops, exchange_ts=8103, stop_px=49_990.0)
        agent.run_cycle()
        ctx = self._approved_ctx(ops)
        assert ctx["stop_loss"] == pytest.approx(49_850.0)

    def test_no_hint_keeps_legacy_planner_behavior(self, global_config):
        client, ops = _redis()
        agent = self._agent(client)
        agent._initialize()
        self._publish(ops, exchange_ts=8104)
        agent.run_cycle()
        ctx = self._approved_ctx(ops)
        assert ctx["stop_loss"] == pytest.approx(49_850.0)

    def test_target_hint_preferred_end_to_end(self, global_config):
        client, ops = _redis()
        agent = self._agent(client)
        agent._initialize()
        # Far beyond any net-of-costs first target the planner could produce here.
        self._publish(ops, exchange_ts=8105, targets=[50_600.0])
        agent.run_cycle()
        ctx = self._approved_ctx(ops)
        assert ctx["exit_rules"]["targets"][0] == pytest.approx(50_600.0)

    def test_tight_target_hint_falls_back_to_planner(self, global_config):
        client, ops = _redis()
        agent = self._agent(client)
        agent._initialize()
        # Baseline run without a hint captures the planner's own net target...
        self._publish(ops, exchange_ts=8106)
        agent.run_cycle()
        baseline = self._approved_ctx(ops)["exit_rules"]["targets"][0]
        # ...then a hint NEARER than that net floor must be rejected.
        self._publish(ops, exchange_ts=8107, targets=[50_010.0])
        agent.run_cycle()
        ctx = self._approved_ctx(ops)
        assert ctx["exit_rules"]["targets"][0] == pytest.approx(baseline)
        assert baseline > 50_010.0  # sanity: the hint really was tighter


class TestStory06GuardWiring:
    """SPEC-009 Story 06 — blocking pre-trade validator (Snag #36) + live perps/heat vetoes."""

    def _blocking_agent(self, client) -> HLRiskAgent:
        # min_fields default 5 (the value that discriminates a complete signal from
        # an incomplete one; the HL context builder fills at most 5 of 9 fields).
        return HLRiskAgent(
            load_config(), _hl_config(), client, _risk_config(),
            _strategy_config(pre_trade_blocking=True),
        )

    def _open_agent(self, client) -> HLRiskAgent:
        return HLRiskAgent(
            load_config(), _hl_config(), client, _risk_config(), _strategy_config(),
        )

    def _publish(self, ops, setup: str = "s1", ts: int = 9100, atr: float | None = 100.0) -> None:
        ops.string_set(hl_features("BTC"), json.dumps(_features(atr=atr)), ttl=None)
        publish_signal(
            ops,
            Signal(symbol="BTC", side=Side.LONG, size=1.0, confidence=0.65,
                   setup_id=setup, exchange_ts=ts),
        )

    def test_blocking_rejects_stop_loss_zero_signal(self, global_config):
        # Snag #36 closure: blocking=True + min_fields=5 → a signal whose context has
        # stop_loss=0 (ATR warmup → no StopPlan) is REJECTED at the risk layer.
        client, ops = _redis()
        agent = self._blocking_agent(client)
        agent._initialize()
        self._publish(ops, setup="s1", ts=9100, atr=None)
        agent.run_cycle()
        assert ops.stream_len(hl_risk_approved("BTC")) == 0
        m = ops.hash_get(hl_monitoring_metrics()) or {}
        assert int(m.get("rejects_total", 0) or 0) >= 1

    def test_blocking_passes_complete_signal(self, global_config):
        # The discriminating guard: a COMPLETE signal (real StopPlan → stop_loss>0,
        # 5/9 fields) PASSES under blocking=True / min_fields=5. Would FAIL at 7.
        client, ops = _redis()
        agent = self._blocking_agent(client)
        agent._initialize()
        self._publish(ops, setup="hl_trend_continuation", ts=9101, atr=100.0)
        agent.run_cycle()
        assert ops.stream_len(hl_risk_approved("BTC")) >= 1

    def test_perps_guard_vetoes_when_liquidation_too_close(self, global_config):
        from risk.hl_limits import RiskDecision

        client, ops = _redis()
        agent = self._open_agent(client)
        agent._initialize()
        self._publish(ops, ts=9102)
        with patch.object(
            agent._risk_limits, "check_perps_guards",
            return_value=RiskDecision(approved=False, reason="liquidation_too_close"),
        ):
            agent.run_cycle()
        assert ops.stream_len(hl_risk_approved("BTC")) == 0
        assert ops.hash_get(hl_risk_feedback("BTC")).get("reason") == "liquidation_too_close"

    def test_portfolio_heat_vetoes_new_entry(self, global_config):
        from risk.hl_limits import RiskDecision

        client, ops = _redis()
        agent = self._open_agent(client)
        agent._initialize()
        self._publish(ops, ts=9103)
        with patch.object(
            agent._risk_limits, "check_portfolio_heat",
            return_value=RiskDecision(approved=False, reason="portfolio_heat_exceeded"),
        ):
            agent.run_cycle()
        assert ops.stream_len(hl_risk_approved("BTC")) == 0
        assert ops.hash_get(hl_risk_feedback("BTC")).get("reason") == "portfolio_heat_exceeded"

    def test_sector_heat_vetoes_new_entry(self, global_config):
        from risk.hl_limits import RiskDecision

        client, ops = _redis()
        agent = self._open_agent(client)
        agent._initialize()
        self._publish(ops, ts=9104)
        with patch.object(
            agent._risk_limits, "check_sector_heat",
            return_value=RiskDecision(approved=False, reason="sector_heat_exceeded"),
        ):
            agent.run_cycle()
        assert ops.stream_len(hl_risk_approved("BTC")) == 0
        assert ops.hash_get(hl_risk_feedback("BTC")).get("reason") == "sector_heat_exceeded"


class TestVolatileRegimeVeto:
    """VOLATILE-regime gate — veto (or reduce) entries when RegimeClassifier labels VOLATILE."""

    def _agent(self, client, **risk_overrides) -> HLRiskAgent:
        return HLRiskAgent(
            load_config(),
            _hl_config(),
            client,
            _risk_config(**risk_overrides),
            _strategy_config(),
        )

    def _publish(self, ops, exchange_ts: int = 8001) -> None:
        ops.string_set(hl_features("BTC"), json.dumps(_features()), ttl=None)
        publish_signal(
            ops,
            Signal(
                symbol="BTC",
                side=Side.LONG,
                size=1.0,
                confidence=0.65,
                setup_id="hl_trend_continuation",
                exchange_ts=exchange_ts,
            ),
        )

    def test_volatile_regime_vetoed_with_reason(self, global_config):
        client, ops = _redis()
        agent = self._agent(client, volatile_regime_mode="veto")
        agent._initialize()
        ops.string_set(regime_current("BTC"), json.dumps({"regime": "VOLATILE"}), ttl=None)
        self._publish(ops)
        agent.run_cycle()
        assert ops.stream_len(hl_risk_approved("BTC")) == 0
        fb = ops.hash_get(hl_risk_feedback("BTC"))
        assert fb.get("reason") == "volatile_regime_veto"
        m = ops.hash_get(hl_monitoring_metrics()) or {}
        assert int(m.get("rejects_total", 0) or 0) >= 1

    def test_trending_regime_approved(self, global_config):
        client, ops = _redis()
        agent = self._agent(client, volatile_regime_mode="veto")
        agent._initialize()
        ops.string_set(regime_current("BTC"), json.dumps({"regime": "TRENDING"}), ttl=None)
        self._publish(ops, exchange_ts=8002)
        agent.run_cycle()
        assert ops.stream_len(hl_risk_approved("BTC")) >= 1

    def test_missing_regime_key_does_not_veto(self, global_config):
        client, ops = _redis()
        agent = self._agent(client, volatile_regime_mode="veto")
        agent._initialize()
        # No regime key in Redis → fail-open → signal reaches approval.
        self._publish(ops, exchange_ts=8003)
        agent.run_cycle()
        assert ops.stream_len(hl_risk_approved("BTC")) >= 1

    def test_mode_off_volatile_regime_still_approved(self, global_config):
        client, ops = _redis()
        agent = self._agent(client, volatile_regime_mode="off")
        agent._initialize()
        ops.string_set(regime_current("BTC"), json.dumps({"regime": "VOLATILE"}), ttl=None)
        self._publish(ops, exchange_ts=8004)
        agent.run_cycle()
        assert ops.stream_len(hl_risk_approved("BTC")) >= 1


class TestEdgeVsCostGate:
    """Edge-vs-cost gate — veto entries whose planned TP cannot clear round-trip fees.

    With _features(atr=100), mark_px=50_000, k_atr=2.0:
      stop_distance = 200; net_target_1_px ≈ 50_225 → TP distance ≈ 45 bps.

    Default floor (2.0 × 5.0 = 10 bps) → 45 bps passes easily.
    Tightened floor (2.0 × 25.0 = 50 bps) → 45 bps < 50 → veto fires.
    """

    def _agent(self, client, **risk_overrides) -> HLRiskAgent:
        return HLRiskAgent(
            load_config(),
            _hl_config(),
            client,
            _risk_config(**risk_overrides),
            _strategy_config(),
        )

    def _publish(self, ops, exchange_ts: int = 9001) -> None:
        ops.string_set(hl_features("BTC"), json.dumps(_features()), ttl=None)
        publish_signal(
            ops,
            Signal(
                symbol="BTC",
                side=Side.LONG,
                size=1.0,
                confidence=0.65,
                setup_id="hl_trend_continuation",
                exchange_ts=exchange_ts,
            ),
        )

    def test_sub_floor_tp_vetoed_with_reason(self, global_config):
        # Floor raised to 50 bps; computed TP ≈ 45 bps → veto.
        client, ops = _redis()
        agent = self._agent(
            client,
            edge_vs_cost_enabled=True,
            edge_vs_cost_min_ratio=2.0,
            edge_vs_cost_round_trip_bps=25.0,
        )
        agent._initialize()
        self._publish(ops)
        agent.run_cycle()
        assert ops.stream_len(hl_risk_approved("BTC")) == 0
        fb = ops.hash_get(hl_risk_feedback("BTC"))
        assert fb.get("reason") == "edge_below_cost"
        m = ops.hash_get(hl_monitoring_metrics()) or {}
        assert int(m.get("rejects_total", 0) or 0) >= 1

    def test_above_floor_tp_approved(self, global_config):
        # Default floor 10 bps; computed TP ≈ 45 bps → approved.
        client, ops = _redis()
        agent = self._agent(
            client,
            edge_vs_cost_enabled=True,
            edge_vs_cost_min_ratio=2.0,
            edge_vs_cost_round_trip_bps=5.0,
        )
        agent._initialize()
        self._publish(ops, exchange_ts=9002)
        agent.run_cycle()
        assert ops.stream_len(hl_risk_approved("BTC")) >= 1

    def test_gate_disabled_passes_sub_floor_tp(self, global_config):
        # Gate off → signal with ≈45 bps TP passes even if floor would veto.
        client, ops = _redis()
        agent = self._agent(
            client,
            edge_vs_cost_enabled=False,
            edge_vs_cost_min_ratio=2.0,
            edge_vs_cost_round_trip_bps=25.0,
        )
        agent._initialize()
        self._publish(ops, exchange_ts=9003)
        agent.run_cycle()
        assert ops.stream_len(hl_risk_approved("BTC")) >= 1


class TestAllocatorWeighting:
    """M3.4 — the risk agent consumes the published AllocationConfig.

    Two behaviours: (1) an inactive setup_id is vetoed before sizing
    (``allocator_inactive``); (2) an active setup_id's stop-derived size is
    scaled by its capital weight, then re-clamped so a weight > 1.0 can never
    breach the ``max_position_pct`` notional cap.

    Sizing arithmetic shared below: mark_px/oracle_px=50_000, capital=10_000,
    Phase 0 max_leverage=3.0 → notional cap in units = (10_000 * 3.0) / 50_000
    = 0.6. compute_size_from_stop is patched so the *base* size is fixed and
    only the weight multiply + clamp under test vary.
    """

    _SETUP = "hl_trend_continuation"

    def _agent(self, client) -> HLRiskAgent:
        return HLRiskAgent(
            load_config(),
            _hl_config(),
            client,
            _risk_config(),
            _strategy_config(),
        )

    def _publish(self, ops, exchange_ts: int = 10_001) -> None:
        ops.string_set(hl_features("BTC"), json.dumps(_features()), ttl=None)
        publish_signal(
            ops,
            Signal(
                symbol="BTC",
                side=Side.LONG,
                size=1.0,
                confidence=0.65,
                setup_id=self._SETUP,
                exchange_ts=exchange_ts,
            ),
        )

    def _write_config(self, ops, *, active=None, weights=None, weights_by_symbol=None) -> None:
        cfg = AllocationConfig(
            allocator_id="test",
            ts_ms=1,
            source="deterministic",
            regime_by_symbol={},
            active=active or {},
            weights=weights or {},
            families={},
            weights_by_symbol=weights_by_symbol or {},
        )
        ops.string_set(hl_allocator_config(), cfg.to_json(), ttl=None)

    def _approved_size(self, ops) -> float:
        entries = ops._r.xrange(hl_risk_approved("BTC"))
        assert entries, "expected an approved entry"
        return float(entries[-1][1]["size"])

    def test_inactive_setup_is_vetoed_with_reason(self, global_config):
        client, ops = _redis()
        agent = self._agent(client)
        agent._initialize()
        self._write_config(ops, active={self._SETUP: False})
        self._publish(ops)
        agent.run_cycle()
        # Nothing approved.
        assert ops.stream_len(hl_risk_approved("BTC")) == 0
        # Exact reject reason on the feedback hash + reject counters.
        fb = ops.hash_get(hl_risk_feedback("BTC"))
        assert fb.get("reason") == "allocator_inactive"
        assert fb.get("confidence") == "0.65"
        m = ops.hash_get(hl_monitoring_metrics()) or {}
        assert int(m.get("rejects_total", 0) or 0) >= 1
        assert int(m.get("allocator_inactive_total", 0) or 0) >= 1

    def test_active_weight_half_halves_the_size(self, global_config):
        client, ops = _redis()
        agent = self._agent(client)
        agent._initialize()
        # base 0.0004 (below the 0.6u leverage cap) → 0.5x = 0.0002, clamp is a no-op.
        self._write_config(ops, weights={self._SETUP: 0.5})
        self._publish(ops)
        with patch(
            "agents.hl_risk_agent.compute_size_from_stop", return_value=0.0004
        ):
            agent.run_cycle()
        assert self._approved_size(ops) == pytest.approx(0.0002)

    def test_per_symbol_weight_wins_over_flat_zero(self, global_config):
        # The live weight-0 trap (VPS 2026-07-15), inverted: the dominant-regime
        # flat map zeroes this setup, but BTC's own per-symbol map funds it —
        # sizing must route through the symbol, not the portfolio-global weight.
        client, ops = _redis()
        agent = self._agent(client)
        agent._initialize()
        self._write_config(
            ops,
            weights={self._SETUP: 0.0},
            weights_by_symbol={"BTC": {self._SETUP: 0.5}},
        )
        self._publish(ops)
        with patch(
            "agents.hl_risk_agent.compute_size_from_stop", return_value=0.0004
        ):
            agent.run_cycle()
        assert self._approved_size(ops) == pytest.approx(0.0002)

    def test_active_weight_above_one_clamped_to_notional_cap(self, global_config):
        client, ops = _redis()
        agent = self._agent(client)
        agent._initialize()
        # base 0.4 → 2x = 0.8, but the 3x leverage cap (0.6u) bounds it: NOT 0.8.
        self._write_config(ops, weights={self._SETUP: 2.0})
        self._publish(ops)
        with patch(
            "agents.hl_risk_agent.compute_size_from_stop", return_value=0.4
        ):
            agent.run_cycle()
        assert self._approved_size(ops) == pytest.approx(0.6)

    def test_no_allocator_key_is_floor_identical_to_pre_m3(self, global_config):
        # Rollback guarantee: no key → weight 1.0, all active → size == base,
        # the clamp is a no-op. This is the regression guard for pre-M3 sizing.
        client, ops = _redis()
        agent = self._agent(client)
        agent._initialize()
        self._publish(ops)
        with patch(
            "agents.hl_risk_agent.compute_size_from_stop", return_value=0.0004
        ):
            agent.run_cycle()
        assert ops.stream_len(hl_risk_approved("BTC")) >= 1
        assert self._approved_size(ops) == pytest.approx(0.0004)

    def test_decision_log_carries_weight_and_active_flag(self, global_config):
        client, ops = _redis()
        agent = self._agent(client)
        agent._initialize()
        self._write_config(ops, weights={self._SETUP: 0.5})
        self._publish(ops)
        with patch(
            "agents.hl_risk_agent.compute_size_from_stop", return_value=0.0004
        ):
            agent.run_cycle()
        entries = ops._r.xrange(hl_risk_approved("BTC"))
        assert entries
        fields = entries[-1][1]
        assert float(fields["strategy_weight"]) == pytest.approx(0.5)
        assert fields["allocator_active"] == "True"


class TestAllocatorPerSymbolRouting:
    """WI-3 — the active-set veto consults the PER-SYMBOL active map.

    A single published AllocationConfig carries per-symbol active sets. In the
    SAME cycle, an ETH signal must be gated against ETH's regime active set, not
    a portfolio-dominant one: ETH-TRENDING approves ewmac (TRENDING) and vetoes
    mean_reversion (RANGE-only).
    """

    def _agent(self, client) -> HLRiskAgent:
        return HLRiskAgent(
            load_config(),
            _hl_config(["ETH"]),
            client,
            _risk_config(),
            _strategy_config(),
        )

    def _publish(self, ops, setup_id: str, exchange_ts: int) -> None:
        ops.string_set(hl_features("ETH"), json.dumps(_features()), ttl=None)
        publish_signal(
            ops,
            Signal(
                symbol="ETH",
                side=Side.LONG,
                size=1.0,
                confidence=0.65,
                setup_id=setup_id,
                exchange_ts=exchange_ts,
            ),
        )

    def _write_per_symbol_config(self, ops) -> None:
        # ETH is TRENDING; per-symbol map activates ewmac, deactivates mean_reversion.
        cfg = AllocationConfig(
            allocator_id="test-ps",
            ts_ms=1,
            source="deterministic",
            regime_by_symbol={"ETH": "TRENDING"},
            # Flat fallback (union) would mark BOTH active — the test proves the
            # per-symbol map overrides the flat map for the veto.
            active={"hl_ewmac": True, "hl_mean_reversion": True},
            weights={"hl_ewmac": 1.0, "hl_mean_reversion": 1.0},
            families={},
            active_by_symbol={
                "ETH": {"hl_ewmac": True, "hl_mean_reversion": False},
            },
        )
        ops.string_set(hl_allocator_config(), cfg.to_json(), ttl=None)

    def test_eth_trending_vetoes_mean_reversion(self, global_config):
        client, ops = _redis()
        agent = self._agent(client)
        agent._initialize()
        self._write_per_symbol_config(ops)
        self._publish(ops, "hl_mean_reversion", exchange_ts=20_001)
        agent.run_cycle()
        # RANGE-only setup on a TRENDING symbol → vetoed (no approval).
        assert ops.stream_len(hl_risk_approved("ETH")) == 0
        fb = ops.hash_get(hl_risk_feedback("ETH"))
        assert fb.get("reason") == "allocator_inactive"

    def test_eth_trending_approves_ewmac(self, global_config):
        client, ops = _redis()
        agent = self._agent(client)
        agent._initialize()
        self._write_per_symbol_config(ops)
        self._publish(ops, "hl_ewmac", exchange_ts=20_002)
        with patch(
            "agents.hl_risk_agent.compute_size_from_stop", return_value=0.0004
        ):
            agent.run_cycle()
        # TRENDING setup on a TRENDING symbol → approved.
        assert ops.stream_len(hl_risk_approved("ETH")) >= 1

    def test_old_flat_config_still_gates_via_fallback(self, global_config):
        # BACK-COMPAT: an OLD config (flat active map, no per-symbol) still gates
        # correctly through the flat fallback.
        client, ops = _redis()
        agent = self._agent(client)
        agent._initialize()
        old_json = json.dumps({
            "allocator_id": "old",
            "ts_ms": 1,
            "source": "deterministic",
            "regime_by_symbol": {"ETH": "TRENDING"},
            "active": {"hl_ewmac": True, "hl_mean_reversion": False},
            "weights": {"hl_ewmac": 1.0, "hl_mean_reversion": 0.0},
            "families": {},
        })
        ops.string_set(hl_allocator_config(), old_json, ttl=None)
        self._publish(ops, "hl_mean_reversion", exchange_ts=20_003)
        agent.run_cycle()
        assert ops.stream_len(hl_risk_approved("ETH")) == 0
        fb = ops.hash_get(hl_risk_feedback("ETH"))
        assert fb.get("reason") == "allocator_inactive"


class TestPortfolioRiskGate:
    """M3.2 — family/correlation heat + concurrency floor enforced in HLRiskAgent.

    Two new portfolio constraints run beside the existing portfolio/sector heat
    gates (Story 07), before approval:
      * family heat — momentum (trend_continuation + breakout) cannot stack past
        ``allocator_max_family_heat_R``; a reversion trade in the same state passes.
      * concurrency — a NEW distinct setup is rejected once the open book already
        holds ``allocator_max_concurrent_strategies`` distinct setups.

    These are config-driven (the family taxonomy is DEFAULT_FAMILIES + overrides),
    so they enforce even with ``allocator_enabled=False`` (the floor rollout).
    """

    # Each test symbol in its OWN sector so the per-sector heat gate (which runs
    # before the family/concurrency gates) can never pre-empt the M3.2 constraints
    # under test. Callers may override sector_assignments via risk_overrides.
    _ISOLATING_SECTORS = {
        "BTC": "s_btc",
        "ETH": "s_eth",
        "SOL": "s_sol",
        "DOGE": "s_doge",
    }

    def _agent(self, client, **risk_overrides) -> HLRiskAgent:
        risk_overrides.setdefault("sector_assignments", self._ISOLATING_SECTORS)
        return HLRiskAgent(
            load_config(),
            _hl_config(),
            client,
            _risk_config(**risk_overrides),
            _strategy_config(),
        )

    def _publish(self, ops, setup: str, exchange_ts: int) -> None:
        ops.string_set(hl_features("BTC"), json.dumps(_features()), ttl=None)
        publish_signal(
            ops,
            Signal(
                symbol="BTC",
                side=Side.LONG,
                size=1.0,
                confidence=0.65,
                setup_id=setup,
                exchange_ts=exchange_ts,
            ),
        )

    def _seed_positions(self, ops, positions: dict) -> None:
        """Seed hl:executor:positions with a managed-position dict (must carry setup_id)."""
        ops.string_set(hl_executor_positions(), json.dumps(positions), ttl=None)

    def test_family_heat_vetoes_second_momentum_entry(self, global_config):
        from risk.hl_limits import RiskDecision

        client, ops = _redis()
        agent = self._agent(client)
        agent._initialize()
        # One momentum position already open on a different symbol.
        self._seed_positions(
            ops,
            {
                "ETH": {
                    "side": "LONG",
                    "size": 0.2,
                    "entry_px": 3_000.0,
                    "stop_px": 2_500.0,
                    "setup_id": "hl_trend_continuation",
                }
            },
        )
        self._publish(ops, setup="hl_breakout", exchange_ts=11_001)
        with patch.object(
            agent._risk_limits,
            "check_family_heat",
            return_value=RiskDecision(approved=False, reason="family_heat_exceeded"),
        ):
            agent.run_cycle()
        assert ops.stream_len(hl_risk_approved("BTC")) == 0
        assert ops.hash_get(hl_risk_feedback("BTC")).get("reason") == "family_heat_exceeded"
        m = ops.hash_get(hl_monitoring_metrics()) or {}
        assert int(m.get("rejects_total", 0) or 0) >= 1
        assert int(m.get("family_heat_total", 0) or 0) >= 1

    def test_reversion_entry_passes_family_gate_when_momentum_loaded(self, global_config):
        # A reversion signal in a momentum-loaded book is a DIFFERENT family →
        # the real (un-patched) family gate must let it through.
        client, ops = _redis()
        agent = self._agent(client)
        agent._initialize()
        self._seed_positions(
            ops,
            {
                "ETH": {
                    "side": "LONG",
                    "size": 0.2,
                    "entry_px": 3_000.0,
                    "stop_px": 2_500.0,
                    "setup_id": "hl_trend_continuation",
                }
            },
        )
        self._publish(ops, setup="hl_mean_reversion", exchange_ts=11_002)
        agent.run_cycle()
        assert ops.stream_len(hl_risk_approved("BTC")) >= 1

    def test_concurrency_cap_rejects_fourth_distinct_setup(self, global_config):
        from risk.hl_limits import RiskDecision

        client, ops = _redis()
        agent = self._agent(client)
        agent._initialize()
        # Three distinct setups already open (cap = 3).
        self._seed_positions(
            ops,
            {
                "ETH": {"side": "LONG", "size": 0.1, "entry_px": 3_000.0,
                        "stop_px": 2_900.0, "setup_id": "hl_trend_continuation"},
                "SOL": {"side": "LONG", "size": 1.0, "entry_px": 150.0,
                        "stop_px": 140.0, "setup_id": "hl_breakout"},
                "DOGE": {"side": "LONG", "size": 100.0, "entry_px": 0.5,
                         "stop_px": 0.45, "setup_id": "hl_mean_reversion"},
            },
        )
        self._publish(ops, setup="hl_fourth_setup", exchange_ts=11_003)
        with patch.object(
            agent._risk_limits,
            "check_concurrency",
            return_value=RiskDecision(approved=False, reason="concurrency_cap_exceeded"),
        ):
            agent.run_cycle()
        assert ops.stream_len(hl_risk_approved("BTC")) == 0
        assert ops.hash_get(hl_risk_feedback("BTC")).get("reason") == "concurrency_cap_exceeded"
        m = ops.hash_get(hl_monitoring_metrics()) or {}
        assert int(m.get("concurrency_cap_total", 0) or 0) >= 1

    def test_floor_families_enforced_without_allocator(self, global_config):
        # No allocator config published (floor). The family taxonomy still resolves
        # via DEFAULT_FAMILIES, so a real second-momentum entry trips a tightened
        # family cap — proving the gate works while allocator_enabled is False.
        client, ops = _redis()
        # Tighten the family cap and split BTC/ETH into distinct SECTORS so the
        # sector gate cannot pre-empt — isolating the family-correlation gate.
        agent = self._agent(
            client,
            allocator_max_family_heat_R=1.0,
            sector_assignments={"BTC": "btc_sector", "ETH": "eth_sector"},
        )
        agent._initialize()
        # ETH momentum position already at ~1.0R (the family cap), in its own sector.
        # ETH $150 + the new BTC entry (~$30k at 1%/3x) stays under the re-cohered
        # exposure gate (6.0 × 10_000 = $60k), so exposure cannot pre-empt; R =
        # |3000-2000| × 0.05 / (0.005 × 10_000) = 50 / 50 = 1.0R, exactly the tightened
        # 1.0 family cap.
        self._seed_positions(
            ops,
            {
                "ETH": {
                    "side": "LONG",
                    "size": 0.05,
                    "entry_px": 3_000.0,
                    "stop_px": 2_000.0,
                    "setup_id": "hl_trend_continuation",
                }
            },
        )
        self._publish(ops, setup="hl_breakout", exchange_ts=11_004)
        agent.run_cycle()
        assert ops.stream_len(hl_risk_approved("BTC")) == 0
        assert ops.hash_get(hl_risk_feedback("BTC")).get("reason") == "family_heat_exceeded"


def test_track_boundary_no_contracts_in_hl_risk_agent():
    root = Path(__file__).resolve().parents[2] / "src" / "agents" / "hl_risk_agent.py"
    tree = ast.parse(root.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            if node.module and node.module.split(".")[0] == "contracts":
                pytest.fail("hl_risk_agent imports contracts")
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.split(".")[0] == "contracts":
                    pytest.fail("hl_risk_agent imports contracts")
