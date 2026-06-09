"""Pure perps liquidation- and funding-aware guard (SPEC-009 S6).

Three stateless functions — no Redis, no agents, no side effects:

- ``compute_liquidation_price`` — the mark-price liquidation level (S6.1).
- ``check_liquidation_buffer``  — BLOCKING gate: the stop must sit well inside
  the liquidation distance (``liq_distance >= liq_buffer_mult * stop_distance``).
- ``check_funding_bias``        — ADVISORY: flags a funding headwind when the
  estimated funding cost exceeds ``funding_r_threshold`` of the initial R (S6.2).

Liquidation gate is FAIL-CLOSED: an unknown liquidation price returns
``approved=False`` (a leveraged position whose buffer cannot be confirmed is
unacceptable). ``RiskDecision`` is ``risk.hl_limits.RiskDecision`` —
distinct from ``adapters.types.RiskDecision``.
"""

from __future__ import annotations

from dataclasses import dataclass

from domain.types import Side  # Side.LONG / Side.SHORT only — never BUY/SELL

from risk.hl_limits import RiskDecision


@dataclass(frozen=True)
class FundingDecision:
    """Advisory funding outlook for a planned hold. Never blocks the trade."""

    funding_headwind: bool          # cost / initial_R exceeds funding_r_threshold
    estimated_funding_cost_usd: float
    initial_r_usd: float            # |entry - stop| * size_units


def compute_liquidation_price(
    entry_px: float,
    side: Side,
    leverage: float,
    maintenance_margin_rate: float,  # [VERIFY] per-asset HL maintenance-margin tier
) -> float:
    """Return the mark price at which the position is liquidated (S6.1).

    LONG:  entry * (1 - 1/leverage + mmr)
    SHORT: entry * (1 + 1/leverage - mmr)
    Raises ValueError when leverage <= 0 or mmr < 0 or mmr >= 1.
    """
    if leverage <= 0:
        raise ValueError("leverage must be positive")
    if maintenance_margin_rate < 0 or maintenance_margin_rate >= 1:
        raise ValueError("maintenance_margin_rate must be in [0, 1)")
    initial_margin_rate = 1.0 / leverage
    if side is Side.LONG:
        return entry_px * (1.0 - initial_margin_rate + maintenance_margin_rate)
    return entry_px * (1.0 + initial_margin_rate - maintenance_margin_rate)


def check_liquidation_buffer(
    entry_px: float,
    stop_px: float,
    liq_px: float | None,
    side: Side,  # carried for symmetry / future per-side rules; distance is absolute
    liq_buffer_mult: float = 2.5,
) -> RiskDecision:
    """BLOCKING: reject when |entry - liq| < liq_buffer_mult * |entry - stop|.

    liq_px is None -> approved=False "liquidation_unknown" (fail-closed).
    buffer violated -> approved=False "liquidation_too_close".
    otherwise       -> approved=True  "ok". Never raises.
    """
    if liq_px is None:
        return RiskDecision(approved=False, reason="liquidation_unknown")
    liq_distance = abs(entry_px - liq_px)
    stop_distance = abs(entry_px - stop_px)
    if liq_distance < liq_buffer_mult * stop_distance:
        return RiskDecision(approved=False, reason="liquidation_too_close")
    return RiskDecision(approved=True, reason="ok")


def check_funding_bias(
    funding_rate: float,   # 8h rate from the feature snapshot (events.py:57)
    hold_hours: float,
    entry_px: float,
    stop_px: float,
    size_units: float,
    notional_usd: float,
    funding_r_threshold: float = 0.20,
) -> FundingDecision:
    """ADVISORY: flag a funding headwind; never blocks the trade (S6.2).

    HL accrues hourly = funding_rate / 8.
    estimated_funding_cost_usd = |funding_rate| / 8 * hold_hours * notional_usd
    initial_r_usd              = |entry - stop| * size_units
    headwind when cost / initial_r_usd > funding_r_threshold. Never raises.
    """
    estimated_cost = abs(funding_rate) / 8.0 * hold_hours * notional_usd
    initial_r_usd = abs(entry_px - stop_px) * size_units
    headwind = initial_r_usd > 0 and estimated_cost / initial_r_usd > funding_r_threshold
    return FundingDecision(
        funding_headwind=headwind,
        estimated_funding_cost_usd=estimated_cost,
        initial_r_usd=initial_r_usd,
    )
