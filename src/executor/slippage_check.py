"""Slippage protection: reject order if slippage exceeds max (e.g. 1%)."""


def slippage_reject(slippage_pct: float, max_slippage_pct: float) -> bool:
    """Return True if order should be rejected (slippage too high); False if within limit."""
    return slippage_pct > max_slippage_pct
