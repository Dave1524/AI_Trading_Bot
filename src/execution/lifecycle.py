"""Trade-lifecycle state machine for the HL exit engine (SPEC-009 S1).

Pure: NO Redis, NO ``contracts`` imports, NO agent coupling. ``HLExecutorAgent``
drives the transitions on each cycle; this module only defines the canonical
states (SPEC-009 S1), the per-trade record, and the guarded transition helper.

Failure-safe axiom (SPEC-009 S1, S9): any unrecoverable failure at or after
``FILLED`` transitions to a flatten and then ``FULL_EXIT`` — there is no
"stuck in ACTIVE without a stop" terminal state. ``is_terminal`` lets the
executor recognise a trade it must stop managing.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from domain.types import Side  # Side.LONG / Side.SHORT only — never BUY/SELL


class TradeLifecycle(Enum):
    """Canonical execution states (SPEC-009 S1). Order mirrors the flow diagram."""

    SIGNAL = "SIGNAL"
    PRE_TRADE_VALIDATION = "PRE_TRADE_VALIDATION"
    SIZE = "SIZE"
    STOP = "STOP"
    TARGET = "TARGET"
    ENTRY_SUBMITTED = "ENTRY_SUBMITTED"
    FILLED = "FILLED"
    STOP_VERIFIED = "STOP_VERIFIED"
    TARGET_VERIFIED = "TARGET_VERIFIED"
    ACTIVE = "ACTIVE"
    TRAILING = "TRAILING"
    PARTIAL_EXIT = "PARTIAL_EXIT"
    FULL_EXIT = "FULL_EXIT"
    POST_TRADE = "POST_TRADE"


# Terminal states: a trade in one of these is no longer actively managed.
_TERMINAL_STATES = frozenset({TradeLifecycle.FULL_EXIT, TradeLifecycle.POST_TRADE})


@dataclass
class ActiveTrade:
    """Per-trade lifecycle record. Pure data — the executor owns the side effects.

    ``stop_loss_px`` is a real price level (from ``PreTradeContext.stop_loss`` or the
    ATR proxy). ``r_distance = |entry_px - stop_loss_px|`` is the R unit for
    breakeven / R-multiple math. ``stop_order_id`` / ``tp_order_id`` carry the
    exchange (or paper) acks once the protective orders are placed.
    """

    trade_id: str
    symbol: str
    side: Side
    size: float
    entry_px: float
    stop_loss_px: float
    target_px: float = 0.0
    stop_order_id: str | None = None
    tp_order_id: str | None = None
    filled_ts: float = 0.0
    stop_verified_ts: float | None = None
    lifecycle: TradeLifecycle = TradeLifecycle.FILLED
    atr_at_entry: float = 0.0
    r_distance: float = 0.0


class LifecycleManager:
    """Guarded transition helper for the trade lifecycle (SPEC-009 S1).

    ``transition`` records the new state in place. A terminal state is sticky:
    once a trade reaches ``FULL_EXIT`` / ``POST_TRADE`` it can only advance to
    another terminal state, never back into an active state (failure-safe — a
    closed trade must never silently re-enter management).
    """

    def transition(self, trade: ActiveTrade, new_state: TradeLifecycle) -> ActiveTrade:
        if self.is_terminal(trade.lifecycle) and not self.is_terminal(new_state):
            return trade
        trade.lifecycle = new_state
        return trade

    def is_terminal(self, state: TradeLifecycle) -> bool:
        return state in _TERMINAL_STATES
