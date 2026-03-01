"""SQLite connection manager with WAL mode and thread-local pooling."""

import logging
import os
import sqlite3
import threading

from .schema import ALL_TABLES, ALL_INDEXES, TRADES_MIGRATIONS

logger = logging.getLogger(__name__)


class DatabaseManager:
    """Thread-safe SQLite connection manager.

    Uses WAL mode for concurrent reads and thread-local connections
    so each thread gets its own connection (SQLite requirement).
    """

    def __init__(self, db_path: str) -> None:
        self._db_path = db_path
        self._local = threading.local()
        self._ensure_directory()

    def _ensure_directory(self) -> None:
        directory = os.path.dirname(self._db_path)
        if directory:
            os.makedirs(directory, exist_ok=True)

    def _get_connection(self) -> sqlite3.Connection:
        """Get or create a thread-local connection."""
        conn = getattr(self._local, "connection", None)
        if conn is None:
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
        for idx in ALL_INDEXES:
            conn.execute(idx)
        self._run_migrations(conn)
        conn.commit()
        logger.info("SQLite database initialized at %s", self._db_path)

    def _run_migrations(self, conn: sqlite3.Connection) -> None:
        """Run idempotent ALTER TABLE migrations for the trades table."""
        cursor = conn.execute("PRAGMA table_info(trades)")
        existing = {row[1] for row in cursor.fetchall()}
        for col_name, alter_sql in TRADES_MIGRATIONS:
            if col_name not in existing:
                conn.execute(alter_sql)
                logger.info("Migration: added column '%s' to trades table", col_name)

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
