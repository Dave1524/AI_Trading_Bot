"""Backtest run-state-machine repository over the ``backtest_runs`` table.

Function module — ``db: DatabaseManager`` first, matching every other repository in
this codebase (``journal_repo.insert_journal_entry(db, trade)``, ``hl_fills_repo``,
``trade_repo``, ``pattern_repo``, ``strategist_repo``). This is deliberately NOT a
stateful class holding its own connection — that would mint a one-off pattern and a
second connection lifecycle on the same DB file.

``backtest_runs`` lives in the SAME SQLite file as ``hl_trade_journal`` (so a single
connection can reconcile expected vs persisted trade counts in ``complete()``). It is
UNRELATED to ``storage.run_store.RunStore`` — that module owns its OWN ``runs`` table
in its OWN SQLite file for the exit-engine validator (status running/complete,
autoincrement int keys). Never conflate the two: this repo's ``run_id`` is the
uuid4-hex string P0 already mints per replay and embeds in every ``trade_id``.

State machine:
  - ``start``    — plain INSERT of a 'running' row. A duplicate run_id RAISES
                    (``sqlite3.IntegrityError`` on the PRIMARY KEY) — runs are
                    immutable, never silently replaced.
  - ``complete`` — 'running' -> 'completed', ONLY after reconciling
                    expected/persisted trade counts. A mismatch RAISES and LEAVES
                    the row 'running' (never partially completes) — reconciliation
                    lives here so no caller can skip it. P0 embeds ``run_id`` in
                    every ``trade_id``, so ``INSERT OR IGNORE`` essentially never
                    drops a row in practice; this is the only real enforcement.
  - ``fail``     — 'running' -> 'failed' with a non-empty error summary. No journal
                    rollback: rows commit per trade, so 'failed' is an out-of-band
                    exclusion marker, not a transactional undo.
  - ``load`` / ``load_completed`` — read seam. ``load_completed`` is fail-closed:
                    unknown, running, and failed runs all raise
                    ``RunNotCompletedError``.
"""

from __future__ import annotations

import json
import time

from backtest.run_manifest import (
    BacktestRunError,
    BacktestRunManifest,
    BacktestRunRecord,
    BacktestSourceProvenance,
    RunNotCompletedError,
    canonical_json,
)
from storage.database import DatabaseManager
from storage.provisioning import provision
from storage.schema import BACKTEST_RUNS_INDEXES, BACKTEST_RUNS_TABLE


def initialize_backtest_runs(db: DatabaseManager) -> None:
    """Create ``backtest_runs`` + its indexes idempotently; commits.

    Every column ships in the base ``CREATE TABLE`` (``schema.BACKTEST_RUNS_TABLE``)
    — there is deliberately NO migrations list for this table, which is why
    ``migrations`` below is empty. Routing through ``provision`` anyway is the point:
    the day this table does need a migration, it inherits the correct
    tables -> migrations -> indexes order instead of re-deriving it here.

    Must run AFTER ``hl_trade_journal`` exists (``hl_fills_repo.initialize_journal``)
    because one of its indexes targets that table — callers
    (``PipelineBacktester._reset``) are responsible for that cross-table order.
    """
    provision(
        db,
        tables=[BACKTEST_RUNS_TABLE],
        migrations=[],
        indexes=BACKTEST_RUNS_INDEXES,
    )


def start(db: DatabaseManager, manifest: BacktestRunManifest) -> None:
    """INSERT the 'running' manifest row.

    Plain INSERT — never ``INSERT OR IGNORE`` / ``OR REPLACE``. A duplicate
    ``run_id`` raises ``sqlite3.IntegrityError`` on the PRIMARY KEY, preserving
    run immutability: a prior completed (or running, or failed) run can never be
    silently overwritten.
    """
    db.execute(
        """
        INSERT INTO backtest_runs
            (run_id, status, strategy_id, variant, source, source_params_json,
             config_json, config_sha256, code_revision, execution_model_version,
             started_at, assumption_flags_json)
        VALUES (?, 'running', ?, ?, ?, ?, ?, ?, ?, ?, ?, '{}')
        """,
        (
            manifest.run_id,
            manifest.strategy_id,
            manifest.variant,
            manifest.provenance.source,
            canonical_json(manifest.provenance.parameters),
            canonical_json(manifest.config),
            manifest.config_sha256,
            manifest.code_revision,
            manifest.execution_model_version,
            manifest.started_at,
        ),
    )
    db.commit()


def complete(
    db: DatabaseManager,
    run_id: str,
    *,
    expected_trade_count: int,
    persisted_trade_count: int,
    event_digest: str,
    event_count: int,
    assumption_flags: dict[str, int],
    observed_bar_ms: int | None,
) -> None:
    """Transition 'running' -> 'completed'.

    Reconciliation lives HERE, not in the caller: if ``expected_trade_count`` !=
    ``persisted_trade_count`` this raises ``BacktestRunError`` and the row stays
    'running' — no partial/optimistic completion. The ``WHERE status = 'running'``
    guard also rejects completing an unknown, already-completed, or failed run_id
    (``rowcount == 0`` -> raise).

    ``observed_bar_ms`` is the stream's MEASURED median bar spacing (HL PR-28) —
    a completion-time fact like ``event_count``, since it is only knowable after
    the replay. It is deliberately NOT the run's declared ``bar_interval``, which
    ``config_json`` already records: keeping the label and the fact as separate
    columns is what lets a reader see that a "1d" run replayed 60 s bars. ``None``
    for a run with fewer than two bars — no gap, no measurement.
    """
    if expected_trade_count != persisted_trade_count:
        raise BacktestRunError(
            f"run {run_id}: expected_trade_count={expected_trade_count} != "
            f"persisted_trade_count={persisted_trade_count} — journal did not "
            "reconcile; run stays 'running' (not eligible for promotion)"
        )
    cursor = db.execute(
        """
        UPDATE backtest_runs
           SET status = 'completed',
               finished_at = ?,
               expected_trade_count = ?,
               persisted_trade_count = ?,
               event_digest = ?,
               event_count = ?,
               assumption_flags_json = ?,
               observed_bar_ms = ?
         WHERE run_id = ? AND status = 'running'
        """,
        (
            time.time(),
            expected_trade_count,
            persisted_trade_count,
            event_digest,
            event_count,
            canonical_json(assumption_flags),
            observed_bar_ms,
            run_id,
        ),
    )
    rowcount = cursor.rowcount
    db.commit()
    if rowcount == 0:
        raise BacktestRunError(
            f"run {run_id}: cannot complete — no 'running' row found "
            "(unknown run_id, or already completed/failed)"
        )


def fail(db: DatabaseManager, run_id: str, error_summary: str) -> None:
    """Transition 'running' -> 'failed', recording a non-empty error summary.

    The ``WHERE status = 'running'`` guard rejects failing an unknown or already
    completed/failed run_id (``rowcount == 0`` -> raise). No journal rollback:
    ``hl_trade_journal`` rows already committed for this run stay put — 'failed'
    is an out-of-band exclusion marker for readers, not a transactional undo.
    """
    cursor = db.execute(
        """
        UPDATE backtest_runs
           SET status = 'failed', finished_at = ?, error_summary = ?
         WHERE run_id = ? AND status = 'running'
        """,
        (time.time(), error_summary, run_id),
    )
    rowcount = cursor.rowcount
    db.commit()
    if rowcount == 0:
        raise BacktestRunError(
            f"run {run_id}: cannot fail — no 'running' row found "
            "(unknown run_id, or already completed/failed)"
        )


def load(db: DatabaseManager, run_id: str) -> BacktestRunRecord | None:
    """Return the manifest+state record for ``run_id``, or ``None`` if unknown."""
    cursor = db.execute("SELECT * FROM backtest_runs WHERE run_id = ?", (run_id,))
    row = cursor.fetchone()
    if row is None:
        return None
    return _row_to_record(row)


def load_completed(db: DatabaseManager, run_id: str) -> BacktestRunRecord:
    """Fail-closed read: raise ``RunNotCompletedError`` unless ``status == 'completed'``.

    The seam every downstream reader (promotion gate, registry seed, CLI summary,
    run-metrics service) must call through — an unknown, running, or failed run_id
    is refused rather than silently treated as eligible.
    """
    record = load(db, run_id)
    if record is None or record.status != "completed":
        status = record.status if record is not None else "unknown"
        raise RunNotCompletedError(f"run {run_id}: status={status!r}, not eligible")
    return record


def _row_to_record(row) -> BacktestRunRecord:
    manifest = BacktestRunManifest(
        run_id=row["run_id"],
        strategy_id=row["strategy_id"],
        variant=row["variant"],
        provenance=BacktestSourceProvenance(
            source=row["source"],
            parameters=json.loads(row["source_params_json"]),
        ),
        config=json.loads(row["config_json"]),
        config_sha256=row["config_sha256"],
        code_revision=row["code_revision"],
        execution_model_version=row["execution_model_version"],
        started_at=row["started_at"],
    )
    flags_json = row["assumption_flags_json"]
    return BacktestRunRecord(
        manifest=manifest,
        status=row["status"],
        event_digest=row["event_digest"],
        event_count=row["event_count"],
        expected_trade_count=row["expected_trade_count"],
        persisted_trade_count=row["persisted_trade_count"],
        finished_at=row["finished_at"],
        assumption_flags=json.loads(flags_json) if flags_json else {},
        error_summary=row["error_summary"],
        observed_bar_ms=row["observed_bar_ms"],
    )
