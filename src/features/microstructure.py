"""Microstructure feature functions for L2 order book analysis.

All functions are pure (no side effects) and operate on list[list[float]]
snapshots in the form [[price, size], ...] best-first.
"""

from __future__ import annotations


def spread_bps(bid: float, ask: float) -> float:
    """Bid-ask spread in basis points.

    Returns 0.0 if bid or ask is non-positive.
    """
    if bid <= 0.0 or ask <= 0.0:
        return 0.0
    mid = (bid + ask) / 2.0
    if mid == 0.0:
        return 0.0
    return (ask - bid) / mid * 10_000.0


def l2_imbalance(
    bids: list[list[float]],
    asks: list[list[float]],
    depth_levels: int = 5,
) -> float:
    """Order book imbalance: (bid_vol - ask_vol) / (bid_vol + ask_vol).

    Positive values indicate more bid pressure (bullish).
    Returns 0.0 if both sides are empty or total volume is zero.
    """
    bid_vol = sum(level[1] for level in bids[:depth_levels])
    ask_vol = sum(level[1] for level in asks[:depth_levels])
    total = bid_vol + ask_vol
    if total == 0.0:
        return 0.0
    return (bid_vol - ask_vol) / total


def ofi(
    prev_bids: list[list[float]],
    prev_asks: list[list[float]],
    curr_bids: list[list[float]],
    curr_asks: list[list[float]],
) -> float:
    """Order Flow Imbalance at the best bid/ask level.

    delta_bid:
      If curr_best_bid >= prev_best_bid: delta_bid = curr_bid_size - prev_bid_size
      Else: delta_bid = -prev_bid_size  (level moved away)

    delta_ask:
      If curr_best_ask <= prev_best_ask: delta_ask = curr_ask_size - prev_ask_size
      Else: delta_ask = -prev_ask_size  (level moved away)

    OFI = delta_bid - delta_ask  (positive = buying pressure)
    Returns 0.0 if either snapshot is empty.
    """
    if not prev_bids or not prev_asks or not curr_bids or not curr_asks:
        return 0.0

    prev_bid_px, prev_bid_sz = prev_bids[0][0], prev_bids[0][1]
    curr_bid_px, curr_bid_sz = curr_bids[0][0], curr_bids[0][1]
    prev_ask_px, prev_ask_sz = prev_asks[0][0], prev_asks[0][1]
    curr_ask_px, curr_ask_sz = curr_asks[0][0], curr_asks[0][1]

    if curr_bid_px >= prev_bid_px:
        delta_bid = curr_bid_sz - prev_bid_sz
    else:
        delta_bid = -prev_bid_sz

    if curr_ask_px <= prev_ask_px:
        delta_ask = curr_ask_sz - prev_ask_sz
    else:
        delta_ask = -prev_ask_sz

    return delta_bid - delta_ask


def depth_at_bps(side_levels: list[list[float]], mid: float, bps: float) -> float:
    """Total quantity within `bps` basis points of `mid`.

    threshold_pct = bps / 10_000
    Returns 0.0 if mid is zero or levels is empty.
    """
    if mid == 0.0 or not side_levels:
        return 0.0
    threshold = bps / 10_000.0
    return sum(
        level[1]
        for level in side_levels
        if abs(level[0] - mid) / mid <= threshold
    )
