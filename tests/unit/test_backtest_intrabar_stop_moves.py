"""A stop the bar itself creates must be resolved against that same bar (v2).

``ohlc-threshold-v1`` resolved intrabar ambiguity against the trade, but only for
the stop as it stood at bar OPEN. Every mechanism that MOVES a stop — the ladder
ratchet, the breakeven advance, the Chandelier trail — arms off the current bar's
extreme and only bound from the NEXT bar, so the level the bar itself created was
never tested against that bar's own adverse extreme.

That is a live-vs-harness divergence, not an internal inconsistency. Live
re-checks the stop before the scale-out on every ~1s cycle
(``_exit_on_stop_or_target``), so on a 1d bar live gets ~86,400 looks at the path
where the harness got one, resolved favourably. The divergence GROWS WITH BAR
WIDTH — worst on exactly the HTF re-basing the strategy pivot depends on.

These tests pin the fix by BEHAVIOUR, never by re-deriving the harness's own
arithmetic: each asserts a structural fact (which legs banked, where the final
leg filled, whether the position survived the bar) that differs between v1 and v2.
"""

from __future__ import annotations

from typing import Any

import pytest

from backtest.pipeline_backtester import (
    PipelineBacktester,
    _OpenPosition,
    default_backtest_config,
)
from domain.events import Candle
from domain.types import Side, Timeframe
from exits.chandelier import ChandelierTrail
from storage import hl_fills_repo, journal_repo
from storage.database import DatabaseManager

FEE_BPS = 2.5
SLIP_BPS = 3.5
ENTRY = 50_000.0
R_DIST = 150.0
LONG_STOP = ENTRY - R_DIST  # 49_850
SHORT_STOP = ENTRY + R_DIST  # 50_150
TP1_LONG, TP2_LONG = 50_300.0, 50_600.0
TP1_SHORT, TP2_SHORT = 49_700.0, 49_400.0
SIZE = 0.01

_Bar = tuple[float, float, float, float]  # (open, high, low, close)


def _candle(index: int, bar: _Bar) -> Candle:
    open_px, high, low, close = bar
    return Candle(
        exchange_ts=60_000 + index * 60_000,
        market="BTC",
        timeframe=Timeframe.M1,
        open=open_px,
        high=high,
        low=low,
        close=close,
        volume=10.0,
        trades=0,
    )


def _run(
    *,
    side: Side,
    stop_px: float,
    bars: tuple[_Bar, ...],
    target_px: float | None = None,
    tp_targets_px: tuple[float, ...] = (),
    tp_fractions: tuple[float, ...] = (),
    breakeven_enabled: bool = False,
    atr_1m: float | None = None,
    trail_k: float | None = None,
) -> dict[str, Any]:
    """Drive one position through ``bars`` white-box and return its journal row.

    White-box (``_reset`` + ``_manage_open``) for the same reason the golden
    traces are: ``run()`` mints a uuid4, stamps the wall clock and shells out to
    git, none of which belongs in an exit-policy assertion.
    """
    db = DatabaseManager(":memory:")
    hl_fills_repo.initialize_journal(db)
    config = {
        **default_backtest_config(),
        "taker_fee_bps": FEE_BPS,
        "slippage_bps": SLIP_BPS,
        "chandelier_period": 1,
    }
    bt = PipelineBacktester(config=config, capital_usd=100_000.0, variant="bt_intrabar")
    bt._reset("hl_v_reversal", db)
    bt._pos = _OpenPosition(
        trade_id="BTC-intrabar",
        symbol="BTC",
        side=side,
        setup_id="hl_v_reversal",
        entry_px=ENTRY,
        entry_ts_ms=0,
        size=SIZE,
        initial_stop_px=stop_px,
        r_distance=R_DIST,
        stop_px=stop_px,
        stop_reason="stop_hit",
        target_px=target_px,
        regime="RANGE",
        risk_pct=0.01,
        entry_fee=ENTRY * SIZE * (FEE_BPS / 10_000.0),
        entry_slippage=ENTRY * SIZE * (SLIP_BPS / 10_000.0),
        breakeven_enabled=breakeven_enabled,
        breakeven_at_r=1.0,
        trail=(
            None
            if trail_k is None
            else ChandelierTrail(period=1, k=trail_k, side=side.value)
        ),
        initial_size=SIZE,
        tp_targets_px=tp_targets_px,
        tp_fractions=tp_fractions,
    )

    snapshot: dict[str, Any] = {} if atr_1m is None else {"atr_1m": atr_1m}
    for index, bar in enumerate(bars):
        if bt._pos is None:
            break
        bt._last_close = bar[3]
        bt._last_ts = 60_000 + index * 60_000
        bt._manage_open(_candle(index, bar), snapshot)
    # Read AFTER the loop, not at the top of the next pass — a single-bar
    # scenario has no next pass, so an in-loop check would report every such
    # position as surviving no matter what the policy did.
    survived_every_bar = bt._pos is not None
    if bt._pos is not None:
        bt._flush_open_position()

    rows = journal_repo.get_journal_entries(db)
    assert len(rows) == 1
    row = dict(rows[0])
    db.close()
    row["_leg_fill_pxs"] = [float(r["avg_fill_px"]) for r in bt._rows]
    row["_survived_every_bar"] = survived_every_bar
    row["_assumption_flags"] = dict(bt.assumption_flags)
    return row


# The brief's reproduction: both rungs and the adverse dip inside ONE bar.
# v1 banks TP1 and TP2, ratchets the stop to 50_300 on the way, and lets the
# runner walk out of the bar untested at 2.865R — with gaps=0 ambiguities=0.
_BOTH_RUNGS_AND_A_DIP: _Bar = (50_100.0, 50_700.0, 49_900.0, 50_650.0)


class TestALadderRatchetIsTestedAgainstItsOwnBar:
    def test_tp2_cannot_bank_behind_a_stop_tp1_already_moved(self) -> None:
        """TP1 banks, ratchets the stop to entry, and the dip takes the rest.

        The bar's low (49_900) is below the post-TP1 stop (entry, 50_000) but not
        below the initial stop (49_850). Under v1 the ratcheted level is never
        tested, so TP2 banks too and the runner survives. Under v2 the remainder
        is closed at the level TP1 created, and TP2 never fills.
        """
        row = _run(
            side=Side.LONG,
            stop_px=LONG_STOP,
            tp_targets_px=(TP1_LONG, TP2_LONG),
            tp_fractions=(0.4, 0.4),
            bars=(_BOTH_RUNGS_AND_A_DIP,),
        )
        assert row["_survived_every_bar"] is False
        assert row["exit_reason"] == "ratchet_stop"
        assert int(row["n_exits"]) == 2  # TP1 + the stopped remainder, NOT TP2
        assert row["_leg_fill_pxs"] == [ENTRY]  # the CLOSING leg, at the ratchet
        # The journal's blended exit is the independent witness that TP1 banked
        # at its own limit and the remaining 60% left at entry. Hand-computed
        # from the declared constants, not re-derived from the row.
        assert float(row["exit_px"]) == pytest.approx(0.4 * TP1_LONG + 0.6 * ENTRY)
        assert float(row["realized_R"]) == pytest.approx(0.8)  # (0.4*300 + 0.6*0)/150

    def test_the_short_mirror(self) -> None:
        row = _run(
            side=Side.SHORT,
            stop_px=SHORT_STOP,
            tp_targets_px=(TP1_SHORT, TP2_SHORT),
            tp_fractions=(0.4, 0.4),
            bars=((49_900.0, 50_100.0, 49_300.0, 49_350.0),),
        )
        assert row["_survived_every_bar"] is False
        assert row["exit_reason"] == "ratchet_stop"
        assert int(row["n_exits"]) == 2
        assert row["_leg_fill_pxs"] == [ENTRY]
        assert float(row["exit_px"]) == pytest.approx(0.4 * TP1_SHORT + 0.6 * ENTRY)
        assert float(row["realized_R"]) == pytest.approx(0.8)

    def test_the_fixture_lands_on_the_reviews_strictest_reading(self) -> None:
        """The review priced this exact bar three ways (PR-27 brief):

        harness-as-shipped 2.865R · dip-one-bar-later 2.398R · strictest 0.400R.
        v2 must produce the strictest, and must NOT report the run clean —
        ``gaps=0 ambiguities=0`` on a fully-affected run is what made this
        invisible.
        """
        row = _run(
            side=Side.LONG,
            stop_px=LONG_STOP,
            tp_targets_px=(TP1_LONG, TP2_LONG),
            tp_fractions=(0.4, 0.4),
            bars=(_BOTH_RUNGS_AND_A_DIP,),
        )
        assert float(row["net_realized_R"]) == pytest.approx(0.400, abs=0.001)
        assert row["_assumption_flags"]["same_bar_ambiguities"] == 1

    def test_a_banked_rung_is_never_retroactively_unbanked(self) -> None:
        """AC2: what changes is whether the REMAINDER survives, not the fill."""
        row = _run(
            side=Side.LONG,
            stop_px=LONG_STOP,
            tp_targets_px=(TP1_LONG, TP2_LONG),
            tp_fractions=(0.4, 0.4),
            bars=(_BOTH_RUNGS_AND_A_DIP,),
        )
        # Blended above entry ⇒ a rung banked; below TP1 ⇒ the rest left worse.
        assert ENTRY < float(row["exit_px"]) < TP1_LONG
        assert float(row["realized_R"]) > 0.0  # the banked tranche still counts

    def test_the_conservative_read_is_strictly_worse_than_the_v1_read(self) -> None:
        """Pins the DIRECTION of the correction without re-deriving the harness.

        The same bar, minus the dip, is the run where nothing adverse happened.
        v2's answer for the dip bar must be strictly worse than that — under v1
        the two were indistinguishable, which is the whole defect.
        """
        with_dip = _run(
            side=Side.LONG,
            stop_px=LONG_STOP,
            tp_targets_px=(TP1_LONG, TP2_LONG),
            tp_fractions=(0.4, 0.4),
            bars=(_BOTH_RUNGS_AND_A_DIP,),
        )
        without_dip = _run(
            side=Side.LONG,
            stop_px=LONG_STOP,
            tp_targets_px=(TP1_LONG, TP2_LONG),
            tp_fractions=(0.4, 0.4),
            bars=((50_100.0, 50_700.0, 50_050.0, 50_650.0),),
        )
        assert float(with_dip["net_realized_R"]) < float(without_dip["net_realized_R"])


class TestABreakevenStopIsTestedAgainstItsOwnBar:
    def test_a_breakeven_armed_and_breached_in_one_bar_exits_that_bar(self) -> None:
        """MFE arms breakeven off this bar's high; this bar's low is below entry.

        v1 armed the stop and let the bar close anyway. The ordering inside the
        bar is unknowable, so R3 doctrine resolves it against the trade.
        """
        row = _run(
            side=Side.LONG,
            stop_px=LONG_STOP,
            target_px=51_000.0,
            breakeven_enabled=True,
            bars=((50_000.0, 50_200.0, 49_950.0, 50_150.0),),
        )
        assert row["_survived_every_bar"] is False
        assert row["exit_reason"] == "breakeven_stop"
        assert row["_leg_fill_pxs"] == [ENTRY]

    def test_the_short_mirror(self) -> None:
        row = _run(
            side=Side.SHORT,
            stop_px=SHORT_STOP,
            target_px=49_000.0,
            breakeven_enabled=True,
            bars=((50_000.0, 50_050.0, 49_800.0, 49_850.0),),
        )
        assert row["_survived_every_bar"] is False
        assert row["exit_reason"] == "breakeven_stop"
        assert row["_leg_fill_pxs"] == [ENTRY]


class TestATrailedStopIsTestedAgainstItsOwnBar:
    def test_a_trail_that_tightens_past_the_bars_low_exits_that_bar(self) -> None:
        """Chandelier (period 1, k 3.0, ATR 100) off a 50_600 high sets 50_300.

        The same bar's low is 49_950 — below the level the bar itself created.
        """
        row = _run(
            side=Side.LONG,
            stop_px=LONG_STOP,
            target_px=51_000.0,
            atr_1m=100.0,
            trail_k=3.0,
            bars=((50_000.0, 50_600.0, 49_950.0, 50_550.0),),
        )
        assert row["_survived_every_bar"] is False
        assert row["exit_reason"] == "runner_trail_stop"
        assert row["_leg_fill_pxs"] == [50_300.0]

    def test_the_ladder_runner_trail_is_re_resolved_too(self) -> None:
        """The LADDER's runner trail is a separate call site from the plain
        position's trail, and a mutation that dropped only its re-resolve
        survived the whole suite until this test existed — the non-ladder trail
        case above could not reach ``_advance_ladder_runner`` at all.

        Both rungs bank on earlier bars (each clearing the stop its own rung
        installs), leaving the 20% runner. The third bar's high lifts the
        Chandelier to 50_700 and its own low is beneath that.
        """
        row = _run(
            side=Side.LONG,
            stop_px=LONG_STOP,
            tp_targets_px=(TP1_LONG, TP2_LONG),
            tp_fractions=(0.4, 0.4),
            atr_1m=100.0,
            bars=(
                (50_100.0, TP1_LONG, 50_050.0, TP1_LONG),
                (50_350.0, TP2_LONG, 50_320.0, TP2_LONG),
                (50_750.0, 51_000.0, 50_600.0, 50_900.0),
            ),
        )
        assert row["_survived_every_bar"] is False
        assert row["exit_reason"] == "runner_trail_stop"
        assert row["_leg_fill_pxs"] == [50_700.0]  # 51_000 - 3 * ATR 100
        assert int(row["n_exits"]) == 3  # TP1 + TP2 + the trailed runner


class TestTheCountersCanSeeThisClass:
    def test_a_mid_bar_stop_move_registers_an_ambiguity(self) -> None:
        """AC4. A run fully affected by this defect reported gaps=0 ambiguities=0.

        The ordering question is real even with no target in the bar: we do not
        know whether the adverse extreme preceded or followed the move that
        created the level catching it.
        """
        row = _run(
            side=Side.LONG,
            stop_px=LONG_STOP,
            target_px=51_000.0,
            breakeven_enabled=True,
            bars=((50_000.0, 50_200.0, 49_950.0, 50_150.0),),
        )
        assert row["_assumption_flags"]["same_bar_ambiguities"] >= 1

    def test_protective_gaps_are_counted_apart_from_profit_locking_ones(self) -> None:
        """AC5. ``adverse_stop_gaps`` read 74 of 75 trades on a 97%-winner run,
        because a profit-locking trail gap counts identically to a catastrophic
        protective one. A counter on for ~99% of trades carries no information."""
        protective = _run(
            side=Side.LONG,
            stop_px=LONG_STOP,
            target_px=51_000.0,
            bars=((49_000.0, 49_100.0, 48_900.0, 49_050.0),),
        )
        assert protective["_assumption_flags"]["protective_stop_gaps"] == 1
        assert protective["_assumption_flags"]["adverse_stop_gaps"] == 1

        profit_locking = _run(
            side=Side.LONG,
            stop_px=LONG_STOP,
            tp_targets_px=(TP1_LONG, TP2_LONG),
            tp_fractions=(0.4, 0.4),
            bars=(
                (50_100.0, TP1_LONG, 50_050.0, TP1_LONG),
                # Opens below the post-TP1 stop (entry): a gap, but on a stop
                # that is locking in profit, not one taking a planned loss.
                (49_500.0, 49_600.0, 49_400.0, 49_450.0),
            ),
        )
        assert profit_locking["_assumption_flags"]["adverse_stop_gaps"] == 1
        assert profit_locking["_assumption_flags"]["protective_stop_gaps"] == 0


def _registered_setup_ids() -> list[str]:
    import strategy.plugins  # noqa: F401  (registers every plugin on import)
    from strategy.registry import list_registered

    return sorted(meta.setup_id for meta in list_registered())


class TestEveryRegisteredStrategyIsCovered:
    """Keyed off the REGISTRY, not a hand-listed set, so a strategy added later
    is covered without anyone remembering to add it here.

    All nine registered strategies ship ``stop_style: ratchet`` with a
    ``tp_split``, so every one of them was exposed to this defect — the review
    measured a 98-trade daily ``hl_range_reversion`` run at −$3,441 across its 90
    non-ladder trades and +$4,027 across the 8 laddered ones, i.e. the entire
    positive result sat in the population the policy failed to reach.
    """

    @pytest.mark.parametrize("setup_id", _registered_setup_ids())
    def test_a_ratcheted_stop_binds_within_its_own_bar(self, setup_id: str) -> None:
        from backtest.pipeline_backtester import default_backtest_config
        from exits.management_profile import resolve_management_profile

        profile = resolve_management_profile(default_backtest_config(), setup_id)
        assert profile is not None, f"{setup_id} has no management profile"
        assert profile.stop_style == "ratchet", (
            f"{setup_id} no longer ratchets — if that is deliberate, this test "
            "should be narrowed rather than deleted"
        )
        splits = profile.tp_split.splits
        rungs = tuple(ENTRY + 300.0 * (i + 1) for i in range(len(splits) - 1))

        row = _run(
            side=Side.LONG,
            stop_px=LONG_STOP,
            tp_targets_px=rungs,
            tp_fractions=tuple(splits[: len(rungs)]),
            # Clears every rung, then dips below the level the FIRST rung's
            # ratchet installs (entry).
            bars=((ENTRY + 100.0, rungs[-1] + 100.0, ENTRY - 100.0, rungs[-1]),),
        )
        assert row["_survived_every_bar"] is False, (
            f"{setup_id}: the ratcheted stop did not bind inside its own bar"
        )
        assert row["_assumption_flags"]["same_bar_ambiguities"] >= 1


class TestTheLoopTerminates:
    @pytest.mark.parametrize("n_rungs", [1, 2, 3, 4])
    def test_a_bar_crossing_every_rung_and_the_final_stop_still_terminates(
        self, n_rungs: int
    ) -> None:
        """The re-resolve loop banks at most one rung per pass, so it is bounded
        by the rung count. A bar that crosses all of them AND dips below the
        final ratchet is the worst case for termination."""
        rungs = tuple(ENTRY + 100.0 * (i + 1) for i in range(n_rungs))
        fractions = tuple(0.9 / n_rungs for _ in range(n_rungs))
        row = _run(
            side=Side.LONG,
            stop_px=LONG_STOP,
            tp_targets_px=rungs,
            tp_fractions=fractions,
            bars=((50_050.0, rungs[-1] + 500.0, 49_900.0, rungs[-1] + 400.0),),
        )
        assert row["_survived_every_bar"] is False
        assert int(row["n_exits"]) >= 1
