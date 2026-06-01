"""Unit tests for the shared HL data-staleness gate (issue #15)."""

from __future__ import annotations

import os
import sys
from unittest.mock import MagicMock

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "src"))

from agents.staleness_gate import is_data_fresh
from redis_layer.keys import system_data_stale


@pytest.mark.parametrize(
    "stale_val,expected",
    [
        ("1", False),  # explicit stale -> halt
        ("0", True),  # explicit fresh -> proceed
        (None, True),  # key unset (cold start) -> proceed
        ("", True),  # any non-"1" value -> proceed
    ],
)
def test_is_data_fresh_reads_flag(stale_val, expected):
    ops = MagicMock()
    ops.string_get.return_value = stale_val
    assert is_data_fresh(ops) is expected
    ops.string_get.assert_called_once_with(system_data_stale())


def test_is_data_fresh_fails_safe_on_read_error():
    ops = MagicMock()
    ops.string_get.side_effect = RuntimeError("redis down")
    # Any failure -> HALT: the error is swallowed and the gate reports not-fresh.
    assert is_data_fresh(ops) is False
