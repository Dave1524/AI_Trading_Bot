"""The completed-run metrics VALUE — deliberately import-free of storage.

Split out of ``backtest.run_metrics`` (HL PR-25 slice 3) so the §5 promotion gate
can demand this type at its boundary WITHOUT inheriting a DB dependency.
``run_metrics`` itself imports ``sqlite3`` / ``storage.database``; ``promotion_gate``
advertises itself as pure computation that never touches DB handles, and importing
the service module would have quietly made that false at import time.

This module must stay a leaf: standard library only, no ``storage``, no ``research``.
``run_metrics`` re-exports :class:`BacktestRunMetrics`, so existing importers of
``backtest.run_metrics.BacktestRunMetrics`` are unaffected.
"""

from __future__ import annotations

from dataclasses import dataclass

__all__ = ["BacktestRunMetrics"]


@dataclass(frozen=True)
class BacktestRunMetrics:
    """One completed run's metrics, read back from its manifest + journal rows.

    ``net_r`` is THE promotion series (net_realized_R, canonical chronological
    order — ``exit_ts_ms ASC, id ASC``, B2). ``gross_r`` is the SAME order's
    ``realized_R`` column — observational only, never eligible for promotion
    (framing correction #1: it is the one truly-gross field in this codebase).
    ``net_pnl_usd`` is the dollar-space Σ of the same rows' ``net_pnl_usd``
    column (0.0 for a legit zero-trade run, B5). ``capital_usd`` /
    ``final_equity_usd`` are None iff ``n_trades == 0`` — there is deliberately
    no division anywhere in this service (B5).

    ``execution_model_version`` + ``assumption_flags`` are the P7 pair (HL PR-25
    slice 4). The version is a promotion PRECONDITION — the gate refuses anything
    outside ``ACCEPTED_EXECUTION_MODEL_VERSIONS``. The flags
    (``adverse_stop_gaps``, ``same_bar_ambiguities``) are REPORTED, never acted
    on: P7 forbids silently discarding or "correcting" an affected trade, so they
    annotate a run rather than filter it.

    ``bar_interval`` / ``observed_bar_ms`` / ``mean_bars_held`` are the PR-28
    annualization trio, and they are three fields rather than one on purpose.
    ``bar_interval`` is the cadence the run DECLARED (read off the manifest's
    config, never re-typed by a caller); ``observed_bar_ms`` is what its event
    stream actually did; ``mean_bars_held`` is the realized holding period
    derived from journal timestamps against that observed spacing. Before PR-28
    the gate took the first as an operator argument and invented the third, and
    both feed DSR's annualization — understating cadence LOWERS the hurdle, so
    the errors ran in the promotion-easier direction. ``mean_bars_held`` is None
    iff ``n_trades == 0``; ``observed_bar_ms`` is None for a run of fewer than
    two bars.

    Every field is required. That is load-bearing, not pedantry: constructing one
    of these by hand is an explicit claim about which run the series came from,
    so an ad hoc series can no longer reach the promotion gate by accident — only
    by a caller writing down a provenance it does not have (HL PR-25 slice 3).
    """

    run_id: str
    variant: str
    strategy_id: str
    code_revision: str
    provenance_clean: bool
    execution_model_version: str
    config_sha256: str
    assumption_flags: dict[str, int]
    n_trades: int
    net_r: tuple[float, ...]
    gross_r: tuple[float, ...]
    net_pnl_usd: float
    capital_usd: float | None
    final_equity_usd: float | None
    first_exit_ts_ms: int | None
    last_exit_ts_ms: int | None
    bar_interval: str
    observed_bar_ms: int | None
    mean_bars_held: float | None
