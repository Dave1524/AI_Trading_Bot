"""A run whose declared interval contradicts the strategy's registered cadence
REFUSES at startup (HL PR-28 / Snag #57 part 1).

``hl_range_reversion`` registers ``bar_interval="1d"``; ``--source archive``
defaults to ``1m``. Running the two together produced 75 trades in a single day
at a 97.33% win rate and +$6,682 on $10k — a pure cadence artifact, with no
warning anywhere. This is the same "manufactures an edge that isn't there"
failure the fill-model work exists to prevent, reached by a different route.

The refusal reuses the ``_validate_strategy`` fail-early seam: it must land
BEFORE a ``backtest_runs`` manifest is minted, so an impossible run leaves no
row claiming to be a result. An explicit override flag is acceptable; silence is
not.
"""

from __future__ import annotations

import os
import sys

import pytest

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, _REPO_ROOT)

from scripts import run_backtest as rb_mod  # noqa: E402

from storage.database import DatabaseManager  # noqa: E402

# Registered cadences the guard reconciles against (strategy.registry):
# hl_range_reversion / hl_ewmac / hl_v_reversal = 1d; the rest = 1m.
_DAILY_STRATEGY = "hl_range_reversion"
_MINUTE_STRATEGY = "hl_mean_reversion"


def test_declared_interval_contradicting_registered_cadence_is_refused() -> None:
    """1d-registered strategy replayed at 1m → an operator-facing refusal."""
    error = rb_mod._validate_interval(_DAILY_STRATEGY, "1m")

    assert error is not None
    assert _DAILY_STRATEGY in error
    assert "1d" in error and "1m" in error


def test_matching_interval_passes() -> None:
    """Agreement is silent — the guard only speaks up on a contradiction."""
    assert rb_mod._validate_interval(_DAILY_STRATEGY, "1d") is None
    assert rb_mod._validate_interval(_MINUTE_STRATEGY, "1m") is None


def test_refusal_names_the_override_flag() -> None:
    """The message must say how to proceed deliberately, not just that it stopped.

    A refusal an operator cannot act on becomes a refusal they route around.
    """
    error = rb_mod._validate_interval(_DAILY_STRATEGY, "1m")

    assert "--allow-interval-mismatch" in error


def test_override_flag_permits_the_mismatch() -> None:
    """An EXPLICIT override is allowed — that is the difference from silence."""
    assert rb_mod._validate_interval(_DAILY_STRATEGY, "1m", allow_mismatch=True) is None


def test_main_refuses_before_minting_a_manifest(tmp_path, capsys) -> None:
    """The keystone: exit 1, and NO backtest_runs row for the refused run.

    A manifest minted before the check would leave a 'running' row that no
    completion path ever reaches — indistinguishable from a crashed run, and
    counted by anything that scans the table.
    """
    db_path = tmp_path / "refused.db"

    code = rb_mod.main([
        "--strategy", _DAILY_STRATEGY,
        "--source", "archive",          # defaults to 1m, contradicting 1d
        "--symbols", "BTC",
        "--start", "2026-03-22",
        "--end", "2026-03-22",
        "--db", str(db_path),
    ])

    assert code == 1
    assert "ERROR" in capsys.readouterr().out
    # No DB file at all is the strongest form of "no manifest": the refusal
    # landed before DatabaseManager was even constructed.
    if db_path.exists():
        db = DatabaseManager(str(db_path))
        rows = db.execute(
            "SELECT COUNT(*) AS n FROM sqlite_master "
            "WHERE type='table' AND name='backtest_runs'"
        ).fetchone()
        assert int(rows["n"]) == 0


def test_unknown_strategy_still_refused_first(capsys) -> None:
    """The interval guard must not displace the existing unknown-strategy check.

    Order matters: an unknown setup_id has no registered cadence to compare
    against, so reconciling first would raise a confusing KeyError instead of
    the operator-facing 'unknown --strategy' message.
    """
    code = rb_mod.main([
        "--strategy", "hl_does_not_exist",
        "--source", "yahoo",
        "--symbols", "BTC-USD",
        "--start", "2024-01-01",
        "--end", "2024-02-01",
    ])

    assert code == 1
    assert "unknown --strategy" in capsys.readouterr().out
