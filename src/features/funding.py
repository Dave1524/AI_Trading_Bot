"""The ONE owner of funding accrual: sign, constants, and span arithmetic (B2).

Funding was one concept with two independent implementations whose math
disagreed — live priced the whole hold once at close from a terminal spot rate,
the harness accrued per bar — plus a ``_FUNDING_INTERVAL_HOURS`` constant
redeclared in three modules while ``config/schema.py`` said something else.
Live (``HLExecutorAgent``), the backtest harness (``pipeline_backtester``) and
the carry strategy's cost arithmetic all resolve here now; no second funding
arithmetic exists anywhere. Pure and agent-free by contract — the harness may
not import from ``src/agents/``.

The two constants are DIFFERENT quantities the old copies conflated:

- ``FUNDING_RATE_PERIOD_HOURS`` (8.0) — the period the snapshot
  ``funding_rate`` is quoted over: HL quotes a standard per-8h rate
  (``domain/events.py``, SPEC-009 S5.1).
- ``FUNDING_ACCRUAL_INTERVAL_HOURS`` (1.0) — the cadence HL actually charges
  at: hourly, each hour paying 1/8 of the 8h-quoted rate ("hourly accrual =
  8h rate / 8"). ``config/schema.py``'s ``funding_interval_hours`` is THIS
  quantity, which is why it reads 1.0 and never 8.0.

Continuous pro-ration over an elapsed span therefore divides the rate by the
RATE PERIOD; the accrual cadence only matters to a consumer that anchors on
discrete hourly funding events (none does today — see B2's deferral note).
"""

from __future__ import annotations

from domain.types import Side

FUNDING_RATE_PERIOD_HOURS = 8.0
FUNDING_ACCRUAL_INTERVAL_HOURS = 1.0

_SECONDS_PER_HOUR = 3600.0
_LONG_ALIASES = frozenset({"LONG", "BUY"})
_SHORT_ALIASES = frozenset({"SHORT", "SELL"})


def funding_side_sign(side: Side | str) -> float:
    """The position's sign on a positive funding rate: LONG/BUY pays (-1.0),
    SHORT/SELL collects (+1.0); the rate's own sign flips it automatically in
    :func:`accrue_funding_usd`. An unrecognized side raises — silently guessing
    a side's funding direction is an accounting error, not a fallback."""
    raw = side.value if isinstance(side, Side) else str(side)
    upper = raw.upper()
    if upper in _LONG_ALIASES:
        return -1.0
    if upper in _SHORT_ALIASES:
        return 1.0
    raise ValueError(f"unknown side {side!r} for funding sign")


def accrue_funding_usd(
    *,
    side: Side | str,
    notional_usd: float,
    funding_rate: object,
    elapsed_seconds: float,
) -> float:
    """Signed funding P&L for holding ``notional_usd`` over ``elapsed_seconds``.

    ``funding_rate`` is the per-``FUNDING_RATE_PERIOD_HOURS`` HL rate (e.g.
    0.0001 = 0.01% per 8h). Positive result = a credit collected, negative = a
    cost paid. Fail-safe: an unknown/zero/malformed rate, a non-positive span
    or a non-positive notional accrues exactly 0.0 — never a raise into a
    trading or replay cycle.
    """
    try:
        rate = float(funding_rate)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return 0.0
    if rate == 0.0 or elapsed_seconds <= 0 or notional_usd <= 0:
        return 0.0
    elapsed_hours = elapsed_seconds / _SECONDS_PER_HOUR
    rate_per_hour = rate / FUNDING_RATE_PERIOD_HOURS
    return funding_side_sign(side) * notional_usd * rate_per_hour * elapsed_hours
