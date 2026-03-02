import os
import tempfile
from storage.database import DatabaseManager


def test_latency_events_table_created():
    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
        db_path = f.name
    try:
        db = DatabaseManager(db_path)
        db.initialize()
        conn = db.connection
        cursor = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='latency_events'"
        )
        assert cursor.fetchone() is not None
    finally:
        os.unlink(db_path)


def test_latency_events_indexes_exist():
    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
        db_path = f.name
    try:
        db = DatabaseManager(db_path)
        db.initialize()
        conn = db.connection
        cursor = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='index' AND tbl_name='latency_events'"
        )
        idx_names = {row[0] for row in cursor.fetchall()}
        assert "idx_latency_cycle" in idx_names
        assert "idx_latency_agent" in idx_names
        assert "idx_latency_start" in idx_names
    finally:
        os.unlink(db_path)


def test_hypothesis_outcomes_table_created():
    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
        db_path = f.name
    try:
        db = DatabaseManager(db_path)
        db.initialize()
        conn = db.connection
        cursor = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='hypothesis_outcomes'"
        )
        assert cursor.fetchone() is not None
    finally:
        os.unlink(db_path)


def test_hypothesis_outcomes_indexes_exist():
    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
        db_path = f.name
    try:
        db = DatabaseManager(db_path)
        db.initialize()
        conn = db.connection
        cursor = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='index' AND tbl_name='hypothesis_outcomes'"
        )
        idx_names = {row[0] for row in cursor.fetchall()}
        assert "idx_hyp_outcomes_ts" in idx_names
        assert "idx_hyp_outcomes_market" in idx_names
    finally:
        os.unlink(db_path)
