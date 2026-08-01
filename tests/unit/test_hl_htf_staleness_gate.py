"""HTF staleness-gate regression — the 2026-07-12 P0, made structurally impossible.

The 2026-07-12 P0: a flat 30s staleness window rejected EVERY HTF signal forever,
because a just-closed 1d bar's signal is legitimately ~86,400s old (the HTF snapshot
is stamped with the bar's open_ts_ms, not wall-clock arrival). The fix already lives
in ``HLRiskAgent._max_signal_age_ms`` — an interval-aware ceiling
(``max(floor_sec, _STALE_INTERVAL_MULTIPLIER * interval_sec)``) resolved from the
setup_id's registered ``bar_interval`` via ``strategy.registry.get_meta``.

This module pins that property STRUCTURALLY, parametrized over every interval in
``market_data.candles.KNOWN_BAR_INTERVALS`` (not just the strategies happening to be
registered today), so a future interval addition cannot silently regress the gate:

  (a) a signal stamped with the BAR-OPEN timestamp of a just-closed bar (age =
      exactly one bar's duration) PASSES — bar-open stamping is legitimate because
      the HTF snapshot's ``updated_ts_ms`` IS the bar's ``open_ts_ms``
      (``OnlineFeatureEngine._write_htf_snapshot``), not a bar-close/arrival time.
  (b) a signal one full interval OLDER than its ceiling is still REJECTED — the gate
      must never widen enough to admit a genuinely stale replay.

A THIRD test pins the fallback for an unregistered setup_id: ``_bar_interval`` used
to fall back to "1m" SILENTLY. A silently-misclassified HTF setup_id (typo, a
strategy that forgot to register its meta) would then be judged against a 90s
window instead of its real interval — the exact "dark, not loud" failure class the
06-30 warmup incident and this story's brief both call out. The fallback must now
log a warning naming the setup_id, per the brief: "make that path LOUD ... do not
widen the gate."
"""

from __future__ import annotations

import logging
import time

import pytest

from adapters.types import UnifiedSignal
from agents.hl_risk_agent import HLRiskAgent, _STALE_INTERVAL_MULTIPLIER
from config.loader import load_config
from config.schema import RedisConfig
from market_data.candles import KNOWN_BAR_INTERVALS, bar_interval_seconds
from redis_layer.client import RedisClient
from strategy.meta import StrategyMeta
from venues.hyperliquid.config import HLConfig


def _redis_client() -> RedisClient:
    import fakeredis

    server = fakeredis.FakeServer()
    client = RedisClient(RedisConfig())
    client._client = fakeredis.FakeRedis(server=server, decode_responses=True)
    client._connected = True
    return client


def _hl_config() -> HLConfig:
    return HLConfig(
        mainnet_api="http://mainnet",
        testnet_api="http://testnet",
        mainnet_ws="ws://mainnet",
        testnet_ws="ws://testnet",
        testnet=True,
        symbols=["BTC"],
    )


def _agent() -> HLRiskAgent:
    return HLRiskAgent(
        load_config(),
        _hl_config(),
        _redis_client(),
        {},  # risk_config: defaults suffice, we only exercise _is_stale_signal
        {},  # strategy_config
    )


def _signal(age_ms: int, setup_id: str) -> UnifiedSignal:
    return UnifiedSignal(
        venue="hyperliquid",
        symbol="BTC",
        direction="LONG",
        confidence=0.65,
        price=50_000.0,
        size=1.0,
        setup_id=setup_id,
        timestamp_ms=int(time.time() * 1000) - age_ms,
    )


@pytest.mark.parametrize("interval", sorted(KNOWN_BAR_INTERVALS))
def test_bar_open_timestamp_of_just_closed_bar_passes(monkeypatch, interval: str) -> None:
    """A signal stamped with the bar-open ts of a just-closed bar (age == one bar
    duration) is legitimate — never rejected, for EVERY known bar interval."""
    interval_sec = bar_interval_seconds(interval)
    meta = StrategyMeta(
        setup_id="hl_test_htf", display_name="Test", family="trend",
        valid_regimes=("TRENDING",), capital_pct=0.30,
        management_profile_key="hl_test", bar_interval=interval,
    )
    monkeypatch.setattr(
        "agents.hl_risk_agent.get_meta", lambda setup_id: meta if setup_id == "hl_test_htf" else (_ for _ in ()).throw(KeyError(setup_id))
    )
    agent = _agent()
    age_ms = int(interval_sec * 1000)

    assert agent._is_stale_signal(_signal(age_ms, "hl_test_htf")) is False


@pytest.mark.parametrize("interval", sorted(KNOWN_BAR_INTERVALS))
def test_one_interval_past_ceiling_is_rejected(monkeypatch, interval: str) -> None:
    """A signal one full interval OLDER than its own ceiling is still stale — the
    gate never widens enough to admit a genuinely stale replay, for EVERY known bar
    interval."""
    interval_sec = bar_interval_seconds(interval)
    meta = StrategyMeta(
        setup_id="hl_test_htf", display_name="Test", family="trend",
        valid_regimes=("TRENDING",), capital_pct=0.30,
        management_profile_key="hl_test", bar_interval=interval,
    )
    monkeypatch.setattr(
        "agents.hl_risk_agent.get_meta", lambda setup_id: meta if setup_id == "hl_test_htf" else (_ for _ in ()).throw(KeyError(setup_id))
    )
    agent = _agent()
    ceiling_ms = agent._max_signal_age_ms("hl_test_htf")
    age_ms = ceiling_ms + int(interval_sec * 1000)

    assert agent._is_stale_signal(_signal(age_ms, "hl_test_htf")) is True


def test_ceiling_widens_with_interval_but_never_below_floor(monkeypatch) -> None:
    """The ceiling must actually WIDEN with the interval, and never sit below the floor.

    Asserting only ``_STALE_INTERVAL_MULTIPLIER >= 1.0`` (as this test originally did)
    proves nothing about the ceiling: the multiplier could be perfectly fine while
    ``_max_signal_age_ms`` ignored bar_interval entirely and returned the flat 30s
    floor for every setup — which IS the 07-12 P0. So walk the real intervals in
    ascending duration and pin both properties on the RESOLVED ceiling:
      * strictly increasing once past the floor — the ceiling tracks the bar;
      * never below ``stale_data_threshold_sec`` — the fast-path replay guard holds.
    """
    assert _STALE_INTERVAL_MULTIPLIER >= 1.0

    agent = _agent()
    floor_ms = float(agent.config.risk.stale_data_threshold_sec) * 1000
    ceilings: list[tuple[str, int]] = []

    for interval in sorted(KNOWN_BAR_INTERVALS, key=bar_interval_seconds):
        meta = StrategyMeta(
            setup_id="hl_test_htf", display_name="Test", family="trend",
            valid_regimes=("TRENDING",), capital_pct=0.30,
            management_profile_key="hl_test", bar_interval=interval,
        )
        monkeypatch.setattr("agents.hl_risk_agent.get_meta", lambda _sid, m=meta: m)
        ceiling = agent._max_signal_age_ms("hl_test_htf")
        assert ceiling >= floor_ms, (
            f"{interval}: ceiling {ceiling}ms is below the {floor_ms}ms staleness floor"
        )
        ceilings.append((interval, ceiling))

    widened = [ms for _interval, ms in ceilings if ms > floor_ms]
    assert widened == sorted(widened) and len(set(widened)) == len(widened), (
        f"ceiling does not widen monotonically with interval: {ceilings}"
    )
    assert ceilings[-1][1] > ceilings[0][1], (
        f"the longest interval's ceiling is not wider than the shortest — "
        f"the gate is ignoring bar_interval: {ceilings}"
    )


def test_unregistered_setup_id_fallback_is_loud(caplog) -> None:
    """The 07-12-class trap, structurally: an unregistered/typo'd setup_id used to
    fall back to '1m' (a 90s ceiling) SILENTLY. A genuinely HTF setup_id that is
    unregistered (or missing bar_interval) would then be judged stale against a
    window ~1000x too tight, with nothing in the logs to explain why every signal
    from it vanishes. This must now log a warning naming the setup_id."""
    agent = _agent()
    with caplog.at_level(logging.WARNING, logger="polyscalper.agents.hl_risk"):
        interval = agent._bar_interval("hl_totally_unregistered_setup_id")

    assert interval == "1m"
    assert any(
        "hl_totally_unregistered_setup_id" in record.message
        for record in caplog.records
    ), "unregistered setup_id fallback did not log — the 06-30-class dark window is still silent"
