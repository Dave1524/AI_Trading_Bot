"""Daily LLM spend tracking and cap enforcement.

In-memory per-date tracking; resets at midnight UTC.
"""

import logging
from datetime import datetime, timezone

from config.schema import LLMConfig

logger = logging.getLogger("polyscalper.openrouter")


class DailySpendTracker:
    """Track daily spend and enforce llm_daily_spend_cap_usd."""

    def __init__(self, config: LLMConfig) -> None:
        self._config = config
        self._spend_by_date: dict[str, float] = {}
        self._current_date: str = ""

    def _ensure_date(self) -> None:
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        if today != self._current_date:
            self._current_date = today
            self._spend_by_date[today] = self._spend_by_date.get(today, 0.0)

    def get_daily_spend(self) -> float:
        """Return spend for current UTC date."""
        self._ensure_date()
        return self._spend_by_date.get(self._current_date, 0.0)

    def would_exceed_cap(self, additional_cost: float) -> bool:
        """Return True if adding additional_cost would exceed daily cap."""
        return self.get_daily_spend() + additional_cost > self._config.llm_daily_spend_cap_usd

    def is_at_cap(self) -> bool:
        """Return True if daily spend already at or above cap."""
        return self.get_daily_spend() >= self._config.llm_daily_spend_cap_usd

    def add(self, cost_usd: float) -> None:
        """Record a cost for the current date."""
        self._ensure_date()
        self._spend_by_date[self._current_date] = self._spend_by_date.get(
            self._current_date, 0.0
        ) + cost_usd
        logger.info(
            "LLM daily spend: %.6f USD (cap %.2f)",
            self.get_daily_spend(),
            self._config.llm_daily_spend_cap_usd,
        )
