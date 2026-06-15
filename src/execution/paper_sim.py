"""Realistic paper execution simulator for Hyperliquid IOC and trigger orders.

Fills IOC orders against a live L2 snapshot in price-priority order. Supports
partial fills, min-notional and oracle-distance rejection, configurable
artificial latency, and per-fill slippage in basis points.

SPEC-009 S8.1 (Story 06): also simulates protective stop / take-profit TRIGGER
orders. A trigger order (``order.tpsl`` set) does not sweep the book; it fires a
reduce-only fill at the trigger price (worst-case assumption) once the current
mark crosses the trigger in the closing direction.
"""
from __future__ import annotations

import time
from dataclasses import dataclass

from domain import Side


@dataclass
class Order:
    """An order to simulate against an L2 snapshot.

    A plain IOC order leaves the trigger fields unset. A protective stop /
    take-profit order sets ``tpsl`` ("sl" | "tp") and ``trigger_px``; ``side`` is
    then the CLOSING side (a stop on a LONG position is a SHORT/sell order).
    """
    market: str    # Symbol, e.g. "BTC"
    side: Side     # Side.LONG or Side.SHORT (closing side for a trigger order)
    size: float    # Base currency quantity (e.g. BTC)
    trigger_px: float | None = None  # trigger price for a stop/TP order
    tpsl: str | None = None          # "sl" | "tp"; None = plain IOC order
    is_market: bool = False          # True = stop-MARKET (get out, not a better price)


@dataclass
class PaperSimConfig:
    """Configuration for :class:`PaperSim`."""
    min_notional_usd: float = 10.0
    oracle_distance_bps: float = 200.0
    latency_ms: float = 0.0


@dataclass
class PaperFillResult:
    """Result of a simulated fill attempt (IOC, trigger, or maker)."""
    filled: bool
    filled_size: float
    avg_px: float | None
    slippage_bps: float | None
    reject_reason: str | None  # "min_notional" | "oracle_distance" | "maker_expired" | None
    trigger_fired: bool = False  # True when a stop/TP trigger condition was met
    liquidity_role: str = "taker"  # "taker" | "maker"


_UNFILLED = PaperFillResult(
    filled=False,
    filled_size=0.0,
    avg_px=None,
    slippage_bps=None,
    reject_reason=None,
)


def check_maker_fill(
    order: Order,
    limit_px: float,
    mark_px: float,
    placed_at: float,
    max_wait_sec: float,
    now: float,
) -> PaperFillResult:
    """Check if a resting post-only maker limit fills at this mark_px tick.

    Fill condition (adverse selection / passive fill):
      LONG at bid: fills when mark_px <= limit_px (a seller crossed our bid)
      SHORT at ask: fills when mark_px >= limit_px (a buyer lifted our ask)

    Boundary: mark_px == limit_px → filled.
    Expired: (now - placed_at) >= max_wait_sec → "maker_expired", no fill.
    Never raises.
    """
    if now - placed_at >= max_wait_sec:
        return PaperFillResult(
            filled=False,
            filled_size=0.0,
            avg_px=None,
            slippage_bps=None,
            reject_reason="maker_expired",
            liquidity_role="maker",
        )
    crossed = (
        (order.side == Side.LONG and mark_px <= limit_px)
        or (order.side == Side.SHORT and mark_px >= limit_px)
    )
    if not crossed:
        return PaperFillResult(
            filled=False,
            filled_size=0.0,
            avg_px=None,
            slippage_bps=None,
            reject_reason=None,
            liquidity_role="maker",
        )
    return PaperFillResult(
        filled=True,
        filled_size=order.size,
        avg_px=limit_px,
        slippage_bps=0.0,  # maker fills at the posted price — no slippage
        reject_reason=None,
        liquidity_role="maker",
    )


def _trigger_fired(side: Side, tpsl: str, trigger_px: float, mark_px: float) -> bool:
    """Has a reduce-only stop/TP trigger crossed (SPEC-009 S8.1)?

    The order ``side`` is the CLOSING side, so the fire direction is:
      - sl + SHORT (closing a LONG): mark fell to/through the stop -> mark <= trigger
      - sl + LONG  (closing a SHORT): mark rose to/through the stop -> mark >= trigger
      - tp + SHORT (closing a LONG): mark rose to the target        -> mark >= trigger
      - tp + LONG  (closing a SHORT): mark fell to the target        -> mark <= trigger
    """
    if tpsl == "sl":
        return mark_px <= trigger_px if side == Side.SHORT else mark_px >= trigger_px
    return mark_px >= trigger_px if side == Side.SHORT else mark_px <= trigger_px


class PaperSim:
    """Simulate IOC and trigger order execution against an L2 snapshot.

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
        mark_px_for_trigger: float | None = None,
    ) -> PaperFillResult:
        """Simulate a fill.

        For a trigger order (``order.tpsl`` set) the book is irrelevant: the order
        fires a reduce-only fill at ``order.trigger_px`` once ``mark_px_for_trigger``
        crosses it in the closing direction, else returns an unfilled result. A
        plain IOC order (``tpsl`` unset) runs the existing book-sweep path.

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
        mark_px_for_trigger:
            Current mark used to evaluate a stop/TP trigger; ignored for IOC orders.

        Returns
        -------
        PaperFillResult
        """
        if order.tpsl is not None:
            return self._evaluate_trigger(order, mark_px_for_trigger)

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

    def _evaluate_trigger(
        self, order: Order, mark_px_for_trigger: float | None
    ) -> PaperFillResult:
        """Fire a reduce-only stop/TP fill at the trigger price when crossed (S8.1)."""
        if (
            mark_px_for_trigger is None
            or order.trigger_px is None
            or not _trigger_fired(
                order.side, order.tpsl or "", order.trigger_px, mark_px_for_trigger
            )
        ):
            return PaperFillResult(
                filled=False,
                filled_size=0.0,
                avg_px=None,
                slippage_bps=None,
                reject_reason=None,
                trigger_fired=False,
            )
        return PaperFillResult(
            filled=True,
            filled_size=order.size,
            avg_px=order.trigger_px,
            slippage_bps=0.0,
            reject_reason=None,
            trigger_fired=True,
        )
