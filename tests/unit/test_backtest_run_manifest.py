"""Unit tests for the P2 backtest-run manifest + repository (HL PR-25 slice 1).

TDD per the amended brief: pure canonical hashing first, then the run state
machine (start/complete/fail/load/load_completed) against a
``DatabaseManager(":memory:")``. Test 5 (mismatched counts) is the one real proof
that reconciliation is enforced — P0 embeds ``run_id`` in every ``trade_id``, so
``INSERT OR IGNORE`` essentially never drops a row in practice; a passing reconcile
via the pipeline alone would prove nothing.
"""

from __future__ import annotations

import sqlite3
import subprocess

import pytest

from backtest import run_manifest, run_metrics
from backtest.run_manifest import (
    BacktestRunError,
    BacktestRunManifest,
    BacktestSourceProvenance,
    RunNotCompletedError,
    canonical_json,
    code_revision,
    config_hash,
)
from storage import backtest_run_repo, hl_fills_repo
from storage.database import DatabaseManager


@pytest.fixture
def db() -> DatabaseManager:
    database = DatabaseManager(":memory:")
    # initialize_backtest_runs's idx_hl_journal_run_id index targets hl_trade_journal,
    # so that table must exist first — mirrors the real caller order in
    # PipelineBacktester._reset() (hl_fills_repo.initialize_journal, then
    # backtest_run_repo.initialize_backtest_runs).
    hl_fills_repo.initialize_journal(database)
    backtest_run_repo.initialize_backtest_runs(database)
    return database


def _manifest(
    run_id: str = "run-1",
    *,
    strategy_id: str = "hl_v_reversal",
    variant: str = "bt_yahoo",
    config: dict | None = None,
    started_at: float = 1_000.0,
) -> BacktestRunManifest:
    cfg = config if config is not None else {"risk_per_trade_pct": 0.005}
    return BacktestRunManifest(
        run_id=run_id,
        strategy_id=strategy_id,
        variant=variant,
        provenance=BacktestSourceProvenance(source="StaticSource", parameters={}),
        config=cfg,
        config_sha256=config_hash(cfg),
        code_revision="abc1234",
        execution_model_version="ohlc-threshold-v0",
        started_at=started_at,
    )


def _complete(
    database: DatabaseManager,
    run_id: str,
    *,
    expected: int = 0,
    persisted: int = 0,
    digest: str = "digest",
    event_count: int = 0,
    flags: dict | None = None,
) -> None:
    backtest_run_repo.complete(
        database,
        run_id,
        expected_trade_count=expected,
        persisted_trade_count=persisted,
        event_digest=digest,
        event_count=event_count,
        assumption_flags=flags or {},
        observed_bar_ms=60_000,
    )


# ------------------------------------------------------------------
# 1. canonical_json / config_hash — pure, no DB
# ------------------------------------------------------------------


def test_config_hash_same_dict_different_key_order_is_identical() -> None:
    a = {"b": 2, "a": 1, "nested": {"y": 2, "x": 1}}
    b = {"a": 1, "nested": {"x": 1, "y": 2}, "b": 2}
    assert config_hash(a) == config_hash(b)


def test_config_hash_one_changed_value_differs() -> None:
    a = {"a": 1, "b": 2}
    b = {"a": 1, "b": 3}
    assert config_hash(a) != config_hash(b)


def test_canonical_json_sorts_keys_deterministically() -> None:
    assert canonical_json({"z": 1, "a": 2}) == canonical_json({"a": 2, "z": 1})
    assert canonical_json({"a": 2, "z": 1}) == '{"a":2,"z":1}'


# ------------------------------------------------------------------
# 2. start -> load
# ------------------------------------------------------------------


def test_start_inserts_running_and_load_returns_it(db: DatabaseManager) -> None:
    manifest = _manifest("run-2")
    backtest_run_repo.start(db, manifest)

    record = backtest_run_repo.load(db, "run-2")

    assert record is not None
    assert record.status == "running"
    assert record.manifest.config_sha256 == manifest.config_sha256
    assert record.manifest.strategy_id == "hl_v_reversal"
    assert record.finished_at is None
    assert record.event_digest is None
    assert record.expected_trade_count is None
    assert record.persisted_trade_count is None


def test_load_returns_none_for_unknown_run_id(db: DatabaseManager) -> None:
    assert backtest_run_repo.load(db, "does-not-exist") is None


# ------------------------------------------------------------------
# 3. duplicate run_id is immutable
# ------------------------------------------------------------------


def test_start_duplicate_run_id_raises(db: DatabaseManager) -> None:
    manifest = _manifest("run-3")
    backtest_run_repo.start(db, manifest)

    with pytest.raises(sqlite3.IntegrityError):
        backtest_run_repo.start(db, manifest)


# ------------------------------------------------------------------
# 4. complete
# ------------------------------------------------------------------


def test_complete_sets_completed_with_counts_digest_flags(db: DatabaseManager) -> None:
    backtest_run_repo.start(db, _manifest("run-4"))

    _complete(
        db, "run-4",
        expected=2, persisted=2, digest="deadbeef", event_count=42,
        flags={"same_bar_ambiguity": 1},
    )

    record = backtest_run_repo.load(db, "run-4")
    assert record.status == "completed"
    assert record.finished_at is not None
    assert record.expected_trade_count == 2
    assert record.persisted_trade_count == 2
    assert record.event_digest == "deadbeef"
    assert record.event_count == 42
    assert record.assumption_flags == {"same_bar_ambiguity": 1}


# ------------------------------------------------------------------
# 5. count mismatch — the one real proof (see module docstring)
# ------------------------------------------------------------------


def test_complete_with_mismatched_counts_raises_and_leaves_row_running(
    db: DatabaseManager,
) -> None:
    backtest_run_repo.start(db, _manifest("run-5"))

    with pytest.raises(BacktestRunError):
        _complete(db, "run-5", expected=3, persisted=2)

    record = backtest_run_repo.load(db, "run-5")
    assert record.status == "running"
    assert record.finished_at is None


# ------------------------------------------------------------------
# 6. complete guard: unknown / already-completed / failed
# ------------------------------------------------------------------


def test_complete_unknown_run_id_raises(db: DatabaseManager) -> None:
    with pytest.raises(BacktestRunError):
        _complete(db, "does-not-exist")


def test_complete_already_completed_run_raises(db: DatabaseManager) -> None:
    backtest_run_repo.start(db, _manifest("run-6a"))
    _complete(db, "run-6a")

    with pytest.raises(BacktestRunError):
        _complete(db, "run-6a", digest="second-attempt")


def test_complete_failed_run_raises(db: DatabaseManager) -> None:
    backtest_run_repo.start(db, _manifest("run-6b"))
    backtest_run_repo.fail(db, "run-6b", "boom")

    with pytest.raises(BacktestRunError):
        _complete(db, "run-6b")


# ------------------------------------------------------------------
# 7. fail
# ------------------------------------------------------------------


def test_fail_records_failed_with_error_summary(db: DatabaseManager) -> None:
    backtest_run_repo.start(db, _manifest("run-7"))

    backtest_run_repo.fail(db, "run-7", "ValueError: corrupt gzip")

    record = backtest_run_repo.load(db, "run-7")
    assert record.status == "failed"
    assert record.finished_at is not None
    assert record.error_summary == "ValueError: corrupt gzip"


def test_fail_unknown_run_id_raises(db: DatabaseManager) -> None:
    with pytest.raises(BacktestRunError):
        backtest_run_repo.fail(db, "does-not-exist", "boom")


def test_fail_already_completed_run_raises(db: DatabaseManager) -> None:
    backtest_run_repo.start(db, _manifest("run-7b"))
    _complete(db, "run-7b")

    with pytest.raises(BacktestRunError):
        backtest_run_repo.fail(db, "run-7b", "too late")


# ------------------------------------------------------------------
# 8. load_completed fail-closed
# ------------------------------------------------------------------


def test_load_completed_raises_for_unknown_run(db: DatabaseManager) -> None:
    with pytest.raises(RunNotCompletedError):
        backtest_run_repo.load_completed(db, "nope")


def test_load_completed_raises_for_running_run(db: DatabaseManager) -> None:
    backtest_run_repo.start(db, _manifest("run-8b"))
    with pytest.raises(RunNotCompletedError):
        backtest_run_repo.load_completed(db, "run-8b")


def test_load_completed_raises_for_failed_run(db: DatabaseManager) -> None:
    backtest_run_repo.start(db, _manifest("run-8c"))
    backtest_run_repo.fail(db, "run-8c", "boom")
    with pytest.raises(RunNotCompletedError):
        backtest_run_repo.load_completed(db, "run-8c")


def test_load_completed_returns_record_for_completed_run(db: DatabaseManager) -> None:
    backtest_run_repo.start(db, _manifest("run-8d"))
    _complete(db, "run-8d", expected=1, persisted=1)

    record = backtest_run_repo.load_completed(db, "run-8d")
    assert record.status == "completed"


# ------------------------------------------------------------------
# 9. CHECK constraint on status
# ------------------------------------------------------------------


def test_arbitrary_status_violates_check_constraint(db: DatabaseManager) -> None:
    with pytest.raises(sqlite3.IntegrityError):
        db.execute(
            """
            INSERT INTO backtest_runs
                (run_id, status, strategy_id, variant, source, source_params_json,
                 config_json, config_sha256, code_revision, execution_model_version,
                 started_at, assumption_flags_json)
            VALUES (?, 'bogus', ?, ?, ?, ?, ?, ?, ?, ?, ?, '{}')
            """,
            (
                "run-9", "hl_v_reversal", "bt_yahoo", "StaticSource", "{}",
                "{}", "hash", "abc123", "ohlc-threshold-v0", 1000.0,
            ),
        )


def _fake_git(sha: str, porcelain: str):
    """Stand in for ``_run_git``, dispatching on the argv the real one receives.

    Stubbing the SEAM rather than the function under test is the whole point: a
    test that shells out to real git reads ambient state, and ambient-state tests
    invert under mutation testing — mutating any source file dirties the tree, so
    the test flips green exactly when mutation evidence is being trusted most
    (DOC-009 [2026-07-19], trap #5).
    """

    def _dispatch(args: list[str]) -> str:
        if args[:1] == ["rev-parse"]:
            return sha
        if args[:1] == ["status"]:
            return porcelain
        raise AssertionError(f"unexpected git invocation: {args!r}")

    return _dispatch


class TestCodeRevisionProducesHonestProvenance:
    """``code_revision()`` tested as a PRODUCER, which nothing did before.

    Every ``-dirty`` elsewhere in this suite is a hardcoded fixture string fed to
    a reader — those prove the reader refuses a dirty-LOOKING revision. None of
    them touch this function, so deleting its suffix logic left the whole suite
    green while every dirty build began reporting clean: ``provenance_clean``
    True, the B-DIRTY refusal silent, and a verdict computed off an
    unidentifiable build. The function's own docstring calls the suffix "what
    actually distinguishes them"; that claim is now enforced.
    """

    def test_env_override_short_circuits_before_git_runs(self, monkeypatch) -> None:
        def _must_not_run(args: list[str]) -> str:
            raise AssertionError("git ran despite HL_CODE_REVISION being set")

        monkeypatch.setattr(run_manifest, "_run_git", _must_not_run)
        monkeypatch.setenv("HL_CODE_REVISION", "pinned0")

        assert code_revision() == "pinned0"

    def test_clean_worktree_returns_the_bare_sha(self, monkeypatch) -> None:
        monkeypatch.delenv("HL_CODE_REVISION", raising=False)
        monkeypatch.setattr(run_manifest, "_run_git", _fake_git("abc1234", ""))

        assert code_revision() == "abc1234"

    def test_dirty_worktree_appends_the_dirty_suffix(self, monkeypatch) -> None:
        """The assertion the whole B-DIRTY apparatus rests on."""
        monkeypatch.delenv("HL_CODE_REVISION", raising=False)
        monkeypatch.setattr(run_manifest, "_run_git", _fake_git("abc1234", " M src/x.py"))

        assert code_revision() == "abc1234-dirty"

    def test_the_emitted_dirty_revision_is_one_the_reader_actually_refuses(
        self, monkeypatch
    ) -> None:
        """The producer/consumer bridge — the gap neither side's tests covered.

        The reader is separately proven to reject strings ending in ``-dirty``,
        and the test above proves this function appends one. Neither establishes
        that the string this function EMITS on a dirty tree is a string that
        reader classifies as unclean. Assert the round trip over the real pair.
        """
        monkeypatch.delenv("HL_CODE_REVISION", raising=False)

        monkeypatch.setattr(run_manifest, "_run_git", _fake_git("abc1234", " M src/x.py"))
        assert run_metrics._is_clean_revision(code_revision()) is False

        # The complement, or a reader that refused everything would satisfy the
        # line above just as well.
        monkeypatch.setattr(run_manifest, "_run_git", _fake_git("abc1234", ""))
        assert run_metrics._is_clean_revision(code_revision()) is True

    def test_an_empty_sha_is_unknown_not_a_bare_dirty_marker(self, monkeypatch) -> None:
        monkeypatch.delenv("HL_CODE_REVISION", raising=False)
        monkeypatch.setattr(run_manifest, "_run_git", _fake_git("", " M src/x.py"))

        assert code_revision() == "unknown"
        assert run_metrics._is_clean_revision("unknown") is False

    @pytest.mark.parametrize(
        "failure", [subprocess.SubprocessError("boom"), OSError("no git on PATH")]
    )
    def test_a_git_failure_degrades_to_unknown(self, monkeypatch, failure) -> None:
        def _raise(args: list[str]) -> str:
            raise failure

        monkeypatch.delenv("HL_CODE_REVISION", raising=False)
        monkeypatch.setattr(run_manifest, "_run_git", _raise)

        assert code_revision() == "unknown"
