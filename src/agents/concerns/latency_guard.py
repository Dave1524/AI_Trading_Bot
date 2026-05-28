"""Latency budget guard — abstains a cycle if elapsed time already exceeds the budget."""

from __future__ import annotations

import logging

from utils.time import elapsed_ms

logger = logging.getLogger("polyscalper.agent.concerns.latency_guard")


class LatencyGuard:
    """Pre-cycle latency check (AC-02)."""

    def __init__(self, agent_name: str, budget_ms: int) -> None:
        self._agent_name = agent_name
        self._budget_ms = budget_ms

    def check(self, cycle_start: float) -> bool:
        ms = elapsed_ms(cycle_start)
        if ms > self._budget_ms:
            logger.warning(
                "[%s] Latency %.1fms exceeds budget %dms — abstaining",
                self._agent_name,
                ms,
                self._budget_ms,
            )
            return False
        return True
