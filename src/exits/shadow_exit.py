"""Shadow-exit bookkeeper for the A/B exit experiment (hl-shadow-exit-ab-test.md).

Runs the pre-M0 legacy exit policy (single TP + MFE-breakeven + Chandelier trail)
as a pure, in-memory simulation alongside every live paper entry.  No Redis, no
agent imports — the executor feeds mark prices and receives ShadowOutcome when the
virtual position closes.

Control-arm policy (mirrors executor behavior before North Star M0):
  - single full-size TP at the plan's first rung;
  - MFE-breakeven at breakeven_at_r × r_distance with a 0.1·ATR(entry) buffer;
  - Chandelier trail (k_trail × live atr_1m off the favorable extreme) once
    TRAILING, tighten-only — same cycle the breakeven fires;
  - same initial stop; time_stop_sec is pinned to the pre-2026-07-30 horizon via
    ``shadow_time_stop_sec`` rather than inherited from live, which disabled its
    own time stop — a shared value would leave the experiment without a control;
  - trigger semantics: LONG hits SL at mark ≤ stop_px, TP at mark ≥ tp_px (fills
    AT trigger price, no slippage) — mirrored for SHORT.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from domain.types import Side
from exits.chandelier import chandelier_level

logger = logging.getLogger(__name__)


def _sign(side: Side) -> float:
    return 1.0 if side == Side.LONG else -1.0


@dataclass
class ShadowOutcome:
    """Closed counterfactual result — written to hl_trade_journal as variant='shadow_trail'."""

    trade_id: str
    symbol: str
    side: Side
    entry_px: float
    entry_ts_ms: int
    exit_px: float
    exit_ts_ms: int
    r_unit: float
    risk_pct: float
    capital_usd: float
    realized_R: float
    mae_R: float
    mfe_R: float
    exit_reason: str
    setup_id: str | None
    intervened: bool


@dataclass
class _ShadowState:
    symbol: str
    trade_id: str
    side: Side
    entry_px: float
    entry_ts_ms: int
    size: float
    stop_px: float
    tp_px: float
    r_distance: float
    atr_at_entry: float
    r_unit: float
    risk_pct: float
    capital_usd: float
    setup_id: str | None
    peak_mark_px: float = 0.0
    is_trailing: bool = False
    mae_px: float = 0.0
    mfe_px: float = 0.0
    intervened: bool = False


class ShadowBookkeeper:
    """Manages virtual control positions under the legacy (pre-M0) exit policy.

    Driven by HLExecutorAgent each cycle; never places orders or mutates live state.
    breakeven_at_r and k_trail are taken from the executor config so the control arm
    replicates the pre-M0 engine. time_stop_sec is supplied SEPARATELY (from
    ``shadow_time_stop_sec``, not the executor's own): live disabled its time stop on
    2026-07-30, and a control arm that inherits the change under test measures nothing.
    """

    def __init__(
        self,
        breakeven_at_r: float,
        k_trail: float,
        time_stop_sec: float,
    ) -> None:
        self._breakeven_at_r = breakeven_at_r
        self._k_trail = k_trail
        self._time_stop_sec = time_stop_sec
        self._positions: dict[str, _ShadowState] = {}

    # ── lifetime ──────────────────────────────────────────────────────────

    def open(
        self,
        symbol: str,
        trade_id: str,
        side: Side,
        entry_px: float,
        entry_ts_ms: int,
        size: float,
        stop_px: float,
        tp_px: float,
        r_distance: float,
        atr_at_entry: float,
        r_unit: float,
        risk_pct: float,
        capital_usd: float,
        setup_id: str | None,
    ) -> None:
        if symbol in self._positions:
            logger.warning(
                "ShadowBookkeeper.open: %s already has an open shadow — overwriting", symbol
            )
        self._positions[symbol] = _ShadowState(
            symbol=symbol,
            trade_id=trade_id,
            side=side,
            entry_px=entry_px,
            entry_ts_ms=entry_ts_ms,
            size=size,
            stop_px=stop_px,
            tp_px=tp_px,
            r_distance=r_distance,
            atr_at_entry=atr_at_entry,
            r_unit=r_unit,
            risk_pct=risk_pct,
            capital_usd=capital_usd,
            setup_id=setup_id,
            peak_mark_px=entry_px,
        )

    def feed(
        self,
        symbol: str,
        mark_px: float,
        atr_1m: float,
        now_sec: float,
    ) -> ShadowOutcome | None:
        """Advance the shadow one price tick; returns ShadowOutcome if it exits."""
        pos = self._positions.get(symbol)
        if pos is None:
            return None

        exit_ts_ms = int(now_sec * 1000)
        excursion = (mark_px - pos.entry_px) * _sign(pos.side)
        pos.mae_px = min(pos.mae_px, excursion)
        pos.mfe_px = max(pos.mfe_px, excursion)

        if pos.side == Side.LONG:
            pos.peak_mark_px = max(pos.peak_mark_px, mark_px)
        else:
            pos.peak_mark_px = min(pos.peak_mark_px, mark_px)

        if pos.side == Side.LONG and mark_px <= pos.stop_px:
            return self._close(symbol, pos, pos.stop_px, _stop_reason(pos), exit_ts_ms)
        if pos.side == Side.SHORT and mark_px >= pos.stop_px:
            return self._close(symbol, pos, pos.stop_px, _stop_reason(pos), exit_ts_ms)

        if pos.side == Side.LONG and mark_px >= pos.tp_px:
            return self._close(symbol, pos, pos.tp_px, "target_hit", exit_ts_ms)
        if pos.side == Side.SHORT and mark_px <= pos.tp_px:
            return self._close(symbol, pos, pos.tp_px, "target_hit", exit_ts_ms)

        if self._time_stop_sec > 0 and (now_sec - pos.entry_ts_ms / 1000.0) >= self._time_stop_sec:
            return self._close(symbol, pos, mark_px, "time_stop", exit_ts_ms)

        # Breakeven and Chandelier may fire in the same cycle (NOT elif).
        if not pos.is_trailing:
            self._maybe_move_breakeven(pos, mark_px)
        if pos.is_trailing and atr_1m > 0:
            self._maybe_advance_trail(pos, mark_px, atr_1m)

        return None

    def force_close(
        self,
        symbol: str,
        exit_px: float,
        exit_ts_ms: int,
        exit_reason: str,
    ) -> ShadowOutcome | None:
        """Force-close the shadow at the given price (non-policy exit applied to both arms)."""
        pos = self._positions.get(symbol)
        if pos is None:
            return None
        return self._close(symbol, pos, exit_px, exit_reason, exit_ts_ms)

    def mark_intervened(self, symbol: str) -> None:
        """Flag this shadow as 'intervened' — excluded from the primary paired metric."""
        pos = self._positions.get(symbol)
        if pos is not None:
            pos.intervened = True

    # ── queries ───────────────────────────────────────────────────────────

    def is_open(self, symbol: str) -> bool:
        return symbol in self._positions

    def open_symbols(self) -> list[str]:
        return list(self._positions.keys())

    # ── restart survival ──────────────────────────────────────────────────

    def get_all_state(self) -> dict:
        """Serialize all open shadows to a JSON-safe dict for Redis persistence."""
        return {
            sym: {
                "trade_id": pos.trade_id,
                "side": pos.side.value,
                "entry_px": pos.entry_px,
                "entry_ts_ms": pos.entry_ts_ms,
                "size": pos.size,
                "stop_px": pos.stop_px,
                "tp_px": pos.tp_px,
                "r_distance": pos.r_distance,
                "atr_at_entry": pos.atr_at_entry,
                "r_unit": pos.r_unit,
                "risk_pct": pos.risk_pct,
                "capital_usd": pos.capital_usd,
                "setup_id": pos.setup_id,
                "peak_mark_px": pos.peak_mark_px,
                "is_trailing": pos.is_trailing,
                "mae_px": pos.mae_px,
                "mfe_px": pos.mfe_px,
                "intervened": pos.intervened,
            }
            for sym, pos in self._positions.items()
        }

    def load_state(self, symbol: str, data: dict) -> None:
        """Rehydrate a single shadow position from serialized state."""
        try:
            self._positions[symbol] = _ShadowState(
                symbol=symbol,
                trade_id=data["trade_id"],
                side=Side(data["side"]),
                entry_px=float(data["entry_px"]),
                entry_ts_ms=int(data["entry_ts_ms"]),
                size=float(data["size"]),
                stop_px=float(data["stop_px"]),
                tp_px=float(data["tp_px"]),
                r_distance=float(data["r_distance"]),
                atr_at_entry=float(data["atr_at_entry"]),
                r_unit=float(data["r_unit"]),
                risk_pct=float(data["risk_pct"]),
                capital_usd=float(data["capital_usd"]),
                setup_id=data.get("setup_id"),
                peak_mark_px=float(data.get("peak_mark_px", data["entry_px"])),
                is_trailing=bool(data.get("is_trailing", False)),
                mae_px=float(data.get("mae_px", 0.0)),
                mfe_px=float(data.get("mfe_px", 0.0)),
                intervened=bool(data.get("intervened", False)),
            )
        except (KeyError, ValueError, TypeError) as exc:
            logger.error(
                "ShadowBookkeeper.load_state: failed to rehydrate %s — %s", symbol, exc
            )

    # ── internal ──────────────────────────────────────────────────────────

    def _maybe_move_breakeven(self, pos: _ShadowState, mark_px: float) -> None:
        """Move stop to breakeven + 0.1·ATR(entry) once MFE reaches breakeven_at_r."""
        be_threshold = pos.entry_px + self._breakeven_at_r * pos.r_distance * _sign(pos.side)
        triggered = (
            (pos.side == Side.LONG and mark_px >= be_threshold)
            or (pos.side == Side.SHORT and mark_px <= be_threshold)
        )
        if not triggered:
            return
        be_stop = _breakeven_stop_px(pos)
        if pos.side == Side.LONG and be_stop > pos.stop_px:
            pos.stop_px = be_stop
        elif pos.side == Side.SHORT and be_stop < pos.stop_px:
            pos.stop_px = be_stop
        pos.is_trailing = True

    def _maybe_advance_trail(self, pos: _ShadowState, mark_px: float, atr_1m: float) -> None:
        """Advance Chandelier trail off peak, tighten-only."""
        level = chandelier_level(pos.peak_mark_px, atr_1m, k=self._k_trail, side=pos.side.value)
        if pos.side == Side.LONG and level > pos.stop_px:
            pos.stop_px = level
        elif pos.side == Side.SHORT and level < pos.stop_px:
            pos.stop_px = level

    def _close(
        self,
        symbol: str,
        pos: _ShadowState,
        exit_px: float,
        exit_reason: str,
        exit_ts_ms: int,
    ) -> ShadowOutcome:
        del self._positions[symbol]
        r_unit = pos.r_unit
        realized_R = ((exit_px - pos.entry_px) * _sign(pos.side) / r_unit) if r_unit else 0.0
        mae_R = min(pos.mae_px / r_unit, 0.0) if r_unit else 0.0
        mfe_R = max(pos.mfe_px / r_unit, 0.0) if r_unit else 0.0
        return ShadowOutcome(
            trade_id=pos.trade_id,
            symbol=symbol,
            side=pos.side,
            entry_px=pos.entry_px,
            entry_ts_ms=pos.entry_ts_ms,
            exit_px=exit_px,
            exit_ts_ms=exit_ts_ms,
            r_unit=r_unit,
            risk_pct=pos.risk_pct,
            capital_usd=pos.capital_usd,
            realized_R=realized_R,
            mae_R=mae_R,
            mfe_R=mfe_R,
            exit_reason=exit_reason,
            setup_id=pos.setup_id,
            intervened=pos.intervened,
        )


def _breakeven_stop_px(pos: _ShadowState) -> float:
    buffer = 0.1 * pos.atr_at_entry
    return pos.entry_px + buffer if pos.side == Side.LONG else pos.entry_px - buffer


def _stop_reason(pos: _ShadowState) -> str:
    return "breakeven_stop" if pos.is_trailing else "stop_hit"
