"""Experiment-registry tests — RESEARCH-001 §7 (append-only trials ledger, DSR honesty).

Proves the ledger appends one row per distinct config (idempotent on a canonical,
key-order-independent config hash), survives reopen, degrades git-SHA capture to
``"unknown"`` without crashing, and supplies the real DSR deflation inputs
(``n_trials`` / ``trial_sharpes``) that ``expected_max_sharpe`` consumes. Also covers
the per-fold OOS Sharpe glue (``fold_sharpe``). Named ``test_hl_*`` so the
``make test-hl`` ``-k "test_hl"`` gate collects it.
"""

from __future__ import annotations

import json
from pathlib import Path
from statistics import variance

import pytest

from research import experiment_registry, fold_sharpe as fold_sharpe_module
from research.cpcv import CPCVFold
from research.deflated_sharpe import expected_max_sharpe, sharpe_ratio
from research.experiment_registry import (
    ExperimentRow,
    append,
    config_hash,
    n_trials,
    read,
    trial_sharpes,
)
from research.fold_sharpe import fold_sharpe

_REQUIRED_KEYS = {
    "config_hash", "params", "in_sample_sharpe", "oos_fold_sharpes",
    "n_trades", "timestamp", "git_sha", "git_dirty",
}


def _params(threshold: float = 0.5) -> dict:
    return {"setup_id": "hl_ewmac", "bar_interval": "1d", "threshold": threshold}


def _append(path: Path, params: dict, *, folds: list[float] | None = None) -> ExperimentRow:
    return append(
        path,
        params,
        in_sample_sharpe=1.2,
        oos_fold_sharpes=folds if folds is not None else [0.4, 0.6],
        n_trades=250,
        git_sha="abc123",
        git_dirty=False,
    )


def test_hl_registry_k_distinct_configs_roundtrip_on_reopen(tmp_path) -> None:
    """Append K distinct configs → fresh read → K rows, all fields intact."""
    path = tmp_path / "data" / "research" / "experiments.jsonl"
    written = [_append(path, _params(threshold=t)) for t in (0.1, 0.2, 0.3)]

    rows = read(path)

    assert rows == written
    assert [row.params["threshold"] for row in rows] == [0.1, 0.2, 0.3]
    assert all(row.oos_fold_sharpes == [0.4, 0.6] for row in rows)
    assert all(row.in_sample_sharpe == 1.2 for row in rows)
    assert all(row.n_trades == 250 for row in rows)


def test_hl_registry_ledger_lines_carry_full_schema(tmp_path) -> None:
    path = tmp_path / "experiments.jsonl"
    _append(path, _params())

    record = json.loads(path.read_text(encoding="utf-8").splitlines()[0])

    assert set(record) == _REQUIRED_KEYS
    assert record["config_hash"] == config_hash(_params())


def test_hl_registry_reappend_shuffled_key_order_is_noop(tmp_path) -> None:
    """Same params in a different dict order → same hash → no duplicate line."""
    path = tmp_path / "experiments.jsonl"
    original = _append(path, {"a": 1, "b": {"x": 2, "y": 3}})

    duplicate = _append(path, {"b": {"y": 3, "x": 2}, "a": 1})

    assert duplicate == original
    assert len(read(path)) == 1


def test_hl_registry_changed_param_appends_new_row(tmp_path) -> None:
    path = tmp_path / "experiments.jsonl"
    _append(path, _params(threshold=0.1))
    _append(path, _params(threshold=0.2))

    assert len(read(path)) == 2


def test_hl_config_hash_is_key_order_independent() -> None:
    assert config_hash({"a": 1, "b": 2}) == config_hash({"b": 2, "a": 1})
    assert config_hash({"a": 1, "b": 2}) != config_hash({"a": 1, "b": 3})


def test_hl_registry_reader_supplies_dsr_inputs(tmp_path) -> None:
    """K logged configs → n_trials=K, one mean-over-folds Sharpe each — deflation activates."""
    path = tmp_path / "experiments.jsonl"
    _append(path, _params(threshold=0.1), folds=[0.4, 0.6])   # mean 0.5
    _append(path, _params(threshold=0.2), folds=[0.9, 1.1])   # mean 1.0
    _append(path, _params(threshold=0.3), folds=[1.4, 1.6])   # mean 1.5

    rows = read(path)

    assert n_trials(rows) == 3
    assert trial_sharpes(rows) == pytest.approx([0.5, 1.0, 1.5])
    benchmark = expected_max_sharpe(variance(trial_sharpes(rows)), n_trials(rows))
    assert benchmark > 0.0


def test_hl_registry_git_sha_degrades_to_unknown(tmp_path, monkeypatch) -> None:
    """Unavailable git → row written with "unknown" + dirty flag None, no exception."""
    def _unavailable(*args, **kwargs):
        raise FileNotFoundError("git not on PATH")

    monkeypatch.setattr(experiment_registry.subprocess, "run", _unavailable)
    path = tmp_path / "experiments.jsonl"

    row = append(
        path, _params(), in_sample_sharpe=None, oos_fold_sharpes=[0.5], n_trades=10
    )

    assert row.git_sha == "unknown"
    assert row.git_dirty is None
    assert len(read(path)) == 1


def test_hl_registry_resolves_git_sha_when_available(tmp_path) -> None:
    """In this repo the SHA resolves to a real hex string and a boolean dirty flag."""
    path = tmp_path / "experiments.jsonl"

    row = append(
        path, _params(), in_sample_sharpe=None, oos_fold_sharpes=[0.5], n_trades=10
    )

    assert row.git_sha != "unknown"
    assert len(row.git_sha) == 40
    assert isinstance(row.git_dirty, bool)


def test_hl_registry_timestamp_is_iso8601_utc(tmp_path) -> None:
    from datetime import datetime, timezone

    row = _append(tmp_path / "experiments.jsonl", _params())

    parsed = datetime.fromisoformat(row.timestamp)
    assert parsed.utcoffset() == timezone.utc.utcoffset(None)


def test_hl_fold_sharpe_slices_test_indices() -> None:
    """The fold's Sharpe is sharpe_ratio over the test-index slice of the net-R series."""
    net_r = [1.0, 2.0, 3.0, 4.0]
    fold = CPCVFold(test_indices=(1, 3), train_indices=(0, 2), test_groups=(1,))

    result = fold_sharpe(net_r, fold)

    assert result == pytest.approx(sharpe_ratio([2.0, 4.0]))
    assert result == pytest.approx(3.0 / (2.0 ** 0.5))


@pytest.mark.parametrize(
    "net_r, test_indices",
    [
        ([1.0, 2.0, 3.0], (0,)),          # n < 2
        ([1.0, 1.0, 1.0], (0, 1, 2)),     # zero variance
    ],
)
def test_hl_fold_sharpe_degenerate_slice_returns_none(net_r, test_indices) -> None:
    fold = CPCVFold(
        test_indices=test_indices,
        train_indices=tuple(i for i in range(len(net_r)) if i not in test_indices),
        test_groups=(0,),
    )

    assert fold_sharpe(net_r, fold) is None


def test_hl_registry_never_references_canonical_db() -> None:
    """The ledger modules must not reach the canonical data/hl_trading.db."""
    for module in (experiment_registry, fold_sharpe_module):
        assert "hl_trading" not in Path(module.__file__).read_text(encoding="utf-8")
