"""Realistic paper execution simulator for Hyperliquid IOC orders.

Fills IOC orders against a live L2 snapshot in price-priority order.
Supports partial fills, min-notional and oracle-distance rejection,
configurable artificial latency, and per-fill slippage in basis points.
"""
from __future__ import annotations

import time
from dataclasses import dataclass

from domain import Side


@dataclass
class Order:
    """An IOC order to simulate against an L2 snapshot."""
    market: str    # Symbol, e.g. "BTC"
    side: Side     # Side.LONG or Side.SHORT
    size: float    # Base currency quantity (e.g. BTC)


@dataclass
class PaperSimConfig:
    """Configuration for :class:`PaperSim`."""
    min_notional_usd: float = 10.0
    oracle_distance_bps: float = 200.0
    latency_ms: float = 0.0


@dataclass
class PaperFillResult:
    """Result of a simulated IOC fill attempt."""
    filled: bool
    filled_size: float
    avg_px: float | None
    slippage_bps: float | None
    reject_reason: str | None  # "min_notional" | "oracle_distance" | None


_UNFILLED = PaperFillResult(
    filled=False,
    filled_size=0.0,
    avg_px=None,
    slippage_bps=None,
    reject_reason=None,
)


class PaperSim:
    """Simulate IOC order execution against an L2 snapshot.

    Parameters
    ----------
    config:
        Simulator configuration (notional floor, oracle distance cap, latency).
    """

    def __init__(self, config: PaperSimConfig | None = None) -> None:
        self._config = config or PaperSimConfig()

    def fill(
        self,
        order: Order,
        l2_snapshot: dict,
        oracle_px: float,
        mid_px: float,
    ) -> PaperFillResult:
        """Simulate an IOC fill.

        Parameters
        ----------
        order:
            The order to fill.
        l2_snapshot:
            Dict with keys ``"asks"`` and ``"bids"``, each a
            ``list[list[float]]`` of ``[price, size]`` pairs.
            Asks sorted ascending, bids sorted descending.
        oracle_px:
            Current oracle / index price used for distance check.
        mid_px:
            Mid-market price used for slippage calculation.

        Returns
        -------
        PaperFillResult
        """
        cfg = self._config

        # 1. Min-notional check
        if order.size * mid_px < cfg.min_notional_usd:
            return PaperFillResult(
                filled=False,
                filled_size=0.0,
                avg_px=None,
                slippage_bps=None,
                reject_reason="min_notional",
            )

        # 2. Oracle-distance check using best price on the relevant book side
        asks: list[list[float]] = l2_snapshot.get("asks", [])
        bids: list[list[float]] = l2_snapshot.get("bids", [])

        if order.side == Side.LONG:
            book_side = asks  # sweep asks ascending
        else:
            book_side = bids  # sweep bids descending

        if book_side:
            entry_px = book_side[0][0]
            distance_bps = abs(entry_px - oracle_px) / oracle_px * 10_000
            if distance_bps > cfg.oracle_distance_bps:
                return PaperFillResult(
                    filled=False,
                    filled_size=0.0,
                    avg_px=None,
                    slippage_bps=None,
                    reject_reason="oracle_distance",
                )

        # 3. Artificial latency
        if cfg.latency_ms > 0:
            time.sleep(cfg.latency_ms / 1000.0)

        # 4. Sweep the book
        if not book_side:
            return PaperFillResult(
                filled=False,
                filled_size=0.0,
                avg_px=None,
                slippage_bps=None,
                reject_reason=None,
            )

        remaining = order.size
        weighted_px_sum = 0.0
        filled_size = 0.0

        for level in book_side:
            if remaining <= 0:
                break
            level_px: float = level[0]
            level_sz: float = level[1]
            take = min(remaining, level_sz)
            weighted_px_sum += take * level_px
            filled_size += take
            remaining -= take

        if filled_size == 0.0:
            return PaperFillResult(
                filled=False,
                filled_size=0.0,
                avg_px=None,
                slippage_bps=None,
                reject_reason=None,
            )

        avg_fill_px = weighted_px_sum / filled_size
        side_sign = 1.0 if order.side == Side.LONG else -1.0
        slippage_bps = (avg_fill_px - mid_px) / mid_px * 10_000 * side_sign
        filled = filled_size >= order.size  # True only if fully filled

        return PaperFillResult(
            filled=filled,
            filled_size=filled_size,
            avg_px=avg_fill_px,
            slippage_bps=slippage_bps,
            reject_reason=None,
        )
