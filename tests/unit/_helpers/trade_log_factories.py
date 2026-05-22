"""Shared TradeLog factories for unit tests."""

from __future__ import annotations

from typing import Any

from contracts import TradeLog, TradeOutcome, OrderIntent, ExitReasonCode


def _default_pnl_pct(outcome: TradeOutcome) -> float:
    if outcome == TradeOutcome.WIN:
        return 0.01
    if outcome == TradeOutcome.LOSS:
        return -0.01
    return 0.0


def make_trade_log(
    *,
    outcome: TradeOutcome = TradeOutcome.WIN,
    ts: float = 1_700_000_000.0,
    **overrides: Any,
) -> TradeLog:
    fields: dict[str, Any] = dict(
        market_id="m1",
        direction="YES",
        size=10.0,
        outcome=outcome,
        pnl_pct=_default_pnl_pct(outcome),
        timestamp_placed=ts,
        expected_cost_bps=50.0,
        realized_cost_bps=50.0,
        order_intent=OrderIntent.MAKER_LIMIT,
        filled=True,
        timestamp_fill=ts + 5,
        setup_id="wyckoff_spring",
        exit_reason_code=ExitReasonCode.FILLED_TP,
        gas_usd=0.01,
        llm_usd=0.0,
        market_slug="btc-above-100k",
    )
    fields.update(overrides)
    return TradeLog(**fields)


def make_trade_logs(
    n_wins: int,
    n_losses: int,
    *,
    base_ts: float = 1_700_000_000.0,
) -> list[TradeLog]:
    """Evenly interleaved wins/losses so hold-out validation passes.

    Matches the original `_make_logs` semantics: distributes wins evenly across
    the sequence rather than blocking all wins followed by all losses.
    """
    total = n_wins + n_losses
    logs: list[TradeLog] = []
    for i in range(total):
        is_win = (i + 1) * n_wins // total > i * n_wins // total
        outcome = TradeOutcome.WIN if is_win else TradeOutcome.LOSS
        logs.append(make_trade_log(
            market_id=f"m{i}",
            outcome=outcome,
            ts=base_ts + i,
        ))
    return logs
