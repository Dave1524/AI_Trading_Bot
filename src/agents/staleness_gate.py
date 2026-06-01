"""Shared fail-safe data-staleness gate for the HL critical-path agents (issue #15).

The HL data pipeline writes the shared ``system:data_stale`` flag ("1" = stale, halt;
"0" = fresh). The TA, Risk, and Executor agents must abstain while it is "1" so a signal
approved before a staleness flip is never filled on data the system has already declared
stale.

Fail-safe ("any failure -> HALT"): a Redis read error OR an explicit "1" means *not fresh*.
A missing key or "0" means fresh, matching the Polymarket executor gate.
"""

from __future__ import annotations

import logging

from redis_layer.keys import system_data_stale
from redis_layer.operations import RedisOperations

logger = logging.getLogger("polyscalper.agents.staleness_gate")


def is_data_fresh(redis_ops: RedisOperations) -> bool:
    """Return True only when ``system:data_stale`` is not "1".

    Pass the agent's live ``self.redis_ops`` at call time; never cache the handle, so a
    rebind of ``agent.redis_ops`` (as integration tests do) is honored. Returns False on
    any read error so the caller halts trading.
    """
    try:
        stale_val = redis_ops.string_get(system_data_stale())
    except Exception:
        logger.error(
            "Data-staleness read failed; treating as stale (halt)", exc_info=True
        )
        return False
    return stale_val != "1"
