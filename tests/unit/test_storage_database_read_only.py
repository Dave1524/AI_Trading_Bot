"""``DatabaseManager(path, read_only=True)`` — a genuine read-only connection (B6).

``evaluate_promotion_gate`` opens ``file:{db}?mode=ro`` directly and promises the
canonical DB is never mutated by a promotion-gate read. Migrating a CLI onto
``DatabaseManager``/``backtest_run_repo.load_completed`` must not silently convert
that reader into a writer: plain ``DatabaseManager.__init__`` ``mkdir``s the parent
directory and sets ``PRAGMA journal_mode=WAL`` (a write) on every connection, which
would leave a ``-wal`` file next to a database that was supposed to stay untouched,
and would swallow the "read-only" promise if the query silently succeeded as an
implicit writer connection.

``read_only=True`` must:
  - open via ``sqlite3.connect(f"file:{path}?mode=ro", uri=True)`` (URI mode),
  - skip ``_ensure_directory()`` (no mkdir side effect),
  - skip the ``journal_mode=WAL`` / ``synchronous=NORMAL`` pragmas (both writes),
  - still set ``busy_timeout`` and ``row_factory`` (read concerns only),
  - raise on any INSERT/UPDATE/DELETE,
  - never create a ``-wal`` file.
"""

from __future__ import annotations

import sqlite3

import pytest

from storage.database import DatabaseManager


def _make_plain_db(path: str) -> None:
    """A pre-existing on-disk DB, written with a plain (non-WAL) connection."""
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, val TEXT)")
    conn.execute("INSERT INTO t (val) VALUES ('seed')")
    conn.commit()
    conn.close()


def test_read_only_raises_on_insert(tmp_path) -> None:
    db_path = str(tmp_path / "ro.db")
    _make_plain_db(db_path)

    db = DatabaseManager(db_path, read_only=True)

    with pytest.raises(sqlite3.OperationalError):
        db.execute("INSERT INTO t (val) VALUES ('nope')")


def test_read_only_leaves_no_wal_file(tmp_path) -> None:
    db_path = tmp_path / "ro2.db"
    _make_plain_db(str(db_path))

    db = DatabaseManager(str(db_path), read_only=True)
    # A read still works — read-only must not mean "unusable".
    rows = db.execute("SELECT val FROM t").fetchall()
    assert [r[0] for r in rows] == ["seed"]

    wal_path = tmp_path / "ro2.db-wal"
    assert not wal_path.exists()


def test_read_only_does_not_mkdir_missing_parent(tmp_path) -> None:
    missing_dir = tmp_path / "does_not_exist_yet"
    db_path = str(missing_dir / "ro.db")

    # Plain (writer) DatabaseManager mkdirs the parent as a side effect of
    # __init__ — read_only must not, since a reader has no business creating
    # a directory for a database that (per this test) does not exist.
    DatabaseManager(db_path, read_only=True)

    assert not missing_dir.exists()


def test_read_only_default_is_false_and_unaffected(tmp_path) -> None:
    """Every existing positional-arg call site (``DatabaseManager(path)``) must be
    unaffected — read_only defaults False and still gets a normal writer connection."""
    db_path = str(tmp_path / "rw.db")
    db = DatabaseManager(db_path)
    db.execute("CREATE TABLE t (id INTEGER PRIMARY KEY)")
    db.execute("INSERT INTO t DEFAULT VALUES")
    db.commit()
    rows = db.execute("SELECT COUNT(*) FROM t").fetchall()
    assert rows[0][0] == 1
