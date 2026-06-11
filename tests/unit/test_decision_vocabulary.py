"""Unit tests for the canonical decision vocabulary (domain.decision_vocabulary).

Pure-domain module — runs under ``make test-unit`` (the name does not match the
``-k test_hl`` selector of ``make test-hl``), which is correct: the vocabulary is
shared, not HL-specific.
"""

from __future__ import annotations

import pytest

from domain.decision_vocabulary import (
    EventKind,
    EventLevel,
    REASONS,
    ReasonCode,
    reason_code_for_exit,
)


def test_event_kind_values_are_the_full_union():
    assert {kind.value for kind in EventKind} == {
        "signal",
        "entry",
        "exit",
        "protect",
        "reject",
        "suppress",
        "order",
        "system",
    }


def test_every_reason_code_has_meta():
    missing = [code.value for code in ReasonCode if code not in REASONS]
    assert not missing, f"codes without REASONS meta: {missing}"


def test_no_orphan_meta_entries():
    assert set(REASONS) == set(ReasonCode)


def test_reason_code_prefix_matches_kind():
    # The ``domain.code`` convention: the dotted prefix names the kind.
    for code, meta in REASONS.items():
        prefix = code.value.split(".", 1)[0]
        assert prefix == meta.kind.value, f"{code.value} prefix != kind {meta.kind.value}"


def test_meta_level_is_always_an_event_level():
    for code, meta in REASONS.items():
        assert isinstance(meta.level, EventLevel), code.value


@pytest.mark.parametrize(
    "exit_reason,expected",
    [
        ("stop_hit", ReasonCode.EXIT_STOP_HIT),
        ("breakeven_stop", ReasonCode.EXIT_BREAKEVEN_STOP),
        ("target_hit", ReasonCode.EXIT_TARGET_HIT),
        ("time_stop", ReasonCode.EXIT_TIME_STOP),
        ("reversal_signal", ReasonCode.EXIT_REVERSAL),
        ("flatten", ReasonCode.EXIT_FLATTEN),
        # Slice C ships the manual-close emitter (Phase 3 write path).
        ("manual_close", ReasonCode.EXIT_MANUAL),
    ],
)
def test_reason_code_for_exit_maps_every_emitted_string(exit_reason, expected):
    assert reason_code_for_exit(exit_reason) == expected


@pytest.mark.parametrize(
    "code,level",
    [
        (ReasonCode.EXIT_TARGET_HIT, EventLevel.SUCCESS),
        (ReasonCode.EXIT_STOP_HIT, EventLevel.WARN),
        (ReasonCode.EXIT_BREAKEVEN_STOP, EventLevel.INFO),
        (ReasonCode.EXIT_TIME_STOP, EventLevel.INFO),
        (ReasonCode.EXIT_REVERSAL, EventLevel.INFO),
        (ReasonCode.EXIT_FLATTEN, EventLevel.ERROR),
        (ReasonCode.EXIT_TRAIL_STOP, EventLevel.WARN),
        (ReasonCode.EXIT_MANUAL, EventLevel.INFO),
        (ReasonCode.EXIT_INVALIDATION, EventLevel.WARN),
    ],
)
def test_exit_code_levels_match_spec(code, level):
    assert REASONS[code].level == level


@pytest.mark.parametrize("unknown", ["", "wat", "STOP_HIT", "stop"])
def test_reason_code_for_exit_unknown_is_none(unknown):
    # Unknown strings are omitted (event dropped), never raise.
    assert reason_code_for_exit(unknown) is None
