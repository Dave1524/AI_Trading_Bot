"""StrategyAdapter — drop a registered ``BaseStrategy`` plugin into the backtester.

Resolves a ``setup_id`` to its registered class and instantiates a FRESH instance
bound to the run's config. Strategies are stateful (rolling close/ATR/break
deques), so a fresh instance per run is mandatory — state must never leak across
runs. Importing this module triggers plugin discovery as a side effect so the
registry is populated before the lookup.
"""

from __future__ import annotations

import strategy.plugins  # noqa: F401 — registration side effect (all 7 setups)
from strategy import registry
from strategy.base import BaseStrategy, Signal


class StrategyAdapter:
    """Thin wrapper over a registered strategy: ``on_bar(snapshot) -> Signal | None``."""

    def __init__(self, setup_id: str, config: dict) -> None:
        self.setup_id = setup_id
        strategy_cls = registry.get(setup_id)
        self._strategy: BaseStrategy = strategy_cls(config)

    def on_bar(self, snapshot: dict) -> Signal | None:
        """Evaluate one feature snapshot through the wrapped strategy."""
        return self._strategy.on_bar(snapshot)
