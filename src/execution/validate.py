"""Pre-trade validator for Hyperliquid orders.

Checks venue pre-conditions locally before sending an order or simulating a fill.
All methods return ``True`` (valid) or ``False`` (invalid); they never raise.
"""
from __future__ import annotations

import math

from venues.hyperliquid.meta import AssetConfig


class PreTradeValidator:
    """Validate order parameters against an :class:`AssetConfig`.

    Parameters
    ----------
    meta:
        Asset configuration for the market being traded (lot_size, tick_size,
        min_notional, etc.)
    """

    def __init__(self, meta: AssetConfig) -> None:
        self._meta = meta

    def check_min_notional(self, size: float, price: float) -> bool:
        """Return ``True`` if ``size * price >= meta.min_notional``."""
        return size * price >= self._meta.min_notional

    def check_oracle_distance(
        self,
        entry_px: float,
        oracle_px: float,
        max_bps: float = 200.0,
    ) -> bool:
        """Return ``True`` if the distance between *entry_px* and *oracle_px*
        is within *max_bps* basis points.

        ``distance_bps = |entry_px - oracle_px| / oracle_px * 10_000``
        """
        distance_bps = abs(entry_px - oracle_px) / oracle_px * 10_000
        return distance_bps <= max_bps

    def check_tick_lot(self, size: float, price: float) -> bool:
        """Return ``True`` if *size* is a multiple of ``meta.lot_size`` AND
        *price* is a multiple of ``meta.tick_size``.

        Uses relative tolerance 1e-9 via :func:`math.isclose` to avoid
        floating-point false negatives.
        """
        lot = self._meta.lot_size
        tick = self._meta.tick_size

        # n * lot ≈ size  ↔  size / lot ≈ integer
        size_steps = size / lot
        if not math.isclose(size_steps, round(size_steps), rel_tol=1e-9):
            return False

        # n * tick ≈ price  ↔  price / tick ≈ integer
        price_steps = price / tick
        if not math.isclose(price_steps, round(price_steps), rel_tol=1e-9):
            return False

        return True
