"""MAE/MFE must include the bar that closed the trade (Snag #59).

``_sample_excursion`` was called only on bars the position SURVIVED: both exit
paths early-return the moment ``resolve_bar_exit`` produces a fill, so the bar
carrying the worst (or best) price the trade ever saw was dropped from the
excursion record. A LONG entered at 50000 whose exit bar runs ``open 49000 /
low 48000`` booked ``mae_R = 0.0`` against a true worst excursion of −13.3R.

This never touched ``net`` — excursions are reported, never traded on — so it is
not a promotion-safety defect. It matters because ``mae_R``/``mfe_R`` are the
inputs to any MAE-based stop study, target-geometry screen, or RESEARCH-001
meta-label feature, and a systematically truncated distribution silently biases
every one of them toward "the stop was never threatened".

``ohlc-threshold-v2`` amplified it: gapped exits fill materially worse, and the
excursion that produced them is exactly what was being dropped.

The last class here is the one that must not regress. ``_advance_breakeven``
READS ``pos.mfe_px``, so excursion is not purely observational — sampling it
earlier in the bar could in principle arm the breakeven stop a bar early and
move a real exit. It cannot, because every exit path returns before
``_advance_breakeven`` runs; ``TestSamplingTheExitBarDoesNotMoveAnExit`` pins
that as behaviour rather than leaving it as an argument.
"""

from __future__ import annotations

import pytest

from tests.unit.backtest_position_driver import ENTRY, LONG_STOP, R_DIST, SHORT_STOP, drive_position
from domain.types import Side


class TestTheExitBarCountsTowardMae:
    def test_a_gapped_stop_books_the_exit_bars_low(self) -> None:
        """The snag's own reproduction: entry 50000, exit bar open 49000 / low 48000.

        The gap fills at the adverse open (49000) under v2, but the bar ran on to
        48000 — 13.3R against a 150-point R. Booking 0.0 there tells an MAE study
        the trade was never threatened.
        """
        row = drive_position(
            side=Side.LONG,
            stop_px=LONG_STOP,
            bars=((49_000.0, 49_100.0, 48_000.0, 48_500.0),),
        )

        assert row["exit_reason"] == "stop_hit"
        assert row["mae_R"] == pytest.approx(-2_000.0 / R_DIST)

    def test_a_short_books_the_exit_bars_high(self) -> None:
        """Mirror image — a SHORT's adverse excursion is the bar's HIGH."""
        row = drive_position(
            side=Side.SHORT,
            stop_px=SHORT_STOP,
            bars=((51_000.0, 52_000.0, 50_900.0, 51_500.0),),
        )

        assert row["exit_reason"] == "stop_hit"
        assert row["mae_R"] == pytest.approx(-2_000.0 / R_DIST)

    def test_the_exit_bar_extends_an_excursion_earlier_bars_started(self) -> None:
        """Multi-bar: the worst point must win even when it lands on the last bar.

        Bar 0 survives with a −1.0R dip; bar 1 gaps through the stop and runs to
        48000. Booking bar 0's dip and stopping there understates the trade by
        more than 12R.
        """
        row = drive_position(
            side=Side.LONG,
            stop_px=LONG_STOP,
            bars=(
                (50_000.0, 50_050.0, 49_860.0, 49_950.0),
                (49_000.0, 49_100.0, 48_000.0, 48_500.0),
            ),
        )

        assert row["mae_R"] == pytest.approx(-2_000.0 / R_DIST)


class TestTheExitBarCountsTowardMfe:
    def test_a_spike_on_the_stop_bar_is_not_discarded(self) -> None:
        """One bar that runs +6.7R in favour and then closes the trade at the stop.

        This is the shape that most distorts a target-geometry screen: the trade
        reads as though it never went anywhere, when in fact it reached 6.7R
        before reversing.
        """
        row = drive_position(
            side=Side.LONG,
            stop_px=LONG_STOP,
            bars=((50_000.0, 51_000.0, 49_800.0, 49_850.0),),
        )

        assert row["exit_reason"] == "stop_hit"
        assert row["mfe_R"] == pytest.approx(1_000.0 / R_DIST)

    def test_a_laddered_exit_bar_counts_too(self) -> None:
        """The ladder path samples from the same site, so it must behave the same.

        Two rungs sit at 50300/50600; the bar reaches 50700 and then collapses to
        49800, taking the remainder out at the stop the ratchet installed. Both
        extremes belong to the trade's path.
        """
        row = drive_position(
            side=Side.LONG,
            stop_px=LONG_STOP,
            tp_targets_px=(50_300.0, 50_600.0),
            tp_fractions=(0.4, 0.4),
            bars=((50_100.0, 50_700.0, 49_800.0, 49_900.0),),
        )

        assert row["mfe_R"] == pytest.approx(700.0 / R_DIST)
        assert row["mae_R"] == pytest.approx(-200.0 / R_DIST)


class TestSamplingTheExitBarDoesNotMoveAnExit:
    """``_advance_breakeven`` reads ``mfe_px``, so this fix has to prove itself
    inert on the execution path, not merely assert it in a docstring.

    On a bar the position survives, the excursion was already sampled before
    ``_advance_breakeven`` ran, so moving the sample earlier changes nothing. On
    a bar that exits, ``_advance_breakeven`` is never reached. These pin both
    halves: the breakeven stop must arm on exactly the bar whose high first
    reaches 1.0R, and not one bar sooner.
    """

    _ARMS_ON_BAR_1 = (
        (50_000.0, 50_100.0, 49_900.0, 50_050.0),  # +0.67R — below the trigger
        (50_050.0, 50_200.0, 50_010.0, 50_150.0),  # +1.33R — arms, low clears entry
        (50_150.0, 50_180.0, 49_990.0, 50_000.0),  # dips through entry — fires
    )

    def test_breakeven_arms_on_the_bar_that_reaches_one_r(self) -> None:
        row = drive_position(
            side=Side.LONG,
            stop_px=LONG_STOP,
            breakeven_enabled=True,
            breakeven_at_r=1.0,
            bars=self._ARMS_ON_BAR_1,
        )

        assert row["_stop_px_by_bar"][0] == pytest.approx(LONG_STOP)
        assert row["_stop_px_by_bar"][1] == pytest.approx(ENTRY)

    def test_the_breakeven_stop_takes_the_trade_on_the_expected_bar(self) -> None:
        row = drive_position(
            side=Side.LONG,
            stop_px=LONG_STOP,
            breakeven_enabled=True,
            breakeven_at_r=1.0,
            bars=self._ARMS_ON_BAR_1,
        )

        assert row["exit_reason"] == "breakeven_stop"
        assert row["_exit_bar_index"] == 2
        assert row["exit_px"] == pytest.approx(ENTRY)
