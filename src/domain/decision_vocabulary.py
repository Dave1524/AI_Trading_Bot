"""Canonical decision vocabulary — typed event kinds + reason codes.

Agents emit decision *strings* (exit reasons, reject reasons, suppression reasons)
with no shared vocabulary, so the terminal cannot render *why* anything happened.
This module is that vocabulary: a typed ``EventKind`` / ``ReasonCode`` registry plus
a ``REASONS`` table mapping every code to its display metadata (kind, level, title).

Pure — no Redis, no I/O. Per the HL track boundary it must never import ``contracts``
(``contracts.enums.ExitReasonCode`` is Polymarket's). ``level`` is derived from
``REASONS`` only; call sites never hand-set it.
"""

from __future__ import annotations

from enum import Enum
from typing import NamedTuple


class EventKind(str, Enum):
    """What kind of decision an event records."""

    SIGNAL = "signal"
    ENTRY = "entry"
    EXIT = "exit"
    PROTECT = "protect"
    REJECT = "reject"
    SUPPRESS = "suppress"
    ORDER = "order"
    SYSTEM = "system"


class EventLevel(str, Enum):
    """Display severity — derived from the reason table, never set by call sites."""

    INFO = "info"
    SUCCESS = "success"
    WARN = "warn"
    ERROR = "error"


class ReasonCode(str, Enum):
    """Canonical ``domain.code`` reason identifiers shared by emitters and the UI."""

    # signal / entry
    SIGNAL_GENERATED = "signal.generated"
    ENTRY_SIGNAL_FILL = "entry.signal_fill"
    # exit — emitted today (faithful to executor exit_reason strings)
    EXIT_TARGET_HIT = "exit.target_hit"
    EXIT_STOP_HIT = "exit.stop_hit"
    EXIT_BREAKEVEN_STOP = "exit.breakeven_stop"
    EXIT_TIME_STOP = "exit.time_stop"
    EXIT_REVERSAL = "exit.reversal"
    EXIT_FLATTEN = "exit.flatten"
    # exit — reserved (emitters arrive in later slices; a trail exit is stored
    # AS breakeven_stop today, and manual arrives with the Phase-3 intent path)
    EXIT_TRAIL_STOP = "exit.trail_stop"
    EXIT_MANUAL = "exit.manual"
    EXIT_INVALIDATION = "exit.invalidation"
    # reject — Slice 2 risk-feedback projection (agent- + gate-level reasons)
    REJECT_DAILY_LOSS = "reject.daily_loss"
    REJECT_POSITION_SIZE = "reject.position_size"
    REJECT_POSITION_SIZE_ANOMALY = "reject.position_size_anomaly"
    REJECT_EXPOSURE = "reject.exposure"
    REJECT_PRE_TRADE_BLOCK = "reject.pre_trade_block"
    REJECT_STALE_SIGNAL = "reject.stale_signal"
    REJECT_EXECUTOR_PAUSED = "reject.executor_paused"
    REJECT_LIQUIDATION_TOO_CLOSE = "reject.liquidation_too_close"
    REJECT_LIQUIDATION_UNKNOWN = "reject.liquidation_unknown"
    REJECT_PORTFOLIO_HEAT = "reject.portfolio_heat_exceeded"
    REJECT_SECTOR_HEAT = "reject.sector_heat_exceeded"
    REJECT_FEATURES_UNAVAILABLE = "reject.features_unavailable"
    REJECT_GATE_ERROR = "reject.gate_error"
    # suppress — Slice 3 churn / no-trade-zone / regime vetoes
    SUPPRESS_CHURN = "suppress.churn"
    SUPPRESS_NO_TRADE_ZONE = "suppress.no_trade_zone"
    SUPPRESS_VOLATILE_REGIME = "suppress.volatile_regime"
    # protect — Slice 3 executor protective actions
    PROTECT_STOP_PLACED = "protect.stop_placed"
    PROTECT_BREAKEVEN_MOVED = "protect.breakeven_moved"
    PROTECT_TRAIL_ADVANCED = "protect.trail_advanced"
    # system
    SYSTEM_HALT = "system.halt"
    SYSTEM_KILL_SWITCH = "system.kill_switch"
    SYSTEM_CIRCUIT_BREAKER = "system.circuit_breaker"


class ReasonMeta(NamedTuple):
    """Display metadata for a reason code."""

    kind: EventKind
    level: EventLevel
    title: str


REASONS: dict[ReasonCode, ReasonMeta] = {
    ReasonCode.SIGNAL_GENERATED: ReasonMeta(EventKind.SIGNAL, EventLevel.INFO, "signal"),
    ReasonCode.ENTRY_SIGNAL_FILL: ReasonMeta(EventKind.ENTRY, EventLevel.SUCCESS, "entry"),
    ReasonCode.EXIT_TARGET_HIT: ReasonMeta(EventKind.EXIT, EventLevel.SUCCESS, "take-profit"),
    ReasonCode.EXIT_STOP_HIT: ReasonMeta(EventKind.EXIT, EventLevel.WARN, "stop-out"),
    ReasonCode.EXIT_BREAKEVEN_STOP: ReasonMeta(EventKind.EXIT, EventLevel.INFO, "breakeven stop"),
    ReasonCode.EXIT_TIME_STOP: ReasonMeta(EventKind.EXIT, EventLevel.INFO, "time stop"),
    ReasonCode.EXIT_REVERSAL: ReasonMeta(EventKind.EXIT, EventLevel.INFO, "reversal exit"),
    ReasonCode.EXIT_FLATTEN: ReasonMeta(EventKind.EXIT, EventLevel.ERROR, "flatten"),
    ReasonCode.EXIT_TRAIL_STOP: ReasonMeta(EventKind.EXIT, EventLevel.WARN, "trailing stop"),
    ReasonCode.EXIT_MANUAL: ReasonMeta(EventKind.EXIT, EventLevel.INFO, "manual close"),
    ReasonCode.EXIT_INVALIDATION: ReasonMeta(EventKind.EXIT, EventLevel.WARN, "invalidation"),
    ReasonCode.REJECT_DAILY_LOSS: ReasonMeta(EventKind.REJECT, EventLevel.WARN, "daily loss cap"),
    ReasonCode.REJECT_POSITION_SIZE: ReasonMeta(EventKind.REJECT, EventLevel.WARN, "position size"),
    ReasonCode.REJECT_POSITION_SIZE_ANOMALY: ReasonMeta(EventKind.REJECT, EventLevel.WARN, "position size anomaly"),
    ReasonCode.REJECT_EXPOSURE: ReasonMeta(EventKind.REJECT, EventLevel.WARN, "exposure cap"),
    ReasonCode.REJECT_PRE_TRADE_BLOCK: ReasonMeta(EventKind.REJECT, EventLevel.WARN, "pre-trade block"),
    ReasonCode.REJECT_STALE_SIGNAL: ReasonMeta(EventKind.REJECT, EventLevel.INFO, "stale signal"),
    ReasonCode.REJECT_EXECUTOR_PAUSED: ReasonMeta(EventKind.REJECT, EventLevel.INFO, "executor paused"),
    ReasonCode.REJECT_LIQUIDATION_TOO_CLOSE: ReasonMeta(EventKind.REJECT, EventLevel.WARN, "liquidation too close"),
    ReasonCode.REJECT_LIQUIDATION_UNKNOWN: ReasonMeta(EventKind.REJECT, EventLevel.WARN, "liquidation unknown"),
    ReasonCode.REJECT_PORTFOLIO_HEAT: ReasonMeta(EventKind.REJECT, EventLevel.WARN, "portfolio heat"),
    ReasonCode.REJECT_SECTOR_HEAT: ReasonMeta(EventKind.REJECT, EventLevel.WARN, "sector heat"),
    ReasonCode.REJECT_FEATURES_UNAVAILABLE: ReasonMeta(EventKind.REJECT, EventLevel.WARN, "features unavailable"),
    ReasonCode.REJECT_GATE_ERROR: ReasonMeta(EventKind.REJECT, EventLevel.ERROR, "gate error"),
    ReasonCode.SUPPRESS_CHURN: ReasonMeta(EventKind.SUPPRESS, EventLevel.INFO, "churn suppressed"),
    ReasonCode.SUPPRESS_NO_TRADE_ZONE: ReasonMeta(EventKind.SUPPRESS, EventLevel.INFO, "no-trade zone"),
    ReasonCode.SUPPRESS_VOLATILE_REGIME: ReasonMeta(EventKind.SUPPRESS, EventLevel.INFO, "volatile regime"),
    ReasonCode.PROTECT_STOP_PLACED: ReasonMeta(EventKind.PROTECT, EventLevel.INFO, "stop placed"),
    ReasonCode.PROTECT_BREAKEVEN_MOVED: ReasonMeta(EventKind.PROTECT, EventLevel.INFO, "breakeven moved"),
    ReasonCode.PROTECT_TRAIL_ADVANCED: ReasonMeta(EventKind.PROTECT, EventLevel.INFO, "trail advanced"),
    ReasonCode.SYSTEM_HALT: ReasonMeta(EventKind.SYSTEM, EventLevel.ERROR, "system halt"),
    ReasonCode.SYSTEM_KILL_SWITCH: ReasonMeta(EventKind.SYSTEM, EventLevel.ERROR, "kill switch"),
    ReasonCode.SYSTEM_CIRCUIT_BREAKER: ReasonMeta(EventKind.SYSTEM, EventLevel.ERROR, "circuit breaker"),
}


_EXIT_REASON_TO_CODE: dict[str, ReasonCode] = {
    "stop_hit": ReasonCode.EXIT_STOP_HIT,
    "breakeven_stop": ReasonCode.EXIT_BREAKEVEN_STOP,
    "target_hit": ReasonCode.EXIT_TARGET_HIT,
    "time_stop": ReasonCode.EXIT_TIME_STOP,
    "reversal_signal": ReasonCode.EXIT_REVERSAL,
    "flatten": ReasonCode.EXIT_FLATTEN,
    "manual_close": ReasonCode.EXIT_MANUAL,
}


def reason_code_for_exit(exit_reason: str) -> ReasonCode | None:
    """Map an executor ``exit_reason`` string to its canonical code (None if unknown)."""
    return _EXIT_REASON_TO_CODE.get(exit_reason)
