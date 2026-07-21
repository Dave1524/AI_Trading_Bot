"""Exit TIMING pinned by behaviour, not by the golden byte file (Snag #60).

Mutation evidence from the PR-25 review: firing the time stop one bar late was
caught by EXACTLY ONE test in the whole suite —
``test_golden_traces_match_byte_for_byte``. Run the documented regeneration
entry point and the bug installs itself as the new baseline with the suite fully
green. The semantic invariants in ``TestGoldenDataObeysTheConservativePolicy``
constrain fill PRICES and leg counts; none of them constrains WHEN an exit fires.

The fee/fill-price class is already protected — ``_oracle_net_usd`` is an
independent reimplementation and still fails a halved exit fee in 8 tests — but
the oracle takes legs as hand-written INPUT, so it is structurally blind to
timing. A golden file that is regenerated from the code it is meant to check can
only ever pin timing until someone regenerates it.

These tests take the bar sequence as the input and the exit bar as the output,
so no regeneration can launder them.

``time_stop_bars`` is checked at TWO sites — ``_manage_open`` for a plain
position and ``_manage_ladder`` for a laddered one. Every case here is
parametrized across both, so a fix applied to one site and missed at the other
fails red rather than passing on the path the fixture happened to take.
"""

from __future__ import annotations

import pytest

from tests.unit.backtest_position_driver import LONG_STOP, SHORT_STOP, drive_position
from domain.types import Side

_TIME_STOP_BARS = 3

# Neither path touches 49_850 (LONG stop) or 50_150 (SHORT stop), and the ladder
# rungs sit far out of reach, so the time stop is the only exit available.
_QUIET_BARS = (
    (50_000.0, 50_100.0, 49_900.0, 50_050.0),
    (50_050.0, 50_120.0, 49_950.0, 50_000.0),
    (50_000.0, 50_080.0, 49_910.0, 49_990.0),  # bars_held reaches 3 here
    (49_990.0, 50_060.0, 49_920.0, 50_010.0),
    (50_010.0, 50_090.0, 49_930.0, 50_040.0),
)

_UNREACHABLE_RUNGS = {"tp_targets_px": (55_000.0, 56_000.0), "tp_fractions": (0.4, 0.4)}

_BOTH_PATHS = pytest.mark.parametrize(
    "extra",
    [pytest.param({}, id="plain"), pytest.param(_UNREACHABLE_RUNGS, id="ladder")],
)


@_BOTH_PATHS
def test_the_time_stop_fires_on_the_nth_bar_not_the_n_plus_first(extra: dict) -> None:
    """``bars_held >= time_stop_bars`` — the boundary, stated as a bar index.

    With ``time_stop_bars=3`` the position must close on bar index 2, the third
    bar it has been held through. Relaxing the comparison to ``>`` moves the exit
    to bar 3; two more bars follow it in the fixture, so the mutant closes
    normally rather than falling out to the end-of-data flush, and this
    assertion is what distinguishes them.
    """
    row = drive_position(
        side=Side.LONG,
        stop_px=LONG_STOP,
        bars=_QUIET_BARS,
        time_stop_bars=_TIME_STOP_BARS,
        **extra,
    )

    assert row["exit_reason"] == "time_stop"
    assert row["_exit_bar_index"] == _TIME_STOP_BARS - 1


@_BOTH_PATHS
def test_the_time_stop_closes_at_that_bars_close(extra: dict) -> None:
    """The exit PRICE identifies the bar independently of the timestamp, so a
    change that re-stamps the exit time cannot quietly satisfy the test above."""
    row = drive_position(
        side=Side.LONG,
        stop_px=LONG_STOP,
        bars=_QUIET_BARS,
        time_stop_bars=_TIME_STOP_BARS,
        **extra,
    )

    assert row["exit_px"] == pytest.approx(_QUIET_BARS[_TIME_STOP_BARS - 1][3])


@_BOTH_PATHS
def test_a_disabled_time_stop_lets_the_position_run_to_the_end(extra: dict) -> None:
    """``time_stop_bars=0`` disables it. Without this, a mutant that fires the
    time stop unconditionally still satisfies the boundary assertions above."""
    row = drive_position(
        side=Side.LONG,
        stop_px=LONG_STOP,
        bars=_QUIET_BARS,
        time_stop_bars=0,
        **extra,
    )

    assert row["exit_reason"] != "time_stop"
    assert row["_survived_every_bar"] is True


@_BOTH_PATHS
def test_a_short_times_out_on_the_same_bar_as_a_long(extra: dict) -> None:
    """The rule is a bar count, not a direction — pinned so a side-conditional
    regression cannot hide on the path the other fixtures do not take."""
    row = drive_position(
        side=Side.SHORT,
        stop_px=SHORT_STOP,
        bars=_QUIET_BARS,
        time_stop_bars=_TIME_STOP_BARS,
        **({} if not extra else {"tp_targets_px": (45_000.0, 44_000.0), "tp_fractions": (0.4, 0.4)}),
    )

    assert row["exit_reason"] == "time_stop"
    assert row["_exit_bar_index"] == _TIME_STOP_BARS - 1
