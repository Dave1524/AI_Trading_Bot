"""Direct unit tests for the shared ratchet pure functions (North Star M0.3).

Extracted from the live executor (``_maybe_ratchet_stop``/``_is_runner_phase``)
so the backtest can replay the IDENTICAL rung-selection + runner-phase
decisions. Round numbers mirror ``tests/unit/test_hl_executor_tranches.py``:
entry 50_000, TP1 50_300, TP2 50_600, TP3 50_900, TP4 51_200 (LONG); SHORT
mirrors down from 50_000.
"""

from __future__ import annotations

import pytest

from domain.types import Side
from exits.ratchet import is_runner_phase, next_ratchet_stop_px

ENTRY = 50_000.0
LONG_TARGETS = (50_300.0, 50_600.0, 50_900.0, 51_200.0)
SHORT_TARGETS = (49_700.0, 49_400.0)


class TestNextRatchetStopPx:
    def test_no_fills_returns_none(self):
        assert next_ratchet_stop_px(ENTRY, LONG_TARGETS, 0, Side.LONG) is None

    def test_tp1_fill_ratchets_to_entry_exactly(self):
        assert next_ratchet_stop_px(ENTRY, LONG_TARGETS, 1, Side.LONG) == pytest.approx(ENTRY)

    def test_tp2_fill_ratchets_to_tp1(self):
        rung = next_ratchet_stop_px(ENTRY, LONG_TARGETS, 2, Side.LONG)
        assert rung == pytest.approx(LONG_TARGETS[0])

    def test_tp3_fill_ratchets_to_tp2(self):
        rung = next_ratchet_stop_px(ENTRY, LONG_TARGETS, 3, Side.LONG)
        assert rung == pytest.approx(LONG_TARGETS[1])

    def test_tp4_fill_ratchets_to_tp3(self):
        rung = next_ratchet_stop_px(ENTRY, LONG_TARGETS, 4, Side.LONG)
        assert rung == pytest.approx(LONG_TARGETS[2])

    def test_short_side_same_index_selection(self):
        assert next_ratchet_stop_px(ENTRY, SHORT_TARGETS, 1, Side.SHORT) == pytest.approx(ENTRY)
        rung = next_ratchet_stop_px(ENTRY, SHORT_TARGETS, 2, Side.SHORT)
        assert rung == pytest.approx(SHORT_TARGETS[0])


class TestIsRunnerPhase:
    def test_no_ladder_is_never_runner_phase(self):
        assert is_runner_phase((), 0, 1.0, 1e-9) is False

    def test_pending_rung_is_not_runner_phase(self):
        assert is_runner_phase(LONG_TARGETS[:2], 1, 0.012, 1e-9) is False

    def test_ladder_exhausted_with_size_is_runner_phase(self):
        assert is_runner_phase(LONG_TARGETS[:2], 2, 0.004, 1e-9) is True

    def test_ladder_exhausted_dust_only_is_not_runner_phase(self):
        assert is_runner_phase(LONG_TARGETS[:2], 2, 1e-10, 1e-9) is False

    def test_ladder_exhausted_size_exactly_at_dust_is_not_runner_phase(self):
        assert is_runner_phase(LONG_TARGETS[:2], 2, 1e-9, 1e-9) is False
