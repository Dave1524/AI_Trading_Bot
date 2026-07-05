"""Single source of truth for clearing every latch that suspends HL trading.

Used by both ``scripts/reset_hl_trading_halt.py`` (operator CLI) and the
``/hl/reset-halt`` dashboard route so the two paths can never drift. Clears:

- ``hl:kill_switch`` + reason       — HLKillSwitch.deactivate()
- ``hl:circuit_breaker:state``      — HLCircuitBreaker.reset()
- ``hl:executor:paused``            — session-drawdown auto-pause latch (the
                                      "Session paused (drawdown limit)" banner)
- ``hl:executor:session_baseline``  — dropped so the next fill re-baselines at
                                      current equity instead of immediately
                                      re-pausing while still down for the day
- ``hl:executor:reset_request``     — SET (not deleted): a marker the running
                                      executor consumes to drop its IN-MEMORY
                                      baseline. Without it the two DELs above are
                                      a no-op against a live engine, which re-arms
                                      hl:executor:paused within ~1s from memory.

The session-drawdown guard only ever *sets* hl:executor:paused (it auto-expires
at the Amsterdam trading-day boundary), so before this helper neither the script,
the route, nor an engine restart could clear it.
"""

from __future__ import annotations

from redis_layer.keys import (
    hl_executor_paused,
    hl_executor_reset_request,
    hl_executor_session_baseline,
)
from redis_layer.operations import RedisOperations
from risk.hl_circuit_breakers import HLCircuitBreaker
from risk.hl_default_risk_config import DEFAULT_HL_RISK_CONFIG
from risk.hl_kill_switch import HLKillSwitch

# The executor consumes the marker on its next ~1s cycle; a short TTL self-cleans
# if no engine is running so a later start never adopts a stale reset.
_RESET_REQUEST_TTL_SEC = 60


def reset_hl_trading_halt(ops: RedisOperations) -> None:
    """Clear every latch that halts or pauses HL trading."""
    HLKillSwitch(ops).deactivate()
    HLCircuitBreaker(ops, DEFAULT_HL_RISK_CONFIG).reset()
    ops.delete(hl_executor_paused())
    ops.delete(hl_executor_session_baseline())
    ops.string_set(hl_executor_reset_request(), "1", ttl=_RESET_REQUEST_TTL_SEC)
