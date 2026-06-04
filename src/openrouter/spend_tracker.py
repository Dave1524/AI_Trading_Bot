"""Daily LLM spend tracking and cap enforcement.

In-memory per-process tracking, scoped per feature per UTC date; resets at
midnight UTC. Story 226 split the single global cap into per-feature budgets
(``LLMConfig.llm_daily_spend_caps``); an unknown feature falls back to the
``"default"`` cap, mirroring ``routing.get_model_for_task_type``.
"""

import logging
from datetime import datetime, timezone

from config.schema import LLMConfig

logger = logging.getLogger("polyscalper.openrouter")


class DailySpendTracker:
    """Track daily LLM spend per feature and enforce per-feature budgets.

    Spend is bucketed as ``date -> feature -> usd``. All query/mutation methods
    take an optional ``feature`` arg defaulting to ``"default"`` so existing
    callers that pass no feature keep their prior behaviour (LSP).
    """

    def __init__(self, config: LLMConfig) -> None:
        self._config = config
        self._spend_by_date: dict[str, dict[str, float]] = {}
        self._current_date: str = ""

    def _ensure_date(self) -> None:
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        if today != self._current_date:
            self._current_date = today
            self._spend_by_date.setdefault(today, {})

    def _cap_for(self, feature: str) -> float:
        """Return the daily USD cap for a feature; the ``default`` cap if unknown."""
        caps = self._config.llm_daily_spend_caps
        return caps.get(feature, caps["default"])

    def get_daily_spend(self, feature: str = "default") -> float:
        """Return spend for this feature on the current UTC date."""
        self._ensure_date()
        return self._spend_by_date.get(self._current_date, {}).get(feature, 0.0)

    def would_exceed_cap(self, additional_cost: float, feature: str = "default") -> bool:
        """Return True if adding additional_cost would exceed this feature's cap."""
        return self.get_daily_spend(feature) + additional_cost > self._cap_for(feature)

    def is_at_cap(self, feature: str = "default") -> bool:
        """Return True if this feature's spend is already at or above its cap."""
        return self.get_daily_spend(feature) >= self._cap_for(feature)

    def add(self, cost_usd: float, feature: str = "default") -> None:
        """Record a cost against this feature for the current UTC date."""
        self._ensure_date()
        bucket = self._spend_by_date[self._current_date]
        bucket[feature] = bucket.get(feature, 0.0) + cost_usd
        logger.info(
            "LLM daily spend [%s]: %.6f USD (cap %.2f)",
            feature,
            self.get_daily_spend(feature),
            self._cap_for(feature),
        )

    def budget_remaining(self, feature: str) -> float:
        """Return remaining budget for this feature (never below zero)."""
        return max(0.0, self._cap_for(feature) - self.get_daily_spend(feature))
