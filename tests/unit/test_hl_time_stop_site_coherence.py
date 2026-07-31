"""The time stop is ONE concept living at two sites, and they must not drift.

  - ``target_planner._time_stop_sec(regime, cfg)`` picks per regime and lands on
    ``plan.time_stop_sec`` (trade-intent hints + the research vertical barrier).
  - ``HLExecutorAgent._time_stop_sec`` reads the global key and is what actually
    closes the position.

The executor never consults the plan. That split is why RANGE trades ran to the
global 3600s instead of the 1800s the planner had already decided for them
(observed live 2026-07-18..29: 14/14 exits at exactly 60.0 min). Changing one leg
without the other silently reopens the same gap — and skews the research labels
against what live holds, which is the parity contract this repo guards hardest.

These tests fail red on a one-legged edit.
"""

import pytest

from config import load_config
from exits.target_planner import REGIME_RANGE, _time_stop_sec

_REGIMES = (REGIME_RANGE, "TRENDING", "VOLATILE", "UNKNOWN")


def _live_target_planner_config() -> dict:
    return load_config().hyperliquid.target_planner_config()


@pytest.mark.parametrize("regime", _REGIMES)
def test_planner_time_stop_matches_executor_enforced_value(regime: str) -> None:
    """Every regime the planner can emit must agree with the global key the
    executor enforces — the planner cannot promise a horizon live won't honour."""
    config = _live_target_planner_config()
    executor_enforced = float(config.get("time_stop_sec", 0) or 0)

    assert float(_time_stop_sec(regime, config)) == executor_enforced


def test_range_override_is_not_a_hidden_second_horizon() -> None:
    """The RANGE override is only coherent when it equals the global key, because
    the executor is regime-blind. Keep them in lockstep or remove the override."""
    config = _live_target_planner_config()

    assert config["time_stop_sec_range"] == config["time_stop_sec"]


@pytest.mark.parametrize("regime", _REGIMES)
def test_time_stop_is_disabled_in_shipped_config(regime: str) -> None:
    """Shipped state (2026-07-30): off everywhere. Post-HTF re-basing, setups fire
    on the 1d bar with structural stops 5-22% away, so an intraday clock closed
    every trade before its thesis could resolve."""
    assert _time_stop_sec(regime, _live_target_planner_config()) == 0
