"""Error hierarchy for HL execution layer.

Classification:
  HLError        — base for all HL execution errors
  RetryableError — transient; OMS may retry (e.g. network timeout)
  RejectError    — deterministic reject; do not retry (e.g. min notional, oracle distance)
  RiskStopError  — risk circuit breaker triggered; halt trading
"""
from __future__ import annotations


class HLError(Exception):
    """Base class for all Hyperliquid execution errors."""


class RetryableError(HLError):
    """Transient error that the OMS may safely retry."""


class RejectError(HLError):
    """Deterministic order reject — do not retry.

    Parameters
    ----------
    reason:
        Machine-readable reject code, e.g. ``"min_notional"``,
        ``"oracle_distance"``, ``"tick_lot"``.
    """

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class RiskStopError(HLError):
    """Risk circuit breaker triggered — halt all trading."""
