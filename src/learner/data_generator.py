"""SPEC-006: Synthetic price/trade data for baseline backtester (AC-03)."""

import random
from dataclasses import dataclass

from contracts import TradeLog, TradeOutcome
from contracts.enums import OrderIntent

BULL = "bull"
BEAR = "bear"
VOLATILE = "volatile"
REGIMES = (BULL, BEAR, VOLATILE)


@dataclass
class SyntheticBar:
    timestamp: float
    open: float
    high: float
    low: float
    close: float


def _drift_and_vol(regime: str) -> tuple[float, float]:
    if regime == BULL:
        return (0.0002, 0.008)
    if regime == BEAR:
        return (-0.0002, 0.008)
    return (0.0, 0.015)


def generate_1m_bars(
    n_bars: int,
    regime: str = BULL,
    start_price: float = 50000.0,
    seed: int | None = 42,
) -> list[SyntheticBar]:
    """Generate synthetic 1m OHLC bars for baseline backtester.

    Regimes: bull (upward drift), bear (downward), volatile (high vol, no drift).
    """
    if regime not in REGIMES:
        regime = BULL
    if seed is not None:
        random.seed(seed)
    drift, vol = _drift_and_vol(regime)
    bars: list[SyntheticBar] = []
    t = 1700000000.0
    p = start_price
    for _ in range(n_bars):
        ret = drift + vol * (random.random() - 0.5)
        close = p * (1 + ret)
        high = max(p, close) * (1 + random.random() * 0.002)
        low = min(p, close) * (1 - random.random() * 0.002)
        bars.append(SyntheticBar(timestamp=t, open=p, high=high, low=low, close=close))
        p = close
        t += 60
    return bars


def bars_to_binary_outcomes(
    bars: list[SyntheticBar],
    direction: str = "YES",
) -> list[tuple[bool, float]]:
    """Convert bars to binary outcomes: (win, pnl_pct) per bar.

    YES = close > open; NO = close < open. PnL from binary payoff.
    """
    outcomes: list[tuple[bool, float]] = []
    for b in bars:
        win = b.close > b.open if direction == "YES" else b.close < b.open
        pnl = 0.01 if win else -0.01
        outcomes.append((win, pnl))
    return outcomes


def outcomes_to_trade_logs(
    outcomes: list[tuple[bool, float]],
    market_id: str = "synthetic_btc",
    base_ts: float = 1700000000.0,
) -> list[TradeLog]:
    """Convert synthetic outcomes to TradeLogs for backtester/learner."""
    logs: list[TradeLog] = []
    for i, (win, pnl_pct) in enumerate(outcomes):
        logs.append(
            TradeLog(
                market_id=market_id,
                direction="YES",
                size=10.0,
                outcome=TradeOutcome.WIN if win else TradeOutcome.LOSS,
                pnl_pct=pnl_pct,
                timestamp_placed=base_ts + i * 60,
                expected_cost_bps=50.0,
                realized_cost_bps=50.0,
                order_intent=OrderIntent.MAKER_LIMIT,
                filled=True,
                timestamp_fill=base_ts + i * 60 + 5,
            )
        )
    return logs
