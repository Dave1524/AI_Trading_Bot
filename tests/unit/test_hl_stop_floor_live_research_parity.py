"""Live ≡ research protective-stop FLOOR parity — Net-Edge Reset C-review (2026-08-01).

The bug this pins
------------------
``HLRiskAgent._stop_config_for_signal`` built the stop-engine config from
``hyperliquid.exits.stop_engine`` (YAML) alone. That block declares ``min_atr_pct``
but NOT ``min_stop_cost_mult`` / ``edge_vs_cost_round_trip_bps``, whose only
canonical home is ``DEFAULT_HL_RISK_CONFIG``. Both have fail-open engine defaults
(``min_stop_cost_mult`` -> 0.0 = cost floor DISABLED), so the live path silently ran
without the round-trip cost floor while the backtest preset applied 3.0x:

    interval   live (before)   research
    1m             10 bps        36 bps
    15m            20 bps        36 bps

That is train-serve skew — the #1 prod risk RESEARCH-001 exists to prevent — and it
made DOC-004's "min_stop_distance now floors at max(min_atr_pct, 3 x round_trip_bps)
= 36 bps" false on the live path for ~6 weeks. It was invisible because the live
roster is 1d-only, where the 100 bps ``min_atr_pct`` overlay dominates the 36 bps
cost floor and both paths agree by coincidence.

Why parametrized over KNOWN_BAR_INTERVALS
------------------------------------------
A test that only checked today's 1d roster would have passed throughout the bug's
whole life. Asserting the invariant at EVERY known interval is what makes the class
die: C4's 15m/1h strategies land on exactly the intervals where the two paths
diverged, so a regression here fails before a 15m strategy can trade on a floor the
backtest never simulated.
"""

from __future__ import annotations

import pytest

from adapters.types import UnifiedSignal
from agents.hl_risk_agent import HLRiskAgent
from backtest.config_adapter import build_research_config
from config.loader import load_config
from config.schema import RedisConfig
from exits.stop_engine import min_stop_distance
from market_data.candles import KNOWN_BAR_INTERVALS
from redis_layer.client import RedisClient
from risk.hl_default_risk_config import DEFAULT_HL_RISK_CONFIG
from strategy.meta import StrategyMeta
from venues.hyperliquid.config import HLConfig

_SETUP_ID = "hl_test_interval_probe"


def _redis_client() -> RedisClient:
    import fakeredis

    client = RedisClient(RedisConfig())
    client._client = fakeredis.FakeRedis(server=fakeredis.FakeServer(), decode_responses=True)
    client._connected = True
    return client


def _agent() -> HLRiskAgent:
    """A risk agent carrying the REAL live risk dict — the floors under test."""
    return HLRiskAgent(
        load_config(),
        HLConfig(
            mainnet_api="http://mainnet",
            testnet_api="http://testnet",
            mainnet_ws="ws://mainnet",
            testnet_ws="ws://testnet",
            testnet=True,
            symbols=["BTC"],
        ),
        _redis_client(),
        dict(DEFAULT_HL_RISK_CONFIG),
        {},
    )


def _signal() -> UnifiedSignal:
    return UnifiedSignal(
        venue="hyperliquid",
        symbol="BTC",
        direction="LONG",
        confidence=0.65,
        price=50_000.0,
        size=1.0,
        setup_id=_SETUP_ID,
        timestamp_ms=0,
    )


def _live_floor_bps(monkeypatch, interval: str) -> float:
    meta = StrategyMeta(
        setup_id=_SETUP_ID,
        display_name="Interval probe",
        family="trend",
        valid_regimes=("TRENDING",),
        capital_pct=0.30,
        management_profile_key="hl_test",
        bar_interval=interval,
    )
    monkeypatch.setattr("agents.hl_risk_agent.get_meta", lambda setup_id: meta)
    stop_config = _agent()._stop_config_for_signal(_signal())
    return min_stop_distance(1.0, stop_config) * 1e4


def _research_floor_bps(interval: str) -> float:
    values = build_research_config(load_config(), bar_interval=interval).values
    return min_stop_distance(1.0, values) * 1e4


@pytest.mark.parametrize("interval", sorted(KNOWN_BAR_INTERVALS))
def test_live_stop_floor_matches_research(monkeypatch, interval: str) -> None:
    """The live and research stop floors must be identical at EVERY known interval.

    Any divergence is train-serve skew: the backtest would size trades off a floor
    the live path does not enforce (or vice versa), so a verdict earned in research
    would not be the strategy that actually trades.
    """
    live = _live_floor_bps(monkeypatch, interval)
    research = _research_floor_bps(interval)

    assert live == pytest.approx(research), (
        f"{interval}: live stop floor {live:.1f} bps != research {research:.1f} bps — "
        "train-serve skew in the protective-stop floor"
    )


@pytest.mark.parametrize("interval", sorted(KNOWN_BAR_INTERVALS))
def test_live_stop_config_carries_the_cost_floor_knobs(monkeypatch, interval: str) -> None:
    """The cost-floor knobs must REACH the stop engine, not sit unread in the risk dict.

    Pins the mechanism rather than only the resulting number: the floor could match
    research by coincidence (as 1d did throughout the bug) while the knob is still
    absent and the cost floor still disabled.
    """
    meta = StrategyMeta(
        setup_id=_SETUP_ID,
        display_name="Interval probe",
        family="trend",
        valid_regimes=("TRENDING",),
        capital_pct=0.30,
        management_profile_key="hl_test",
        bar_interval=interval,
    )
    monkeypatch.setattr("agents.hl_risk_agent.get_meta", lambda setup_id: meta)
    stop_config = _agent()._stop_config_for_signal(_signal())

    assert stop_config["min_stop_cost_mult"] == DEFAULT_HL_RISK_CONFIG["min_stop_cost_mult"]
    assert (
        stop_config["edge_vs_cost_round_trip_bps"]
        == DEFAULT_HL_RISK_CONFIG["edge_vs_cost_round_trip_bps"]
    )


def test_cost_floor_binds_where_min_atr_pct_is_thinner(monkeypatch) -> None:
    """Anti-vacuity: at 1m the cost floor must be what BINDS (36 bps), not min_atr_pct.

    Without this the parity assertions above would still pass with the cost floor
    disabled on BOTH sides — the two paths would agree on the wrong number. 1m's
    min_atr_pct is 10 bps, so a 36 bps result proves 3.0 x 12 bps is actually applied.
    """
    expected = (
        DEFAULT_HL_RISK_CONFIG["min_stop_cost_mult"]
        * DEFAULT_HL_RISK_CONFIG["edge_vs_cost_round_trip_bps"]
    )

    assert _live_floor_bps(monkeypatch, "1m") == pytest.approx(expected)
