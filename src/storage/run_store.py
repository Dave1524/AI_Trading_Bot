"""SQLite-backed storage for backtest run artifacts (HL-PR-12 Decision Ledger).

Standalone — does not use DatabaseManager or schema.py so backtest storage
stays independent of the live-agent SQLite database.
"""

import json
import sqlite3
import time

_SENSITIVE_WORDS = ("key", "secret", "token")

_CREATE_RUNS = """
CREATE TABLE IF NOT EXISTS runs (
    id                    INTEGER PRIMARY KEY,
    started_at            REAL,
    config_json           TEXT,
    code_version          TEXT,
    data_hash             TEXT,
    metrics_json          TEXT,
    equity_csv_path       TEXT,
    trade_ledger_csv_path TEXT,
    status                TEXT
)
"""


def _sanitize(config_dict: dict) -> dict:
    """Return a copy of config_dict with sensitive keys removed."""
    return {
        k: v
        for k, v in config_dict.items()
        if not any(word in k.lower() for word in _SENSITIVE_WORDS)
    }


def _row_to_dict(row: sqlite3.Row) -> dict:
    d = dict(row)
    d["config"] = json.loads(d.pop("config_json")) if d.get("config_json") else {}
    raw_metrics = d.pop("metrics_json")
    d["metrics"] = json.loads(raw_metrics) if raw_metrics is not None else None
    return d


class RunStore:
    """Stores backtest run artifacts for reproducible comparison.

    Each run records a config snapshot, code version, data hashes,
    metric summary, and paths to equity-curve and trade-ledger CSVs.
    WAL mode is enabled for concurrent reads during live paper runs.
    """

    def __init__(self, db_path: str) -> None:
        self._db_path = db_path
        self._conn: sqlite3.Connection | None = None

    def initialize(self) -> None:
        """Create the runs table and enable WAL mode."""
        conn = sqlite3.connect(self._db_path)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.row_factory = sqlite3.Row
        conn.execute(_CREATE_RUNS)
        conn.commit()
        self._conn = conn

    def _get_conn(self) -> sqlite3.Connection:
        if self._conn is None:
            raise RuntimeError("RunStore.initialize() must be called before use")
        return self._conn

    def start_run(self, config_dict: dict, code_version: str, data_hash: str) -> int:
        """Insert a new run row with status='running'; return run_id."""
        safe_cfg = _sanitize(config_dict)
        conn = self._get_conn()
        cur = conn.execute(
            """
            INSERT INTO runs (started_at, config_json, code_version, data_hash, status)
            VALUES (?, ?, ?, ?, 'running')
            """,
            (time.time(), json.dumps(safe_cfg), code_version, data_hash),
        )
        conn.commit()
        return cur.lastrowid

    def end_run(
        self,
        run_id: int,
        metrics_dict: dict,
        equity_csv_path: str,
        trade_ledger_csv_path: str | None = None,
    ) -> None:
        """Mark run complete and populate metrics + CSV paths."""
        conn = self._get_conn()
        conn.execute(
            """
            UPDATE runs
               SET status = 'complete',
                   metrics_json = ?,
                   equity_csv_path = ?,
                   trade_ledger_csv_path = ?
             WHERE id = ?
            """,
            (json.dumps(metrics_dict), equity_csv_path, trade_ledger_csv_path, run_id),
        )
        conn.commit()

    def get_run(self, run_id: int) -> dict:
        """Return a run as a dict; raises KeyError if not found.

        config_json and metrics_json are deserialized to Python dicts.
        metrics is None if end_run has not been called yet.
        """
        conn = self._get_conn()
        row = conn.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
        if row is None:
            raise KeyError(f"Run {run_id} not found")
        return _row_to_dict(row)

    def list_runs(self, limit: int = 20) -> list[dict]:
        """Return up to `limit` runs, most recent first (by started_at)."""
        conn = self._get_conn()
        rows = conn.execute(
            "SELECT * FROM runs ORDER BY started_at DESC LIMIT ?", (limit,)
        ).fetchall()
        return [_row_to_dict(r) for r in rows]
