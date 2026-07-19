"""Run-scoped metrics service — the one reader every promotion consumer shares.

HL PR-25 slice 2 (P3). Reads ONLY a COMPLETED ``backtest_runs`` manifest plus its
``hl_trade_journal`` rows (``WHERE run_id=? AND variant=?`` — never ``variant``
alone, see B4) and assembles :class:`BacktestRunMetrics`. Never constructs or
imports a ``SimResult`` — this module has no idea a simulator exists; the
three-way reconciliation against the simulator's own equity curve is the
CALLER's job (:func:`reconcile`), because ``scripts/run_backtest.py`` is where
the two worlds (DB reader, in-process simulator) actually meet.

Import boundary: this module must NEVER import ``src/agents/``, ``src/executor/``,
or ``src/research/`` — it is a pure storage-and-manifest reader, reusable by
research CLIs (``research.evaluate_promotion_gate``, ``research.a1_registry_seed``,
``research.promo_1h_registry_seed``) without those research modules ever leaking
back into live code (the reverse direction the isolation test guards).

Refusal-first: every eligibility gate below raises rather than silently
degrading the promotion series (killing the ``net_realized_R IS NOT NULL``
WHERE-clause shrinkage bug, B4) — a run that fails any check is not a candidate,
full stop. See the PR-25 slice-2 brief's "Refusal conditions" table for the
exact field checked by each branch below.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass

from backtest.run_manifest import BacktestRunError, RunNotCompletedError
from storage import backtest_run_repo
from storage.database import DatabaseManager

__all__ = [
    "BacktestRunMetrics",
    "RunMetricsError",
    "load_completed_run_metrics",
    "reconcile",
    "resolve_completed_run_id",
]

_NO_SUCH_BACKTEST_RUNS_TABLE = "no such table: backtest_runs"


class RunMetricsError(BacktestRunError):
    """A completed-run read failed an eligibility check (see refusal table)."""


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
    """

    run_id: str
    variant: str
    strategy_id: str
    code_revision: str
    provenance_clean: bool
    execution_model_version: str
    config_sha256: str
    n_trades: int
    net_r: tuple[float, ...]
    gross_r: tuple[float, ...]
    net_pnl_usd: float
    capital_usd: float | None
    final_equity_usd: float | None
    first_exit_ts_ms: int | None
    last_exit_ts_ms: int | None


def load_completed_run_metrics(
    db: DatabaseManager,
    run_id: str,
    *,
    variant: str | None = None,
    require_clean_revision: bool = True,
) -> BacktestRunMetrics:
    """Read back one COMPLETED run's metrics. Refuses (raises) rather than degrades.

    ``variant`` is ASSERTED against the manifest when given — never used to
    widen the query (the journal query is always scoped to the manifest's own
    ``run_id`` + ``variant``, per B4). Pass ``require_clean_revision=False`` to
    inspect an ``unknown``/``-dirty`` run without promoting it (B-DIRTY) — the
    CLI is the one caller that does this, and prints a loud warning instead.
    """
    try:
        record = backtest_run_repo.load_completed(db, run_id)
    except sqlite3.OperationalError as exc:
        if _NO_SUCH_BACKTEST_RUNS_TABLE in str(exc):
            raise RunNotCompletedError(
                f"run {run_id}: no backtest_runs table — pre-P0 db, not eligible"
            ) from exc
        raise

    manifest = record.manifest

    if variant is not None and variant != manifest.variant:
        raise RunMetricsError(
            f"run {run_id}: variant mismatch — caller passed {variant!r}, "
            f"manifest records {manifest.variant!r}"
        )

    if record.event_digest is None or record.event_count is None:
        raise RunMetricsError(
            f"run {run_id}: missing event_digest/event_count — not eligible"
        )

    if record.expected_trade_count != record.persisted_trade_count:
        raise RunMetricsError(
            f"run {run_id}: write-time count mismatch — "
            f"expected_trade_count={record.expected_trade_count} != "
            f"persisted_trade_count={record.persisted_trade_count}"
        )

    live_count = _journal_count(db, run_id, manifest.variant)
    if live_count != record.persisted_trade_count:
        raise RunMetricsError(
            f"run {run_id}: read-time count drift — hl_trade_journal now has "
            f"{live_count} rows for (run_id, variant), but the manifest recorded "
            f"persisted_trade_count={record.persisted_trade_count} at completion "
            "(UNIQUE(trade_id, variant) is not run-scoped, so post-completion "
            "drift is possible)"
        )

    provenance_clean = _is_clean_revision(manifest.code_revision)
    if require_clean_revision and not provenance_clean:
        raise RunMetricsError(
            f"run {run_id}: code_revision={manifest.code_revision!r} is "
            "unknown/dirty — not promotable (pass require_clean_revision=False "
            "to inspect without promoting)"
        )

    rows = _journal_rows(db, run_id, manifest.variant)
    for row in rows:
        if row["net_realized_R"] is None or row["net_pnl_usd"] is None:
            raise RunMetricsError(
                f"run {run_id}: trade_id={row['trade_id']!r} has NULL "
                "net_realized_R or net_pnl_usd — not eligible for promotion"
            )

    capitals = {float(row["capital_usd"]) for row in rows}
    if len(capitals) > 1:
        raise RunMetricsError(
            f"run {run_id}: ambiguous capital_usd across rows: {sorted(capitals)!r}"
        )

    if not rows:
        capital_usd: float | None = None
        net_pnl_usd = 0.0
        final_equity_usd: float | None = None
        first_exit_ts_ms: int | None = None
        last_exit_ts_ms: int | None = None
        net_r: tuple[float, ...] = ()
        gross_r: tuple[float, ...] = ()
    else:
        capital_usd = next(iter(capitals))
        net_pnl_usd = sum(float(row["net_pnl_usd"]) for row in rows)
        final_equity_usd = capital_usd + net_pnl_usd
        first_exit_ts_ms = int(rows[0]["exit_ts_ms"])
        last_exit_ts_ms = int(rows[-1]["exit_ts_ms"])
        net_r = tuple(float(row["net_realized_R"]) for row in rows)
        gross_r = tuple(float(row["realized_R"]) for row in rows)

    return BacktestRunMetrics(
        run_id=run_id,
        variant=manifest.variant,
        strategy_id=manifest.strategy_id,
        code_revision=manifest.code_revision,
        provenance_clean=provenance_clean,
        execution_model_version=manifest.execution_model_version,
        config_sha256=manifest.config_sha256,
        n_trades=len(rows),
        net_r=net_r,
        gross_r=gross_r,
        net_pnl_usd=net_pnl_usd,
        capital_usd=capital_usd,
        final_equity_usd=final_equity_usd,
        first_exit_ts_ms=first_exit_ts_ms,
        last_exit_ts_ms=last_exit_ts_ms,
    )


def reconcile(
    metrics: BacktestRunMetrics, *, final_equity_usd: float, capital_usd: float
) -> None:
    """Reconcile this service's DB-side Σnet_pnl_usd against the simulator's
    equity delta. Pure — no DB, no I/O.

    WHAT THIS PROVES: sink-wiring consistency. The two legs reach the number by
    genuinely different routes — ``_realized_net`` accumulates incrementally
    across open/tranche/close, while each row's ``net_pnl_usd`` is one
    whole-trade expression — so this catches a leg that stops being written, is
    written from the wrong variable, or drifts out of sync with the equity
    curve. It is also what makes the B1 post-flush equity fix load-bearing
    rather than cosmetic.

    WHAT THIS DOES NOT PROVE: that the underlying accounting is CORRECT. Both
    legs consume the same ``gross``/``exit_fee``/``exit_slippage``/
    ``funding_usd`` primitives, computed once in ``_close``. A defect in a
    shared primitive — an inflated excursion, a mis-signed funding term —
    propagates identically into every leg and reconciles perfectly. Verified:
    scaling ``_excursion`` by 1.5x leaves this check silent. What catches that
    class is the independent gross-minus-cost reconstruction in
    ``test_journal_net_pnl_usd_is_the_close_net``, which rebuilds the expected
    dollars from raw entry/exit price and the config's bps. Treat the two as
    complementary; neither alone is a correctness keystone.

    The tautology trap (framing correction #3) is nonetheless real and avoided:
    deriving ``final_equity_usd`` FROM ``metrics.net_pnl_usd`` would make this
    ``x == x``. The caller must pass a separately-produced number —
    ``result.equity_curve.iloc[-1]`` from the in-process simulator — and
    ``scripts/run_backtest.py`` is the one place both worlds are in scope.

    Raises :class:`RunMetricsError` if
    ``|Σnet_pnl_usd - (final_equity_usd - capital_usd)| > 1e-9`` (absolute
    tolerance, no relative slack — these are dollar amounts, not fractions).
    """
    delta = final_equity_usd - capital_usd
    if abs(metrics.net_pnl_usd - delta) > 1e-9:
        raise RunMetricsError(
            f"run {metrics.run_id}: three-way reconciliation failed — DB "
            f"Σnet_pnl_usd={metrics.net_pnl_usd!r} vs simulator "
            f"(final_equity_usd - capital_usd)={delta!r} "
            f"(diff={metrics.net_pnl_usd - delta!r})"
        )


def resolve_completed_run_id(db: DatabaseManager, variant: str) -> str:
    """Resolve the ONE completed run for ``variant`` — an eligibility filter, not
    a fallback (B3).

    0 completed runs -> raise, naming any running/failed run found for the
    variant (or stating none exist at all). Exactly 1 -> return its run_id. More
    than 1 -> raise naming every completed run_id found, so the caller must pass
    an explicit ``--run-id`` instead of silently picking one (or aggregating).
    """
    try:
        rows = db.execute(
            "SELECT run_id, status FROM backtest_runs WHERE variant = ?", (variant,)
        ).fetchall()
    except sqlite3.OperationalError as exc:
        if _NO_SUCH_BACKTEST_RUNS_TABLE in str(exc):
            raise RunNotCompletedError(
                f"variant {variant!r}: no backtest_runs table — pre-P0 db, not eligible"
            ) from exc
        raise

    completed = sorted(r["run_id"] for r in rows if r["status"] == "completed")
    if len(completed) == 1:
        return completed[0]
    if len(completed) > 1:
        raise RunMetricsError(
            f"variant {variant!r}: {len(completed)} completed runs found "
            f"({', '.join(completed)}) — pass --run-id explicitly, do not aggregate"
        )
    others = sorted(f"{r['run_id']}({r['status']})" for r in rows if r["status"] != "completed")
    if others:
        raise RunNotCompletedError(
            f"variant {variant!r}: no completed run — found {', '.join(others)}"
        )
    raise RunNotCompletedError(f"variant {variant!r}: no backtest run found at all")


def _is_clean_revision(code_revision: str) -> bool:
    return not (code_revision == "unknown" or code_revision.endswith("-dirty"))


def _journal_count(db: DatabaseManager, run_id: str, variant: str) -> int:
    cursor = db.execute(
        "SELECT COUNT(*) AS n FROM hl_trade_journal WHERE run_id = ? AND variant = ?",
        (run_id, variant),
    )
    row = cursor.fetchone()
    return int(row["n"]) if row is not None else 0


def _journal_rows(db: DatabaseManager, run_id: str, variant: str):
    cursor = db.execute(
        """
        SELECT trade_id, exit_ts_ms, capital_usd, realized_R, net_realized_R, net_pnl_usd
        FROM hl_trade_journal
        WHERE run_id = ? AND variant = ?
        ORDER BY exit_ts_ms ASC, id ASC
        """,
        (run_id, variant),
    )
    return cursor.fetchall()

