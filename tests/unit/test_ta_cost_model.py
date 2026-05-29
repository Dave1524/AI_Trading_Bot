"""Unit tests for CostModelEvaluator (Audit 2026-05-28 #5).

Locks the extracted cost-model collaborator to the behaviour previously inlined
in `TechnicalAnalystAgent._run_cycle_for_market` lines 519-536: build a
`CostModelInput` from book/liquidity state, then run `compute_cost` only when a
liquidity snapshot exists and the book is two-sided.
"""

from contracts import CostModelInput, CostModelOutput, LiquiditySnapshot
from contracts.enums import OrderIntent
from config.schema import CostModelConfig, LiquidityConfig
from edge_model.cost import compute_cost

from agents.ta_cost_model import CostModelEvaluator


def _snapshot(available_liquidity_usd: float = 50_000.0, imbalance: float = 0.5) -> LiquiditySnapshot:
    return LiquiditySnapshot(
        mid_price=0.55,
        available_liquidity_usd=available_liquidity_usd,
        depth_bps=40.0,
        imbalance=imbalance,
    )


def _evaluator() -> CostModelEvaluator:
    return CostModelEvaluator(CostModelConfig(), LiquidityConfig())


def test_valid_book_and_snapshot_returns_cost_output():
    """Two-sided book + snapshot -> a populated CostModelOutput."""
    out = _evaluator().evaluate(
        best_bid=0.54,
        best_ask=0.56,
        imbalance=0.5,
        available_liquidity_usd=50_000.0,
        snapshot=_snapshot(),
    )
    assert isinstance(out, CostModelOutput)
    assert out.expected_cost_bps >= 0.0


def test_none_snapshot_returns_none():
    """No liquidity snapshot -> evaluator short-circuits to None (no cost call)."""
    out = _evaluator().evaluate(
        best_bid=0.54,
        best_ask=0.56,
        imbalance=0.5,
        available_liquidity_usd=0.0,
        snapshot=None,
    )
    assert out is None


def test_zero_best_bid_returns_none():
    """One-sided book (best_bid <= 0) -> None even with a snapshot."""
    out = _evaluator().evaluate(
        best_bid=0.0,
        best_ask=0.56,
        imbalance=0.5,
        available_liquidity_usd=50_000.0,
        snapshot=_snapshot(),
    )
    assert out is None


def test_zero_best_ask_returns_none():
    """One-sided book (best_ask <= 0) -> None even with a snapshot."""
    out = _evaluator().evaluate(
        best_bid=0.54,
        best_ask=0.0,
        imbalance=0.5,
        available_liquidity_usd=50_000.0,
        snapshot=_snapshot(),
    )
    assert out is None


def test_matches_inlined_compute_cost_exactly():
    """Parity: evaluator output equals calling compute_cost with the hand-built
    CostModelInput the original inlined block constructed."""
    cost_config = CostModelConfig()
    liquidity_config = LiquidityConfig()
    snapshot = _snapshot(available_liquidity_usd=50_000.0, imbalance=0.42)
    best_bid, best_ask, imbalance = 0.54, 0.56, 0.42
    available_liquidity_usd = snapshot.available_liquidity_usd

    # Reconstruct the exact input the inlined code built (lines 520-526).
    order_size = (
        min(100.0, available_liquidity_usd * 0.01) if available_liquidity_usd > 0 else 100.0
    )
    expected_input = CostModelInput(
        book_depth_bps=abs(best_ask - best_bid) * 10_000 if (best_bid and best_ask) else 25.0,
        book_imbalance=imbalance,
        order_size=order_size,
        order_intent=OrderIntent.MAKER_LIMIT,
    )
    expected = compute_cost(
        expected_input,
        best_bid,
        best_ask,
        snapshot.available_liquidity_usd,
        cost_config,
        liquidity_config,
    )

    actual = CostModelEvaluator(cost_config, liquidity_config).evaluate(
        best_bid=best_bid,
        best_ask=best_ask,
        imbalance=imbalance,
        available_liquidity_usd=available_liquidity_usd,
        snapshot=snapshot,
    )
    assert actual == expected


def test_zero_liquidity_uses_default_order_size():
    """available_liquidity_usd == 0 falls back to order_size=100.0 (no /0)."""
    snapshot = _snapshot(available_liquidity_usd=0.0)
    out = CostModelEvaluator(CostModelConfig(), LiquidityConfig()).evaluate(
        best_bid=0.54,
        best_ask=0.56,
        imbalance=0.5,
        available_liquidity_usd=0.0,
        snapshot=snapshot,
    )
    # snapshot present + two-sided book -> compute_cost runs; zero liquidity
    # treated as unknown -> impact over bound -> None (matches compute_cost).
    assert out is None
