"""The one definition of schema-provisioning order: tables -> rebuild -> migrations -> indexes.

Both hops of that order are load-bearing:

* A pre-existing DB makes ``CREATE TABLE IF NOT EXISTS`` a no-op, so a migration-only
  column reaches the table only once its ALTER TABLE has run — an index over one must
  therefore come after the migrations, or init raises "no such column".  A fresh DB hides
  this: its DDL already carries the column.
* A rebuild detects a legacy schema by a column's *absence* (see
  ``hl_fills_repo._rebuild_hl_journal_if_needed``), so it must run before the migrations
  that would add that same column and mask the legacy shape.

Every init path routes through ``provision`` so this order has a single owner and cannot
drift.  tests/unit/test_storage_schema_init_order.py pins it across all of them.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .database import DatabaseManager

logger = logging.getLogger(__name__)

# (column_name, ALTER TABLE statement) pairs; applied only when the column is missing.
TableMigrations = Sequence[tuple[str, str]]


def provision(
    db: DatabaseManager,
    *,
    tables: Sequence[str],
    migrations: Sequence[tuple[str, TableMigrations]],
    indexes: Sequence[str],
    rebuild: Callable[[DatabaseManager], None] | None = None,
) -> None:
    """Create tables, migrate, then index — in that order — and commit.

    ``migrations`` pairs each table name with its migration list.  ``rebuild`` is an
    optional hook for a table needing a full rewrite (a constraint change SQLite's ALTER
    TABLE cannot express); taking it as a parameter is what makes its pre-migration
    position structural rather than remembered.
    """
    for table_ddl in tables:
        db.execute(table_ddl)
    if rebuild is not None:
        rebuild(db)
    for table_name, table_migrations in migrations:
        _add_missing_columns(db, table_name, table_migrations)
    for index_ddl in indexes:
        db.execute(index_ddl)
    db.commit()


def _add_missing_columns(
    db: DatabaseManager, table_name: str, migrations: TableMigrations
) -> None:
    cursor = db.execute(f"PRAGMA table_info({table_name})")
    existing = {row[1] for row in cursor.fetchall()}
    for col_name, alter_sql in migrations:
        if col_name in existing:
            continue
        db.execute(alter_sql)
        logger.info("Migration: added column '%s' to %s table", col_name, table_name)
