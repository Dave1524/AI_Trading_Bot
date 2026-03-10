"""Tests for storage.run_store — HL-PR-12 Decision Ledger."""

import pytest
from storage.run_store import RunStore


@pytest.fixture
def store():
    s = RunStore(":memory:")
    s.initialize()
    return s


def _cfg(extra=None):
    d = {"model": "walkforward_v1", "window": 30}
    if extra:
        d.update(extra)
    return d


def test_start_run_returns_positive_int(store):
    run_id = store.start_run(_cfg(), "abc123", "sha256:aaa")
    assert isinstance(run_id, int)
    assert run_id > 0
    row = store.get_run(run_id)
    assert row["status"] == "running"


def test_end_run_sets_complete(store):
    run_id = store.start_run(_cfg(), "abc123", "sha256:bbb")
    metrics = {"sharpe": 1.5, "max_drawdown": 0.08}
    store.end_run(run_id, metrics, "/tmp/equity.csv", "/tmp/trades.csv")
    row = store.get_run(run_id)
    assert row["status"] == "complete"
    assert row["metrics"] == metrics
    assert row["equity_csv_path"] == "/tmp/equity.csv"
    assert row["trade_ledger_csv_path"] == "/tmp/trades.csv"


def test_get_run_config_is_dict(store):
    cfg = {"lr": 0.01, "batch": 64}
    run_id = store.start_run(cfg, "v2", "sha256:ccc")
    row = store.get_run(run_id)
    assert isinstance(row["config"], dict)
    assert row["config"]["lr"] == 0.01


def test_list_runs_limit(store):
    import time
    for i in range(5):
        store.start_run({"i": i}, f"v{i}", f"hash{i}")
        time.sleep(0.001)  # ensure distinct started_at
    runs = store.list_runs(limit=3)
    assert len(runs) == 3
    # most recent first (started_at descending)
    assert runs[0]["started_at"] >= runs[1]["started_at"]
    assert runs[1]["started_at"] >= runs[2]["started_at"]


def test_wal_mode_enabled(tmp_path):
    # WAL mode requires a real file — :memory: ignores the PRAGMA and stays in 'memory' mode
    db_file = str(tmp_path / "runs.db")
    s = RunStore(db_file)
    s.initialize()
    result = s._conn.execute("PRAGMA journal_mode").fetchone()[0]
    assert result == "wal"


def test_get_run_missing_raises_key_error(store):
    with pytest.raises(KeyError):
        store.get_run(99999)


def test_config_sanitized(store):
    cfg = {
        "api_key": "supersecret",
        "secret": "topsecret",
        "token": "mytoken",
        "window": 30,
        "api_url": "https://example.com",  # contains no sensitive word
    }
    run_id = store.start_run(cfg, "v1", "sha256:ddd")
    row = store.get_run(run_id)
    stored_cfg = row["config"]
    assert "api_key" not in stored_cfg
    assert "secret" not in stored_cfg
    assert "token" not in stored_cfg
    assert stored_cfg["window"] == 30
    # 'api_url' does not contain 'key', 'secret', or 'token' — should be retained
    assert "api_url" in stored_cfg


def test_end_run_without_trade_ledger(store):
    run_id = store.start_run(_cfg(), "v3", "sha256:eee")
    store.end_run(run_id, {"profit": 0.05}, "/tmp/eq.csv")
    row = store.get_run(run_id)
    assert row["trade_ledger_csv_path"] is None
    assert row["status"] == "complete"


def test_metrics_none_before_end_run(store):
    run_id = store.start_run(_cfg(), "v4", "sha256:fff")
    row = store.get_run(run_id)
    assert row["metrics"] is None
