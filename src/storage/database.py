"""SQLite connection manager with WAL mode and thread-local pooling."""

import logging
import os
import sqlite3
import threading

from .schema import ALL_TABLES, ALL_INDEXES, TRADES_MIGRATIONS, LEARNER_WEIGHT_HISTORY_MIGRATIONS

logger = logging.getLogger(__name__)


class DatabaseManager:
    """Thread-safe SQLite connection manager.

    Uses WAL mode for concurrent reads and thread-local connections
    so each thread gets its own connection (SQLite requirement).
    """

    def __init__(self, db_path: str, *, read_only: bool = False) -> None:
        self._db_path = db_path
        self._read_only = read_only
        self._local = threading.local()
        if not read_only:
            self._ensure_directory()

    def _ensure_directory(self) -> None:
        directory = os.path.dirname(self._db_path)
        if directory:
            os.makedirs(directory, exist_ok=True)

    def _get_connection(self) -> sqlite3.Connection:
        """Get or create a thread-local connection.

        ``read_only=True`` (B6, PR-25 slice 2) opens via the SQLite URI
        ``mode=ro`` and skips every pragma that itself writes to the database
        file (``journal_mode=WAL``, ``synchronous=NORMAL``) — a reader that
        promises the canonical DB is never mutated must not silently acquire
        writer semantics (or a ``-wal`` file) just by connecting. Only
        ``busy_timeout`` (a connection-local setting, not a file write) and
        ``row_factory`` carry over.
        """
        conn = getattr(self._local, "connection", None)
        if conn is None:
            if self._read_only:
                conn = sqlite3.connect(
                    f"file:{self._db_path}?mode=ro", uri=True, timeout=10
                )
                conn.execute("PRAGMA busy_timeout=5000")
            else:
                conn = sqlite3.connect(self._db_path, timeout=10)
                conn.execute("PRAGMA journal_mode=WAL")
                conn.execute("PRAGMA synchronous=NORMAL")
                conn.execute("PRAGMA busy_timeout=5000")
            conn.row_factory = sqlite3.Row
            self._local.connection = conn
        return conn

    @property
    def connection(self) -> sqlite3.Connection:
        return self._get_connection()

    def initialize(self) -> None:
        """Create all tables, indexes, and run migrations."""
        conn = self._get_connection()
        for ddl in ALL_TABLES:
            conn.execute(ddl)
        self._run_migrations(conn)
        for idx in ALL_INDEXES:
            conn.execute(idx)
        conn.commit()
        logger.info("SQLite database initialized at %s", self._db_path)

    def _run_table_migrations(
        self, conn: sqlite3.Connection, table_name: str, migrations: list[tuple[str, str]]
    ) -> None:
        cursor = conn.execute(f"PRAGMA table_info({table_name})")
        existing = {row[1] for row in cursor.fetchall()}
        for col_name, alter_sql in migrations:
            if col_name not in existing:
                conn.execute(alter_sql)
                logger.info("Migration: added column '%s' to %s table", col_name, table_name)

    def _run_migrations(self, conn: sqlite3.Connection) -> None:
        """Run idempotent ALTER TABLE migrations."""
        self._run_table_migrations(conn, "trades", TRADES_MIGRATIONS)
        self._run_table_migrations(
            conn, "learner_weight_history", LEARNER_WEIGHT_HISTORY_MIGRATIONS
        )

    def execute(self, sql: str, params: tuple = ()) -> sqlite3.Cursor:
        conn = self._get_connection()
        return conn.execute(sql, params)

    def executemany(self, sql: str, params_list: list[tuple]) -> sqlite3.Cursor:
        conn = self._get_connection()
        return conn.executemany(sql, params_list)

    def commit(self) -> None:
        conn = self._get_connection()
        conn.commit()

    def close(self) -> None:
        conn = getattr(self._local, "connection", None)
        if conn is not None:
            conn.close()
            self._local.connection = None
