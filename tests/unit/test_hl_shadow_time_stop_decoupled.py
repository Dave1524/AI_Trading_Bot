"""The shadow A/B control arm must NOT inherit the live time stop.

Live disabled its time stop on 2026-07-30 (config/defaults.yaml). The shadow
bookkeeper is the control arm for that experiment, and it used to be constructed
with ``time_stop_sec=self._time_stop_sec`` — so the config change would have
silently switched the control off too, leaving both arms clockless and the
experiment unable to say what removing the clock did.

A control that inherits the treatment is not a control. These tests fail red if
the two are ever re-coupled.
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "src"))

from risk.hl_default_risk_config import DEFAULT_HL_RISK_CONFIG

from tests.unit.test_hl_executor_tranches import _agent, _redis


def _live_agent():
    client, _ = _redis()
    agent = _agent(client)
    agent._initialize()
    return agent


def test_shadow_keeps_its_clock_while_live_has_none() -> None:
    agent = _live_agent()

    assert agent._time_stop_bars == 0, "live arm should ship with the time stop off"
    assert agent._shadow is not None
    assert agent._shadow._time_stop_sec > 0, (
        "control arm lost its time stop — the A/B has nothing to measure against"
    )


def test_shadow_horizon_comes_from_its_own_config_key() -> None:
    """Pins the source, not just the value: reading the live key again would pass a
    value check on any day the two happened to agree."""
    agent = _live_agent()

    assert agent._shadow is not None
    assert agent._shadow._time_stop_sec == DEFAULT_HL_RISK_CONFIG["shadow_time_stop_sec"]


def test_shadow_default_pins_the_pre_change_horizon() -> None:
    assert DEFAULT_HL_RISK_CONFIG["shadow_time_stop_sec"] == 3600.0
