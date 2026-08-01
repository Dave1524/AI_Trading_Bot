"""Regression tests pinning schema-init ordering: CREATE TABLE -> migrations -> indexes.

A migration-only column reaches an existing database via a ``*_MIGRATIONS`` ALTER TABLE
rather than the base CREATE TABLE.  On a pre-existing DB the ``CREATE TABLE IF NOT EXISTS``
is a no-op, so such a column exists only *after* its migration runs.  Any index over one
must therefore be built last, or init raises "no such column" on every DB created before
the column was introduced (a fresh DB hides the bug — the DDL already has the column).

No index targets a migration-only column today, so the hazard is latent.  These tests
simulate the next release adding such a column+index and assert every init path survives.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from types import ModuleType

import pytest

from storage import backtest_run_repo
from storage import database as database_module
from storage import hl_fills_repo
from storage.database import DatabaseManager

_FUTURE_COL = "future_migration_col"


@dataclass(frozen=True)
class _InitPath:
    """One schema-init entry point plus the module globals it reads at call time."""

    name: str
    table: str
    module: ModuleType
    migrations_attr: str
    indexes_attr: str
    initialize: Callable[[DatabaseManager], None]


_INIT_PATHS = [
    _InitPath(
        name="hl_fills_repo.initialize",
        table="hl_fills",
        module=hl_fills_repo,
        migrations_attr="HL_FILLS_MIGRATIONS",
        indexes_attr="HL_FILLS_INDEXES",
        initialize=hl_fills_repo.initialize,
    ),
    _InitPath(
        name="hl_fills_repo.initialize_journal",
        table="hl_trade_journal",
        module=hl_fills_repo,
        migrations_attr="HL_JOURNAL_MIGRATIONS",
        indexes_attr="HL_TRADE_JOURNAL_INDEXES",
        initialize=hl_fills_repo.initialize_journal,
    ),
    _InitPath(
        name="DatabaseManager.initialize",
        table="trades",
        module=database_module,
        migrations_attr="TRADES_MIGRATIONS",
        indexes_attr="ALL_INDEXES",
        initialize=lambda db: db.initialize(),
    ),
]

def _future_index_name(table: str) -> str:
    return f"idx_{table}_future"


def _stage_next_release(monkeypatch: pytest.MonkeyPatch, path: _InitPath) -> None:
    """Append a migration-only column and an index over it, as a later release would."""
    migrations = [
        *getattr(path.module, path.migrations_attr),
        (_FUTURE_COL, f"ALTER TABLE {path.table} ADD COLUMN {_FUTURE_COL} TEXT"),
    ]
    monkeypatch.setattr(path.module, path.migrations_attr, migrations)

    indexes = [
        *getattr(path.module, path.indexes_attr),
        f"CREATE INDEX IF NOT EXISTS {_future_index_name(path.table)} "
        f"ON {path.table}({_FUTURE_COL});",
    ]
    monkeypatch.setattr(path.module, path.indexes_attr, indexes)


def _index_names(db: DatabaseManager, table: str) -> set[str]:
    cursor = db.execute(
        "SELECT name FROM sqlite_master WHERE type='index' AND tbl_name = ?",
        (table,),
    )
    return {row[0] for row in cursor.fetchall()}


def _column_names(db: DatabaseManager, table: str) -> set[str]:
    cursor = db.execute(f"PRAGMA table_info({table})")
    return {row[1] for row in cursor.fetchall()}


@pytest.mark.parametrize("path", _INIT_PATHS, ids=lambda p: p.name)
def test_index_over_migration_only_column_survives_existing_db(
    monkeypatch: pytest.MonkeyPatch, tmp_path, path: _InitPath
) -> None:
    """Migrations must run before indexes so a new index can target a new column.

    Creating indexes first raises OperationalError("no such column: future_migration_col").
    """
    db = DatabaseManager(str(tmp_path / "legacy.db"))
    path.initialize(db)  # a DB provisioned by the current release

    _stage_next_release(monkeypatch, path)
    path.initialize(db)  # upgraded release restarting against that DB — must not raise

    assert _FUTURE_COL in _column_names(db, path.table)
    assert _future_index_name(path.table) in _index_names(db, path.table)
    db.close()


@pytest.mark.parametrize("path", _INIT_PATHS, ids=lambda p: p.name)
def test_index_over_migration_only_column_survives_fresh_db(
    monkeypatch: pytest.MonkeyPatch, tmp_path, path: _InitPath
) -> None:
    """The same ordering must hold when the table is created from scratch."""
    _stage_next_release(monkeypatch, path)

    db = DatabaseManager(str(tmp_path / "fresh.db"))
    path.initialize(db)

    assert _FUTURE_COL in _column_names(db, path.table)
    assert _future_index_name(path.table) in _index_names(db, path.table)
    db.close()


# --- rebuild-before-migrations (constrains the ordering above) ----------------

# The hl_trade_journal shape shipped before UNIQUE(trade_id, variant); frozen on purpose
# — it is a historical artifact and must not track schema.py.  Mirrors the columns the
# rebuild's INSERT ... SELECT reads.
_LEGACY_JOURNAL_TABLE = """
CREATE TABLE hl_trade_journal (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    trade_id          TEXT UNIQUE NOT NULL,
    symbol            TEXT NOT NULL,
    side              TEXT NOT NULL,
    entry_px          REAL NOT NULL,
    exit_px           REAL NOT NULL,
    entry_ts_ms       INTEGER NOT NULL,
    exit_ts_ms        INTEGER NOT NULL,
    time_in_trade_sec REAL NOT NULL,
    capital_usd       REAL NOT NULL,
    risk_pct          REAL NOT NULL,
    r_unit            REAL NOT NULL,
    realized_R        REAL NOT NULL,
    mae_R             REAL NOT NULL,
    mfe_R             REAL NOT NULL,
    exit_reason       TEXT NOT NULL,
    regime            TEXT,
    setup_id          TEXT,
    created_at        REAL NOT NULL
);
"""

_LEGACY_ROW = (
    "legacy_trade", "BTC", "long", 50_000.0, 51_000.0, 0, 1_000, 5.0,
    10_000.0, 0.01, 500.0, 1.0, -0.5, 1.5, "stop_hit", "TRENDING",
    "trend_continuation", 1_700_000_000.0,
)


def _legacy_journal_db(tmp_path) -> DatabaseManager:
    db = DatabaseManager(str(tmp_path / "pre_variant.db"))
    db.execute(_LEGACY_JOURNAL_TABLE)
    db.execute(
        """
        INSERT INTO hl_trade_journal
            (trade_id, symbol, side, entry_px, exit_px, entry_ts_ms, exit_ts_ms,
             time_in_trade_sec, capital_usd, risk_pct, r_unit, realized_R,
             mae_R, mfe_R, exit_reason, regime, setup_id, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        _LEGACY_ROW,
    )
    db.commit()
    return db


def test_legacy_journal_rebuild_preserves_rows(tmp_path) -> None:
    db = _legacy_journal_db(tmp_path)
    hl_fills_repo.initialize_journal(db)

    cursor = db.execute("SELECT trade_id, variant, n_exits, intervened FROM hl_trade_journal")
    assert [tuple(row) for row in cursor.fetchall()] == [("legacy_trade", "live", 1, 0)]
    db.close()


def test_legacy_journal_rebuild_replaces_unique_constraint(tmp_path) -> None:
    """The rebuild must run before migrations, which would otherwise mask it.

    ``_rebuild_hl_journal_if_needed`` detects the legacy schema by the ABSENCE of
    ``variant`` — but HL_JOURNAL_MIGRATIONS also adds ``variant``.  Migrating first
    silently strands the table on UNIQUE(trade_id), so no trade could ever hold both
    a live and a shadow row.
    """
    db = _legacy_journal_db(tmp_path)
    hl_fills_repo.initialize_journal(db)

    db.execute(
        """
        INSERT INTO hl_trade_journal
            (trade_id, symbol, side, entry_px, exit_px, entry_ts_ms, exit_ts_ms,
             time_in_trade_sec, capital_usd, risk_pct, r_unit, realized_R,
             mae_R, mfe_R, exit_reason, regime, setup_id, variant, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (*_LEGACY_ROW[:17], "shadow_trail", _LEGACY_ROW[17]),
    )
    db.commit()

    cursor = db.execute(
        "SELECT variant FROM hl_trade_journal WHERE trade_id = 'legacy_trade' ORDER BY variant"
    )
    assert [row[0] for row in cursor.fetchall()] == ["live", "shadow_trail"]
    db.close()


# --- the one LIVE instance: a cross-call index over a migration-only column ---


def _pre_run_id_journal_db(tmp_path, name: str) -> DatabaseManager:
    """A journal past the rebuild trigger (``variant`` present) but short of ``run_id``.

    The shape a live DB actually had between those two releases, and the only shape in
    which the caller-ordering invariant below is observable.
    """
    db = DatabaseManager(str(tmp_path / name))
    db.execute(_LEGACY_JOURNAL_TABLE)
    for column in ("variant TEXT DEFAULT 'live'", "n_exits INTEGER DEFAULT 1"):
        db.execute(f"ALTER TABLE hl_trade_journal ADD COLUMN {column}")
    db.commit()
    assert "run_id" not in _column_names(db, "hl_trade_journal")
    return db


def test_backtest_runs_init_before_journal_init_raises_on_a_pre_run_id_db(tmp_path) -> None:
    """The caller-ordering invariant, asserted rather than only commented.

    ``BACKTEST_RUNS_INDEXES`` carries ``idx_hl_journal_run_id``, which targets ANOTHER
    module's table on a column (``run_id``) that reaches a pre-existing DB only via
    ``HL_JOURNAL_MIGRATIONS``.  ``provision`` owns order *within* a call and structurally
    cannot own this one — it is held by ``PipelineBacktester._reset`` calling
    ``initialize_journal`` first, and until now by a comment in ``schema.py``.

    Pinning the failing direction is the point: it is what makes the passing direction
    below a result instead of a coincidence.  ``test_backtest_run_manifest.py``'s ``db``
    fixture calls both in the right order but against ``:memory:``, where ``run_id`` ships
    in the base CREATE TABLE — so it would go on passing if this constraint were violated.
    """
    db = _pre_run_id_journal_db(tmp_path, "wrong_order.db")

    with pytest.raises(sqlite3.OperationalError, match="run_id"):
        backtest_run_repo.initialize_backtest_runs(db)

    db.close()


def test_backtest_runs_init_after_journal_init_succeeds_on_a_pre_run_id_db(tmp_path) -> None:
    """The order the real caller uses: the migration lands first, so the index is valid."""
    db = _pre_run_id_journal_db(tmp_path, "right_order.db")

    hl_fills_repo.initialize_journal(db)
    backtest_run_repo.initialize_backtest_runs(db)

    assert "run_id" in _column_names(db, "hl_trade_journal")
    assert "idx_hl_journal_run_id" in _index_names(db, "hl_trade_journal")
    db.close()
