"""SPEC-002: Cost-model evaluation for the TA agent.

Extracted from `TechnicalAnalystAgent._run_cycle_for_market` (Audit 2026-05-28 #5).
Builds the `CostModelInput` from book/liquidity state and runs `compute_cost`,
returning `CostModelOutput | None`. Behaviour is identical to the inlined block;
this collaborator only isolates the cost-model concern so the agent's per-market
cycle stays focused on odds read, contrarian, and signal write.
"""

from __future__ import annotations

from typing import Any

from contracts import CostModelInput, CostModelOutput, LiquiditySnapshot
from contracts.enums import OrderIntent
from edge_model.cost import compute_cost


class CostModelEvaluator:
    """Composes `compute_cost` for the TA agent.

    Holds the cost-model and liquidity config so the agent passes only per-market
    book/liquidity state. Mirrors the executor's standalone collaborators.
    """

    def __init__(self, cost_config: Any, liquidity_config: Any) -> None:
        self._cost_config = cost_config
        self._liquidity_config = liquidity_config

    def evaluate(
        self,
        *,
        best_bid: float,
        best_ask: float,
        imbalance: float,
        available_liquidity_usd: float,
        snapshot: LiquiditySnapshot | None,
    ) -> CostModelOutput | None:
        """Build `CostModelInput` and run `compute_cost`.

        Returns `None` when there is no liquidity snapshot or the book is empty
        (`best_bid <= 0` or `best_ask <= 0`) — matching the original guard.
        """
        order_size = (
            min(100.0, available_liquidity_usd * 0.01)
            if available_liquidity_usd > 0
            else 100.0
        )
        cost_input = CostModelInput(
            book_depth_bps=abs(best_ask - best_bid) * 10_000
            if (best_bid and best_ask)
            else 25.0,
            book_imbalance=imbalance,
            order_size=order_size,
            order_intent=OrderIntent.MAKER_LIMIT,
        )
        if snapshot and best_bid > 0 and best_ask > 0:
            return compute_cost(
                cost_input,
                best_bid,
                best_ask,
                snapshot.available_liquidity_usd,
                self._cost_config,
                self._liquidity_config,
            )
        return None
