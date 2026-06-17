"""Phase 0 — risk-based sizing keystone (HL structural-R program).

Proves the keystone change: HL sizing is genuinely risk-based at 1% risk/trade with
a 3x per-trade leverage cap, sourced from the HL-isolated hyperliquid.exits.sizing
config (NOT the shared RiskConfig, which the loader validator caps at <=1x leverage
and Polymarket also reads). Also proves the re-cohered cap stack admits the larger
notional and that Polymarket sizing is byte-for-byte unchanged.

Worked math (capital $10k, risk 1%, mark $50k):
  40 bps stop  -> stop_distance 200  -> raw 0.5u  (risk-based binds) -> $25k notional, risk $100 = 1.0%
  12.5 bps stop-> stop_distance 62.5 -> raw 1.6u, capped 0.6u (3x)   -> $30k notional, risk $37.5 = 0.375%
"""

from __future__ import annotations

import json
import os
import sys

import fakeredis
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "src"))

from agents.hl_risk_agent import (
    _DEFAULT_HL_MAX_LEVERAGE,
    _DEFAULT_HL_RISK_PER_TRADE_PCT,
    HLRiskAgent,
)
from config.loader import load_config
from config.schema import GlobalConfig, RedisConfig, RiskConfig
from domain.types import Side
from redis_layer.client import RedisClient
from redis_layer.keys import hl_features, hl_risk_approved
from redis_layer.operations import RedisOperations
from risk.hl_default_risk_config import DEFAULT_HL_RISK_CONFIG
from risk.hl_limits import HLRiskLimits
from risk.hl_sizing import compute_size_from_stop
from strategy.base import Signal, publish_signal
from venues.hyperliquid.config import HLConfig

_CAPITAL = 10_000.0
_MARK = 50_000.0


class _Sig:
    """Minimal Signal stub with a settable price (mirrors test_hl_sizing_from_stop)."""

    def __init__(self, price: float = _MARK) -> None:
        self.price = price


def _hl_sizing_cfg(**overrides) -> dict:
    cfg = {"risk_per_trade_pct": 0.01, "max_leverage": 3.0}
    cfg.update(overrides)
    return cfg


# ---------------------------------------------------------------------------
# Pure sizer math — 1% risk + 3x leverage cap
# ---------------------------------------------------------------------------


class TestRiskBasedSizingMath:
    def test_structural_stop_risks_one_percent(self):
        # 40 bps stop (>= ~0.33%) -> risk-based binds, risk == 1% of capital.
        size = compute_size_from_stop(_Sig(), _CAPITAL, 200.0, _hl_sizing_cfg())
        assert size == pytest.approx(0.5)
        assert size * _MARK == pytest.approx(25_000.0)        # $25k notional (2.5x)
        assert 200.0 * size == pytest.approx(100.0)           # risk_usd = 1.0% capital

    def test_tight_stop_is_leverage_capped(self):
        # 12.5 bps stop -> raw 1.6u would be $80k, capped at 3x = $30k -> risk < 1%.
        size = compute_size_from_stop(_Sig(), _CAPITAL, 62.5, _hl_sizing_cfg())
        assert size == pytest.approx(0.6)
        assert size * _MARK == pytest.approx(30_000.0)        # $30k notional = 3x cap
        assert 62.5 * size == pytest.approx(37.5)             # risk_usd = 0.375% capital

    @pytest.mark.parametrize("stop_distance", [5.0, 10.0, 62.5, 100.0, 200.0, 500.0, 1500.0])
    def test_notional_never_exceeds_three_x(self, stop_distance):
        size = compute_size_from_stop(_Sig(), _CAPITAL, stop_distance, _hl_sizing_cfg())
        assert size * _MARK <= _CAPITAL * 3.0 + 1e-6

    def test_wider_stop_lets_risk_bind_below_leverage_cap(self):
        # 100 bps stop -> raw 0.2u, $10k notional (1x) — risk-based, well under 3x.
        size = compute_size_from_stop(_Sig(), _CAPITAL, 500.0, _hl_sizing_cfg())
        assert size == pytest.approx(0.2)
        assert 500.0 * size == pytest.approx(100.0)           # still 1.0% risk


class TestMaxLeveragePrecedence:
    def test_max_leverage_wins_over_max_position_pct(self):
        # Both present: max_leverage (3.0) governs the cap, not max_position_pct (0.003).
        cfg = {"risk_per_trade_pct": 0.01, "max_leverage": 3.0, "max_position_pct": 0.003}
        size = compute_size_from_stop(_Sig(), _CAPITAL, 62.5, cfg)
        assert size == pytest.approx(0.6)                     # 3x cap, not the 0.0006u fraction

    def test_zero_or_missing_max_leverage_falls_back_to_fraction(self):
        # No max_leverage -> legacy max_position_pct fraction governs (Polymarket shape).
        frac_only = compute_size_from_stop(_Sig(100.0), _CAPITAL, 0.02, {"max_position_pct": 0.003})
        zero_lev = compute_size_from_stop(_Sig(100.0), _CAPITAL, 0.02, {"max_position_pct": 0.003, "max_leverage": 0.0})
        assert frac_only == pytest.approx(0.3)
        assert zero_lev == pytest.approx(0.3)                 # 0/garbage leverage ignored


# ---------------------------------------------------------------------------
# Polymarket / shared-config regression — unchanged before & after
# ---------------------------------------------------------------------------


class TestPolymarketSizingUnchanged:
    def test_shared_riskconfig_defaults_unchanged(self):
        rc = RiskConfig()
        assert rc.max_position_pct == 0.003
        assert rc.risk_per_trade_pct == 0.005

    def test_loaded_shared_risk_untouched_by_hl_yaml_edit(self):
        cfg = load_config()
        assert cfg.risk.max_position_pct == 0.003          # the HL edit did NOT touch risk.*
        assert cfg.risk.risk_per_trade_pct == 0.005

    def test_fraction_only_sizer_identical_to_baseline(self):
        # The pre-Phase-0 baseline case (max_position_pct fraction, no leverage key).
        assert compute_size_from_stop(_Sig(100.0), _CAPITAL, 0.02, {}) == pytest.approx(0.3)


# ---------------------------------------------------------------------------
# Cap stack — re-cohered HL risk dict admits the 1%/3x notional
# ---------------------------------------------------------------------------


class TestCapStack:
    def test_default_dicts_carry_recohered_caps(self):
        # The canonical HL risk dict carries the leverage-multiple cap stack.
        assert DEFAULT_HL_RISK_CONFIG["max_position_pct"] == 3.0
        assert DEFAULT_HL_RISK_CONFIG["max_total_exposure_pct"] == 6.0

    def test_run_hl_dict_agrees(self):
        # CLAUDE.md: knobs live in BOTH config homes — they must not drift.
        from scripts.run_hl import _DEFAULT_RISK_CONFIG

        assert _DEFAULT_RISK_CONFIG["max_position_pct"] == DEFAULT_HL_RISK_CONFIG["max_position_pct"]
        assert _DEFAULT_RISK_CONFIG["max_total_exposure_pct"] == DEFAULT_HL_RISK_CONFIG["max_total_exposure_pct"]

    def test_three_x_position_passes_position_size_gate(self):
        limits = HLRiskLimits(DEFAULT_HL_RISK_CONFIG)
        assert limits.check_position_size(30_000.0, _CAPITAL).approved is True      # == 3x cap
        assert limits.check_position_size(30_001.0, _CAPITAL).approved is False     # just over -> rejected

    def test_two_concurrent_three_x_positions_pass_exposure(self):
        limits = HLRiskLimits(DEFAULT_HL_RISK_CONFIG)
        # $30k open + $30k new = $60k == 6x cap -> admitted.
        assert limits.check_exposure([30_000.0], 30_000.0, _CAPITAL).approved is True
        # A third leg pushes over the total-exposure cap -> rejected.
        assert limits.check_exposure([30_000.0, 30_000.0], 1.0, _CAPITAL).approved is False

    def test_three_x_with_structural_stop_clears_liquidation_buffer(self):
        # 3x leverage keeps the liq distance (~33% of entry) far outside 2.5x the
        # 40 bps stop, so the BLOCKING perps guard approves — 3x is not liq-constrained.
        limits = HLRiskLimits(DEFAULT_HL_RISK_CONFIG)
        decision = limits.check_perps_guards(
            entry_px=_MARK,
            stop_px=_MARK - 200.0,         # 40 bps stop
            size_usd=30_000.0,             # 3x notional
            capital_usd=_CAPITAL,
            side=Side.LONG,
            features={"funding_rate": 0.0},
        )
        assert decision.approved is True
        assert decision.reason == "ok"


# ---------------------------------------------------------------------------
# Config surface — the HL sizing knobs reach code via the accessor
# ---------------------------------------------------------------------------


class TestConfigSurface:
    def test_sizing_config_surfaces_phase0_knobs(self):
        sizing = load_config().hyperliquid.sizing_config()
        assert sizing["risk_per_trade_pct"] == 0.01
        assert sizing["max_leverage"] == 3.0

    def test_missing_block_falls_back_to_documented_defaults(self):
        # A GlobalConfig() built without YAML -> empty sizing dict. The agent helper
        # still resolves the documented HL defaults (no crash, no shared-risk coupling).
        assert GlobalConfig().hyperliquid.sizing_config() == {}
        assert _DEFAULT_HL_RISK_PER_TRADE_PCT == 0.01
        assert _DEFAULT_HL_MAX_LEVERAGE == 3.0


# ---------------------------------------------------------------------------
# Agent wiring — sizing reads HL config, not shared risk; clamp uses the leverage cap
# ---------------------------------------------------------------------------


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


def _features(atr: float | None = 100.0) -> dict:
    return {"updated_ts_ms": 1_000_000, "mark_px": _MARK, "oracle_px": _MARK, "atr_1m": atr}


def _agent() -> HLRiskAgent:
    client, ops = _redis()
    agent = HLRiskAgent(
        load_config(),
        _hl_config(),
        client,
        dict(DEFAULT_HL_RISK_CONFIG),
        {"pre_trade_min_fields": 5, "pre_trade_blocking": False, "confidence": 0.65},
        capital_usd=_CAPITAL,
    )
    agent._initialize()
    return agent, ops


class TestAgentSizingWiring:
    def test_sizing_config_uses_hl_knobs_not_shared_risk(self):
        from unittest.mock import patch

        agent, ops = _agent()
        ops.string_set(hl_features("BTC"), json.dumps(_features()), ttl=None)
        publish_signal(
            ops,
            Signal(symbol="BTC", side=Side.LONG, size=1.0, confidence=0.65,
                   setup_id="hl_trend_continuation", exchange_ts=4242),
        )
        with patch("agents.hl_risk_agent.compute_size_from_stop", return_value=0.001) as primary:
            agent.run_cycle()
        assert primary.called
        _sig, _capital, _stop_distance, cfg = primary.call_args.args
        assert cfg["risk_per_trade_pct"] == pytest.approx(0.01)     # HL 1%, NOT shared 0.005
        assert cfg["max_leverage"] == pytest.approx(3.0)
        assert cfg["reduce_size"] is False
        assert cfg["risk_per_trade_pct"] != agent.config.risk.risk_per_trade_pct

    def test_apply_strategy_weight_clamps_to_leverage_cap(self):
        agent, _ = _agent()
        assert agent._max_leverage() == pytest.approx(3.0)
        cap_units = (_CAPITAL * 3.0) / _MARK                       # 0.6
        # weight 1.0 -> exact no-op (rollback guarantee).
        assert agent._apply_strategy_weight(0.5, _MARK, 1.0) == pytest.approx(0.5)
        # weight 2.0 -> sized 1.0 clamped to max(base, cap) = cap.
        assert agent._apply_strategy_weight(0.5, _MARK, 2.0) == pytest.approx(cap_units)
        # weight 0.5 (under cap) -> halved.
        assert agent._apply_strategy_weight(0.5, _MARK, 0.5) == pytest.approx(0.25)

    def test_warmup_no_stop_plan_is_safe(self):
        agent, _ = _agent()
        sig = Signal(symbol="BTC", side=Side.LONG, size=1.0, confidence=0.65,
                     setup_id="hl_trend_continuation", exchange_ts=1)
        sig.price = _MARK
        size = agent._size_signal(sig, stop_plan=None, atr=100.0)   # legacy ATR-proxy fallback
        assert size >= 0.0
        assert size == size                                          # finite (not NaN)

    def test_end_to_end_signal_sized_and_approved(self):
        # Full path with the re-cohered caps: a clean BTC signal sizes to the new
        # leveraged notional and clears the gates (pre-Phase-0 it pinned at $30 / was
        # rejected at the $500 gate once genuinely sized).
        agent, ops = _agent()
        ops.string_set(hl_features("BTC"), json.dumps(_features()), ttl=None)
        publish_signal(
            ops,
            Signal(symbol="BTC", side=Side.LONG, size=1.0, confidence=0.65,
                   setup_id="hl_trend_continuation", exchange_ts=909),
        )
        agent.run_cycle()
        entries = ops._r.xrange(hl_risk_approved("BTC"))
        assert entries, "expected an approved entry at the re-cohered caps"
        size_units = float(entries[-1][1]["size"])
        assert size_units * _MARK <= _CAPITAL * 3.0 + 1e-6          # within the 3x leverage cap
        assert size_units * _MARK > 1_000.0                         # genuinely sized (not the old ~$30 pin)
