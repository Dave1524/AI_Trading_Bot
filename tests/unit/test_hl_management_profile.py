"""M0.5 — management profile on the strategy contract.

A strategy declares its exit behaviour (stop style + TPSplitPolicy) in config;
the profile rides the Signal → signal stream → UnifiedSignal → risk agent →
pre-trade context chain, and the exit engine consumes it per trade. Absent at
any hop → exact legacy behaviour (single net TP + breakeven/Chandelier trail).
"""

from __future__ import annotations

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "src"))

from config.loader import load_config
from config.schema import RedisConfig
from domain.types import Side
from exits.management_profile import (
    ManagementProfile,
    management_profile_from,
    resolve_management_profile,
)
from exits.stop_styles import STOP_STYLE_RATCHET, STOP_STYLE_TRAIL
from exits.tp_split_policy import TP_SPLIT_PRESETS
from pre_trade import build_context_from_signal
from pre_trade.context import PreTradeContext
from redis_layer.client import RedisClient
from redis_layer.keys import hl_features, hl_risk_approved, hl_signals
from redis_layer.operations import RedisOperations
from strategy.base import Signal, publish_signal
from strategy.trend import TrendContinuationStrategy
from venues.hyperliquid.adapters import HLSignalSource

from tests.unit.test_hl_strategies import make_features


def _redis() -> tuple[RedisClient, RedisOperations]:
    import fakeredis

    server = fakeredis.FakeServer()
    client = RedisClient(RedisConfig())
    client._client = fakeredis.FakeRedis(server=server, decode_responses=True)
    client._connected = True
    return client, RedisOperations(client)


RATCHET_40_40_20 = ManagementProfile(
    stop_style=STOP_STYLE_RATCHET, tp_split=TP_SPLIT_PRESETS["40_40_20"]
)


class TestManagementProfileType:
    def test_json_round_trip(self):
        parsed = management_profile_from(RATCHET_40_40_20.to_json())
        assert parsed == RATCHET_40_40_20
        assert parsed.tp_split is TP_SPLIT_PRESETS["40_40_20"] or parsed.tp_split == (
            TP_SPLIT_PRESETS["40_40_20"]
        )

    def test_dict_with_preset_name(self):
        profile = management_profile_from({"stop_style": "ratchet", "tp_split": "30_30_40"})
        assert profile is not None
        assert profile.stop_style == STOP_STYLE_RATCHET
        assert profile.tp_split == TP_SPLIT_PRESETS["30_30_40"]

    def test_unknown_stop_style_normalizes_to_trail(self):
        profile = management_profile_from({"stop_style": "warp_drive", "tp_split": "40_40_20"})
        assert profile is not None
        assert profile.stop_style == STOP_STYLE_TRAIL

    def test_no_split_profile_is_valid(self):
        profile = management_profile_from({"stop_style": "trail"})
        assert profile is not None
        assert profile.tp_split is None

    @pytest.mark.parametrize("raw", [None, "", "not json {", 42, ["x"]])
    def test_failsafe_returns_none(self, raw):
        assert management_profile_from(raw) is None


class TestResolveFromConfig:
    CONFIG = {
        "confidence": 0.65,
        "management_profiles": {
            "hl_trend_continuation": {"stop_style": "ratchet", "tp_split": "30_30_40"},
            "hl_mean_reversion": {"stop_style": "ratchet", "tp_split": "40_40_20"},
        },
    }

    def test_resolves_per_setup(self):
        profile = resolve_management_profile(self.CONFIG, "hl_trend_continuation")
        assert profile is not None
        assert profile.tp_split == TP_SPLIT_PRESETS["30_30_40"]

    def test_unassigned_setup_is_none(self):
        assert resolve_management_profile(self.CONFIG, "hl_breakout") is None

    def test_missing_section_is_none(self):
        assert resolve_management_profile({"confidence": 0.65}, "hl_breakout") is None

    def test_garbage_section_is_none(self):
        assert resolve_management_profile({"management_profiles": "nope"}, "x") is None


class TestSignalWire:
    def test_publish_signal_carries_profile(self):
        _, ops = _redis()
        signal = Signal(
            symbol="BTC", side=Side.LONG, size=1.0, confidence=0.65,
            setup_id="s", exchange_ts=111, management_profile=RATCHET_40_40_20,
        )
        publish_signal(ops, signal)
        _, fields = ops.stream_range(hl_signals("BTC"), start="-", end="+")[0]
        parsed = management_profile_from(fields["management_profile"])
        assert parsed == RATCHET_40_40_20

    def test_publish_signal_omits_field_when_unset(self):
        _, ops = _redis()
        signal = Signal(
            symbol="BTC", side=Side.LONG, size=1.0, confidence=0.65,
            setup_id="s", exchange_ts=111,
        )
        publish_signal(ops, signal)
        _, fields = ops.stream_range(hl_signals("BTC"), start="-", end="+")[0]
        assert "management_profile" not in fields

    def test_signal_source_maps_profile_through(self):
        _, ops = _redis()
        source = HLSignalSource(ops, ["BTC"])
        publish_signal(ops, Signal(
            symbol="BTC", side=Side.LONG, size=1.0, confidence=0.65,
            setup_id="s", exchange_ts=111, management_profile=RATCHET_40_40_20,
        ))
        publish_signal(ops, Signal(
            symbol="BTC", side=Side.LONG, size=1.0, confidence=0.65,
            setup_id="bare", exchange_ts=112,
        ))
        unified = source.get_signals()
        assert management_profile_from(unified[0].management_profile) == RATCHET_40_40_20
        assert unified[1].management_profile == ""


class TestContextStamping:
    def test_profile_stamps_stop_style(self):
        ctx = build_context_from_signal(
            "BTC", "s", "LONG", 0.65, 1000, {"mark_px": 50_000.0},
            management_profile=RATCHET_40_40_20,
        )
        assert ctx.exit_rules.stop_style == STOP_STYLE_RATCHET

    def test_no_profile_keeps_legacy_empty_style(self):
        ctx = build_context_from_signal("BTC", "s", "LONG", 0.65, 1000, {"mark_px": 50_000.0})
        assert ctx.exit_rules.stop_style == ""


class TestRiskAgentEndToEnd:
    def _drive(self, profile: ManagementProfile | None):
        from agents.hl_risk_agent import HLRiskAgent
        from tests.unit.test_hl_risk_agent import (
            _hl_config,
            _risk_config,
            _strategy_config,
            _features,
        )

        client, ops = _redis()
        agent = HLRiskAgent(
            load_config(), _hl_config(), client, _risk_config(), _strategy_config()
        )
        agent._initialize()
        ops.string_set(hl_features("BTC"), json.dumps(_features()), ttl=None)
        publish_signal(ops, Signal(
            symbol="BTC", side=Side.LONG, size=1.0, confidence=0.65,
            setup_id="hl_trend_continuation", exchange_ts=111,
            management_profile=profile,
        ))
        agent.run_cycle()
        entries = ops.stream_range(hl_risk_approved("BTC"), start="-", end="+")
        assert len(entries) == 1
        return PreTradeContext.from_json(entries[0][1]["pre_trade_context"])

    def test_profiled_signal_approves_with_ladder_and_ratchet(self):
        ctx = self._drive(RATCHET_40_40_20)
        assert ctx.exit_rules.tranche_mode is True
        assert len(ctx.exit_rules.targets) == 2
        assert ctx.exit_rules.partials == pytest.approx([0.40, 0.40])
        assert ctx.exit_rules.stop_style == STOP_STYLE_RATCHET

    def test_unprofiled_signal_stays_legacy(self):
        ctx = self._drive(None)
        assert ctx.exit_rules.tranche_mode is False
        assert len(ctx.exit_rules.targets) == 1
        assert ctx.exit_rules.stop_style == ""


class TestStrategyDeclaresProfile:
    FIRING = dict(
        adx_1m=30.0, ema20_15m=101.0, ema9_5m=200.0, ema21_5m=190.0,
        l2_imbalance=0.3, spread_bps=5.0,
    )

    def _fire(self, config: dict) -> Signal:
        s = TrendContinuationStrategy(config)
        s.on_bar(make_features(adx_1m=30.0, ema20_15m=100.0))  # prime regime slope
        signal = s.on_bar(make_features(**self.FIRING))
        assert signal is not None
        return signal

    def test_strategy_attaches_configured_profile(self):
        signal = self._fire({
            "management_profiles": {
                "hl_trend_continuation": {"stop_style": "ratchet", "tp_split": "30_30_40"},
            },
        })
        assert signal.management_profile is not None
        assert signal.management_profile.stop_style == STOP_STYLE_RATCHET
        assert signal.management_profile.tp_split == TP_SPLIT_PRESETS["30_30_40"]

    def test_unconfigured_strategy_emits_no_profile(self):
        assert self._fire({}).management_profile is None
