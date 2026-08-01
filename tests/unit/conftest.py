"""Shared unit-test fixtures — pytest auto-discovers this file."""

import pytest

#: The revision every backtest run records unless a test says otherwise.
#: Assert against ``os.environ["HL_CODE_REVISION"]`` rather than re-deriving it,
#: so there is exactly one source for the value.
PINNED_CODE_REVISION = "testrev0"


@pytest.fixture(autouse=True)
def _pin_code_revision(monkeypatch):
    """Keep real git out of the unit suite's outcome.

    ``backtest.run_manifest.code_revision()`` otherwise shells out to
    ``git rev-parse`` + ``git status --porcelain`` on every
    ``PipelineBacktester.run()`` — ~21 call sites, two subprocesses each. That is
    ambient state, and ambient-state tests INVERT under mutation testing: editing
    a source file dirties the tree, so a revision-dependent assertion flips green
    exactly when mutation evidence is being trusted most (DOC-009 [2026-07-19],
    trap #5 — a test that had already been bitten this way once).

    Tests that need a different revision (or the real resolution logic) call
    ``monkeypatch.setenv``/``delenv`` in their own body, which runs after this
    fixture and therefore wins.
    """
    monkeypatch.setenv("HL_CODE_REVISION", PINNED_CODE_REVISION)


# ``_bypass_jwt`` lives in the root ``tests/conftest.py`` — one owner for all three
# test trees. It was duplicated here and in tests/integration/ until 2026-08-01,
# and tests/e2e/ never got the copy at all.
