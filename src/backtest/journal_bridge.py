"""ClosedTrade builder + writer for backtest trades (the ``variant`` seam).

Backtest trades land in the SAME ``hl_trade_journal`` table as live/shadow rows,
tagged with a ``variant`` (``bt_yahoo`` here, ``bt_archive`` in Phase 2). The
UNIQUE ``(trade_id, variant)`` key keeps them isolated — the live analysis stack
(scorecard / expectancy / EOD) filters ``variant='live'`` so backtest rows never
leak in, while backtest reporting passes the bt variant explicitly.

R accounting (SPEC-009 S2, mirrored): ``r_unit = abs(entry_px - stop_px)`` (the
initial protective-stop distance, so a stop_hit realises -1R); ``realized_R`` is
the side-adjusted gross move in R; ``mae_R``/``mfe_R`` are the side-adjusted
intrabar excursions (from the bar high/low path) in R, clamped adverse-≤0 /
favorable-≥0.
"""

from __future__ import annotations

from exits.trade_journal import ClosedTrade
from domain.types import Side
from storage import journal_repo
from storage.database import DatabaseManager

DEFAULT_BACKTEST_VARIANT = "bt_yahoo"


def build_closed_trade(
    *,
    trade_id: str,
    symbol: str,
    side: Side,
    entry_px: float,
    exit_px: float,
    stop_px: float,
    entry_ts_ms: int,
    exit_ts_ms: int,
    capital_usd: float,
    risk_pct: float,
    mae_px: float,
    mfe_px: float,
    exit_reason: str,
    regime: str | None,
    setup_id: str | None,
    variant: str = DEFAULT_BACKTEST_VARIANT,
    n_exits: int = 1,
    net_realized_R: float | None = None,
    run_id: str | None = None,
    net_pnl_usd: float | None = None,
) -> ClosedTrade:
    """Assemble an immutable ``ClosedTrade`` with correct R accounting.

    ``mae_px`` is the most-adverse signed excursion from entry (≤ 0) and
    ``mfe_px`` the most-favorable (≥ 0), as accumulated over the trade's bar
    high/low path. ``net_pnl_usd`` is the dollar-space ancestor of
    ``net_realized_R`` (HL PR-25 slice 2) — passed through verbatim, never
    derived here (the caller already computed the true blended-trade net).
    """
    r_unit = abs(entry_px - stop_px)
    realized = _excursion(side, entry_px, exit_px)
    return ClosedTrade(
        trade_id=trade_id,
        symbol=symbol,
        side=side.value,
        entry_px=entry_px,
        exit_px=exit_px,
        entry_ts_ms=entry_ts_ms,
        exit_ts_ms=exit_ts_ms,
        time_in_trade_sec=(exit_ts_ms - entry_ts_ms) / 1000.0,
        capital_usd=capital_usd,
        risk_pct=risk_pct,
        r_unit=r_unit,
        realized_R=_in_r(realized, r_unit),
        mae_R=min(_in_r(mae_px, r_unit), 0.0),
        mfe_R=max(_in_r(mfe_px, r_unit), 0.0),
        exit_reason=exit_reason,
        regime=regime,
        setup_id=setup_id,
        variant=variant,
        n_exits=n_exits,
        net_realized_R=net_realized_R,
        run_id=run_id,
        net_pnl_usd=net_pnl_usd,
    )


def record_backtest_trade(db: DatabaseManager, trade: ClosedTrade) -> None:
    """Persist one backtest ``ClosedTrade`` (INSERT OR IGNORE) and commit."""
    journal_repo.insert_journal_entry(db, trade)
    db.commit()


def _excursion(side: Side, entry_px: float, mark_px: float) -> float:
    """Signed move in favor of the position (positive = favorable)."""
    if side == Side.LONG:
        return mark_px - entry_px
    return entry_px - mark_px


def _in_r(price_delta: float, r_unit: float) -> float:
    return price_delta / r_unit if r_unit > 0 else 0.0
