"""In-process MAE/MFE + R-multiple sampler for HL trades (SPEC-009 S2, S7).

Captures Maximum Adverse Excursion (MAE), Maximum Favorable Excursion (MFE) and
realized R-multiple for every trade by sampling the mark price against entry while
the position is open, then emitting an immutable `ClosedTrade` at close. The caller
persists that record (see `storage.journal_repo`); this module touches no Redis and
no database so it stays a pure unit.

R-unit (SPEC-009 S2): the caller passes the ACTUAL entry-to-stop distance
(`abs(entry_px - stop_px)`, the executor's `r_distance`) so a stop_hit realizes
-1R. `entry_px * risk_pct` remains only as the fallback when no stop exists.
Cutover 2026-06-12: rows written before this date used the approximation (1% of
price vs the real ~0.1% stops) and are ~10x understated — do not mix them with
post-cutover rows in R aggregates. MAE/MFE are tracked as sign-adjusted
excursions from entry so that `mae_R <= 0` (adverse) and `mfe_R >= 0`
(favorable) regardless of side.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from domain.types import Side

logger = logging.getLogger(__name__)


@dataclass
class JournalEntry:
    """Live state for one open trade.

    `mae_px` / `mfe_px` are excursions from entry (price deltas, sign-adjusted by
    side), initialized to 0.0 at open — or to the pre-restart extremes when a
    rehydrated trade is reopened with a seed (M0.3) — and updated by
    `TradeJournal.sample`. They are NOT absolute prices: for a LONG, a mark above
    entry is favorable; for a SHORT, below entry is favorable. SPEC-009 S2.
    """

    trade_id: str
    symbol: str
    side: Side
    entry_px: float
    entry_ts_ms: int
    capital_usd: float
    risk_pct: float
    r_unit: float
    setup_id: str | None = None
    mae_px: float = 0.0
    mfe_px: float = 0.0
    sample_count: int = 0

    @property
    def mae_R(self) -> float:
        """MAE in R-multiples; always <= 0. SPEC-009 S2."""
        if self.r_unit == 0:
            return 0.0
        return min(self.mae_px / self.r_unit, 0.0)

    @property
    def mfe_R(self) -> float:
        """MFE in R-multiples; always >= 0. SPEC-009 S2."""
        if self.r_unit == 0:
            return 0.0
        return max(self.mfe_px / self.r_unit, 0.0)


@dataclass
class ClosedTrade:
    """Immutable record written to hl_trade_journal at close. SPEC-009 S2, S7."""

    trade_id: str
    symbol: str
    side: str
    entry_px: float
    exit_px: float
    entry_ts_ms: int
    exit_ts_ms: int
    time_in_trade_sec: float
    capital_usd: float
    risk_pct: float
    r_unit: float
    realized_R: float
    mae_R: float
    mfe_R: float
    exit_reason: str
    regime: str | None
    setup_id: str | None
    variant: str = "live"       # "live" | "shadow_trail"
    n_exits: int = 1            # tranche fills + final close (shadow always 1)
    intervened: bool = False    # operator override poisoned this pair
    # Backtest-only at first: net PnL divided by actual initial dollar risk.
    # ``realized_R`` deliberately remains the gross price excursion used by the
    # live journal and MAE/MFE analysis.
    net_realized_R: float | None = None
    # Replay-only provenance. Live/shadow journal rows deliberately leave this
    # unset; promotion may only consume a concrete backtest run.
    run_id: str | None = None
    # Dollar-space ancestor of ``net_realized_R`` — the un-normalized ``net``
    # already computed at close, written directly (never re-derived from the ratio,
    # which blows up when ``r_distance <= 0``). The backtest harness sets it from
    # complete dollar accounting; A2 (Net-Edge Reset) also populates it for LIVE
    # paper closes from ``_paper_close_accounting`` (fee + slippage + funding).
    # Do not confuse with ``hl_fills.net_pnl_usd`` (live fills, a different table).
    net_pnl_usd: float | None = None
    # A2 (Net-Edge Reset story 252): whole-trade estimated fee and funding in USD,
    # and the provenance of the net accounting ("estimated" for paper closes and
    # the historical backfill; "exchange" once real fills land). Backtest and
    # shadow rows leave these NULL — only the live paper close path fills them.
    fee_usd: float | None = None
    funding_usd: float | None = None
    accounting_source: str | None = None


def _excursion(side: Side, entry_px: float, mark_px: float) -> float:
    """Signed move in favor of the position (positive = favorable, negative = adverse)."""
    if side == Side.LONG:
        return mark_px - entry_px
    return entry_px - mark_px


class TradeJournal:
    """In-process MAE/MFE sampler. Single-threaded per symbol (executor guarantee),
    so no locking is required. SPEC-009 S2.

    Usage:
        journal = TradeJournal(risk_pct=0.01)
        journal.open("t1", "BTC", Side.LONG, entry_px=50000, entry_ts_ms=ms, capital_usd=10000)
        journal.sample("t1", mark_px=49000)   # called every executor cycle
        closed = journal.close("t1", exit_px=51000, exit_ts_ms=ms, exit_reason="reversal_signal")
    """

    def __init__(self, risk_pct: float = 0.01) -> None:
        self._risk_pct = risk_pct
        self._open: dict[str, JournalEntry] = {}

    def open(
        self,
        trade_id: str,
        symbol: str,
        side: Side,
        entry_px: float,
        entry_ts_ms: int,
        capital_usd: float,
        risk_pct: float | None = None,
        r_unit: float | None = None,
        setup_id: str | None = None,
        mae_px: float = 0.0,
        mfe_px: float = 0.0,
        sample_count: int = 0,
    ) -> JournalEntry:
        """Start tracking a trade. ``r_unit`` is the actual entry-to-stop distance
        (the executor's ``r_distance``); when absent or non-positive it degrades to
        the legacy ``entry_px * risk_pct`` approximation. ``mae_px``/``mfe_px``/
        ``sample_count`` seed the excursion state when a restarted executor
        rehydrates an already-open trade (M0.3) — clamped so the MAE stays
        adverse-or-zero and the MFE favorable-or-zero regardless of what the seed
        claims."""
        risk = self._risk_pct if risk_pct is None else risk_pct
        if r_unit is None or r_unit <= 0:
            r_unit = entry_px * risk
        if r_unit == 0:
            logger.warning(
                "TradeJournal.open: r_unit=0 (entry_px=%s risk_pct=%s) for %s — R values will be 0",
                entry_px,
                risk,
                trade_id,
            )
        entry = JournalEntry(
            trade_id=trade_id,
            symbol=symbol,
            side=side,
            entry_px=entry_px,
            entry_ts_ms=entry_ts_ms,
            capital_usd=capital_usd,
            risk_pct=risk,
            r_unit=r_unit,
            setup_id=setup_id,
            mae_px=min(mae_px, 0.0),
            mfe_px=max(mfe_px, 0.0),
            sample_count=max(sample_count, 0),
        )
        self._open[trade_id] = entry
        return entry

    def sample(self, trade_id: str, mark_px: float | None) -> None:
        """Update MAE/MFE in place. No-op if trade_id unknown or mark_px invalid."""
        if mark_px is None or mark_px <= 0:
            return
        entry = self._open.get(trade_id)
        if entry is None:
            return
        excursion = _excursion(entry.side, entry.entry_px, mark_px)
        entry.mae_px = min(entry.mae_px, excursion)
        entry.mfe_px = max(entry.mfe_px, excursion)
        entry.sample_count += 1

    def close(
        self,
        trade_id: str,
        exit_px: float,
        exit_ts_ms: int,
        exit_reason: str,
        regime: str | None = None,
    ) -> ClosedTrade:
        """Remove from the open set and compute the realized record.

        Raises ValueError if trade_id is not open.
        """
        entry = self._open.pop(trade_id, None)
        if entry is None:
            raise ValueError(f"TradeJournal.close: trade_id {trade_id!r} is not open")
        return ClosedTrade(
            trade_id=entry.trade_id,
            symbol=entry.symbol,
            side=entry.side.value,
            entry_px=entry.entry_px,
            exit_px=exit_px,
            entry_ts_ms=entry.entry_ts_ms,
            exit_ts_ms=exit_ts_ms,
            time_in_trade_sec=(exit_ts_ms - entry.entry_ts_ms) / 1000.0,
            capital_usd=entry.capital_usd,
            risk_pct=entry.risk_pct,
            r_unit=entry.r_unit,
            realized_R=self._realized_R(entry, exit_px),
            mae_R=entry.mae_R,
            mfe_R=entry.mfe_R,
            exit_reason=exit_reason,
            regime=regime,
            setup_id=entry.setup_id,
        )

    def open_trade_ids(self) -> list[str]:
        return list(self._open.keys())

    def is_open(self, trade_id: str) -> bool:
        return trade_id in self._open

    def peek(self, trade_id: str) -> JournalEntry | None:
        """Read-only view of a live open entry (raw ``mae_px``/``mfe_px`` + R props).

        Returns None for an unknown or already-closed trade so callers (the
        executor's per-cycle publish) stay fail-safe. SPEC-009 S2.
        """
        return self._open.get(trade_id)

    @staticmethod
    def _realized_R(entry: JournalEntry, exit_px: float) -> float:
        """(exit - entry) / r_unit, sign-adjusted by side. SPEC-009 S2 (gross)."""
        if entry.r_unit == 0:
            return 0.0
        return _excursion(entry.side, entry.entry_px, exit_px) / entry.r_unit
