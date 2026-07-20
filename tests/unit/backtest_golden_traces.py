"""Deterministic exit/fill scenario catalogue + trace builder (P7 golden traces).

Test data and test machinery — NOT production code, and never imported by ``src/``.

WHAT THIS PINS: that a given bar sequence keeps producing the same FILL PRICES and
the same money. It is a byte-stability net, so a refactor that silently re-prices
history fails red instead of quietly restating past results.

WHAT THIS DOES NOT PIN: that those numbers are CORRECT. Correctness is
``test_backtest_exit_trace_conformance``'s job, where every trace's net USD/R is
reconstructed by an independent arithmetic oracle from hand-written legs. A golden
file can only ever say "same as last time" — treat regenerating it as an assertion
that you reviewed the diff, not as a way to make a test pass.

DETERMINISM: every scenario is driven WHITE-BOX (``_reset`` + ``_manage_open``),
never through ``PipelineBacktester.run``. That is deliberate and load-bearing —
``run`` mints a uuid4 ``run_id``, stamps ``time.time()``, and calls
``code_revision()``, which shells out to ``git status``. Any of those in a golden
file would make it depend on ambient state and flip under mutation testing.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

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

# Costs pinned BY THIS FILE, not inherited from the preset: the OHLC preset's
# ``zero_slippage_backcompat`` overlay would supply slippage_bps=0 and halve the
# round trip these traces are supposed to demonstrate.
FEE_BPS = 2.5
SLIP_BPS = 3.5

ENTRY = 50_000.0
R_DIST = 150.0
LONG_STOP = ENTRY - R_DIST
SHORT_STOP = ENTRY + R_DIST
TP1_LONG, TP2_LONG = 50_300.0, 50_600.0
TP1_SHORT, TP2_SHORT = 49_700.0, 49_400.0
SIZE = 0.01

_Bar = tuple[float, float, float, float]  # (open, high, low, close)


@dataclass(frozen=True)
class Scenario:
    """One deterministic exit path: a position plus the bars that resolve it."""

    name: str
    side: Side
    stop_px: float
    bars: tuple[_Bar, ...]
    target_px: float | None = None
    tp_targets_px: tuple[float, ...] = ()
    tp_fractions: tuple[float, ...] = ()
    time_stop_bars: int = 0
    atr_1m: float | None = None  # None keeps ChandelierTrail dormant
    chandelier_period: int = 1
    breakeven_enabled: bool = False
    breakeven_at_r: float = 1.0
    # None leaves ``_OpenPosition.trail`` unset, which makes ``_advance_trail`` a
    # no-op. Every scenario left it None until 2026-07-20, so the whole function
    # could be replaced by a bare ``return`` with the suite green.
    trail_k: float | None = None


SCENARIOS: tuple[Scenario, ...] = (
    Scenario(
        name="long_clean_stop",
        side=Side.LONG,
        stop_px=LONG_STOP,
        target_px=51_000.0,
        bars=((50_000.0, 50_010.0, LONG_STOP - 10.0, 49_860.0),),
    ),
    Scenario(
        name="long_gapped_stop",
        side=Side.LONG,
        stop_px=LONG_STOP,
        target_px=51_000.0,
        bars=((49_000.0, 49_100.0, 48_900.0, 49_050.0),),
    ),
    Scenario(
        name="short_clean_stop",
        side=Side.SHORT,
        stop_px=SHORT_STOP,
        target_px=49_000.0,
        bars=((50_000.0, SHORT_STOP + 10.0, 49_990.0, 50_140.0),),
    ),
    Scenario(
        name="short_gapped_stop",
        side=Side.SHORT,
        stop_px=SHORT_STOP,
        target_px=49_000.0,
        bars=((51_000.0, 51_100.0, 50_900.0, 50_950.0),),
    ),
    Scenario(
        name="long_target_no_improvement_on_gap",
        side=Side.LONG,
        stop_px=LONG_STOP,
        target_px=TP1_LONG,
        bars=((50_400.0, 50_900.0, 50_350.0, 50_800.0),),
    ),
    Scenario(
        name="short_target_no_improvement_on_gap",
        side=Side.SHORT,
        stop_px=SHORT_STOP,
        target_px=TP1_SHORT,
        bars=((49_600.0, 49_650.0, 49_100.0, 49_200.0),),
    ),
    Scenario(
        name="long_same_bar_stop_and_target",
        side=Side.LONG,
        stop_px=LONG_STOP,
        target_px=TP1_LONG,
        bars=((50_000.0, TP1_LONG + 50.0, LONG_STOP - 50.0, 50_100.0),),
    ),
    Scenario(
        name="short_same_bar_stop_and_target",
        side=Side.SHORT,
        stop_px=SHORT_STOP,
        target_px=TP1_SHORT,
        bars=((50_000.0, SHORT_STOP + 50.0, TP1_SHORT - 50.0, 49_900.0),),
    ),
    Scenario(
        name="long_ladder_tp1_tp2_then_gapped_runner",
        side=Side.LONG,
        stop_px=LONG_STOP,
        tp_targets_px=(TP1_LONG, TP2_LONG),
        tp_fractions=(0.4, 0.4),
        bars=(
            (50_100.0, TP1_LONG, 50_050.0, TP1_LONG),
            (50_350.0, TP2_LONG, 50_320.0, TP2_LONG),
            (50_000.0, 50_100.0, 49_900.0, 49_950.0),
        ),
    ),
    Scenario(
        name="short_ladder_tp1_tp2_then_gapped_runner",
        side=Side.SHORT,
        stop_px=SHORT_STOP,
        tp_targets_px=(TP1_SHORT, TP2_SHORT),
        tp_fractions=(0.4, 0.4),
        bars=(
            (49_900.0, 49_950.0, TP1_SHORT, TP1_SHORT),
            (49_650.0, 49_680.0, TP2_SHORT, TP2_SHORT),
            (50_000.0, 50_100.0, 49_900.0, 50_050.0),
        ),
    ),
    Scenario(
        name="long_ladder_gap_through_both_rungs",
        side=Side.LONG,
        stop_px=LONG_STOP,
        tp_targets_px=(TP1_LONG, TP2_LONG),
        tp_fractions=(0.4, 0.4),
        bars=(
            # Low above TP1 — the level the SECOND ratchet installs — so this
            # stays a pure R2 demonstration under v2's R5 re-resolve.
            (50_350.0, TP2_LONG + 100.0, 50_320.0, TP2_LONG + 50.0),
            (50_400.0, 50_450.0, 50_250.0, 50_280.0),
        ),
    ),
    Scenario(
        name="long_runner_trail_stop_out",
        side=Side.LONG,
        stop_px=LONG_STOP,
        tp_targets_px=(TP1_LONG, TP2_LONG),
        tp_fractions=(0.4, 0.4),
        atr_1m=100.0,
        bars=(
            (50_100.0, TP1_LONG, 50_050.0, TP1_LONG),
            (50_350.0, TP2_LONG, 50_320.0, TP2_LONG),
            (50_750.0, 51_000.0, 50_720.0, 50_900.0),
            (50_900.0, 50_950.0, 50_600.0, 50_650.0),
        ),
    ),
    Scenario(
        name="long_time_stop",
        side=Side.LONG,
        stop_px=LONG_STOP,
        target_px=51_000.0,
        time_stop_bars=2,
        bars=(
            (50_000.0, 50_050.0, 49_960.0, 50_020.0),
            (50_020.0, 50_080.0, 49_980.0, 50_040.0),
        ),
    ),
    Scenario(
        name="long_end_of_data",
        side=Side.LONG,
        stop_px=LONG_STOP,
        target_px=51_000.0,
        bars=((50_000.0, 50_050.0, 49_960.0, 50_120.0),),
    ),
    # --- stops that MOVE. Until these landed, `_advance_breakeven` and
    # `_advance_trail` could each be replaced by a bare `return` with the entire
    # 4266-test suite green, and `test_backtest_golden_traces`'s `stop_reasons`
    # filter listed a "breakeven_stop" no committed row could ever carry.
    Scenario(
        name="long_breakeven_stop_after_mfe",
        side=Side.LONG,
        stop_px=LONG_STOP,
        target_px=51_000.0,
        breakeven_enabled=True,
        bars=(
            # +1.33R excursion arms breakeven: stop 49850 -> entry 50000.
            # Low stays ABOVE entry: under v2 a low beneath the level this bar
            # just installed would close the trade here (R5), collapsing the
            # two-bar arm-then-breach path this scenario exists to show.
            (50_100.0, 50_200.0, 50_050.0, 50_150.0),
            # Opens above the ARMED stop, then trades through it -> fills at
            # entry, reason breakeven_stop. Under the initial 49850 stop this
            # bar would not have exited at all.
            (50_100.0, 50_120.0, 49_900.0, 49_950.0),
        ),
    ),
    Scenario(
        name="short_breakeven_stop_after_mfe",
        side=Side.SHORT,
        stop_px=SHORT_STOP,
        target_px=49_000.0,
        breakeven_enabled=True,
        bars=(
            (49_950.0, 49_980.0, 49_800.0, 49_850.0),
            (49_900.0, 50_100.0, 49_880.0, 50_050.0),
        ),
    ),
    Scenario(
        name="long_trail_tightens_then_stops_out",
        side=Side.LONG,
        stop_px=LONG_STOP,
        target_px=51_000.0,
        atr_1m=100.0,
        trail_k=3.0,
        bars=(
            # Chandelier (period 1, k 3.0) on a 50600 high with ATR 100 lifts the
            # stop to 50600 - 300 = 50300, far above the 49850 it started at.
            # Low above 50300 so the arming bar does not also breach it (R5).
            (50_400.0, 50_600.0, 50_350.0, 50_550.0),
            (50_500.0, 50_520.0, 50_200.0, 50_250.0),
        ),
    ),
    # --- stops the bar ITSELF installs (ohlc-threshold-v2, R5). Under v1 every
    # one of these let the position walk out of the bar untested, and P7's
    # counters reported the run clean while it happened.
    Scenario(
        name="long_ladder_both_rungs_and_dip_one_bar",
        side=Side.LONG,
        stop_px=LONG_STOP,
        tp_targets_px=(TP1_LONG, TP2_LONG),
        tp_fractions=(0.4, 0.4),
        # The review's reproduction. v1 banks TP1 AND TP2 and lets the runner
        # walk out at 2.865R with gaps=0 ambiguities=0; v2 banks TP1, then the
        # ratchet to entry takes the remaining 60% and TP2 never fills.
        bars=((50_100.0, 50_700.0, 49_900.0, 50_650.0),),
    ),
    Scenario(
        name="short_ladder_both_rungs_and_dip_one_bar",
        side=Side.SHORT,
        stop_px=SHORT_STOP,
        tp_targets_px=(TP1_SHORT, TP2_SHORT),
        tp_fractions=(0.4, 0.4),
        bars=((49_900.0, 50_100.0, 49_300.0, 49_350.0),),
    ),
    Scenario(
        name="long_ladder_gap_after_one_partial",
        side=Side.LONG,
        stop_px=LONG_STOP,
        tp_targets_px=(TP1_LONG, TP2_LONG),
        tp_fractions=(0.4, 0.4),
        bars=(
            (50_100.0, TP1_LONG, 50_050.0, TP1_LONG),
            # Opens BELOW the ratchet TP1 installed. That stop PREDATES this bar,
            # so R1 still applies and the runner fills at the adverse open — a
            # gap on a profit-locking stop, which counts in the total but not in
            # ``protective_stop_gaps``.
            (49_600.0, 49_700.0, 49_500.0, 49_550.0),
        ),
    ),
    Scenario(
        name="long_breakeven_armed_and_breached_one_bar",
        side=Side.LONG,
        stop_px=LONG_STOP,
        target_px=51_000.0,
        breakeven_enabled=True,
        # The high arms breakeven at entry; the same bar's low is beneath it.
        # Which came first is unknowable, so R3 doctrine resolves against us.
        bars=((50_000.0, 50_200.0, 49_950.0, 50_150.0),),
    ),
    Scenario(
        name="short_breakeven_armed_and_breached_one_bar",
        side=Side.SHORT,
        stop_px=SHORT_STOP,
        target_px=49_000.0,
        breakeven_enabled=True,
        bars=((50_000.0, 50_050.0, 49_800.0, 49_850.0),),
    ),
    Scenario(
        name="long_trail_armed_and_breached_one_bar",
        side=Side.LONG,
        stop_px=LONG_STOP,
        target_px=51_000.0,
        atr_1m=100.0,
        trail_k=3.0,
        bars=((50_000.0, 50_600.0, 49_950.0, 50_550.0),),
    ),
)


def build_traces() -> list[dict[str, Any]]:
    """Replay every scenario and return its trace record, in catalogue order.

    Deliberately excludes ``run_id`` (uuid4), timestamps (wall clock), and
    ``code_revision`` (git) — a golden file must not encode ambient state.
    """
    return [_run_scenario(scenario) for scenario in SCENARIOS]


def _run_scenario(scenario: Scenario) -> dict[str, Any]:
    db = DatabaseManager(":memory:")
    hl_fills_repo.initialize_journal(db)
    bt = _backtester(scenario, db)
    bt._pos = _position(scenario)

    snapshot: dict[str, Any] = {} if scenario.atr_1m is None else {"atr_1m": scenario.atr_1m}
    # The stop the trade actually died on, captured at the instant ``_close`` is
    # issued — the one moment it is still readable, since ``_close`` clears
    # ``_pos`` and the level is not recoverable from ``initial_stop_px``.
    #
    # This used to snapshot ``pos.stop_px`` at the TOP of each bar, which was
    # correct only while a moved stop could not bind until the NEXT bar. Under
    # ohlc-threshold-v2 a ratchet, breakeven or trail can fire inside the bar
    # that created it, and the pre-bar snapshot then records a level the trade
    # did not die on — 49_850 for a trade stopped at 50_000. The committed
    # semantic guards caught exactly that, which is what they are for.
    exit_stop: dict[str, Any] = {}
    real_close = bt._close

    def _capturing_close(exit_px: float, exit_reason: str, exit_ts_ms: int) -> None:
        if bt._pos is not None:
            exit_stop["px"] = bt._pos.stop_px
            exit_stop["reason"] = bt._pos.stop_reason
        real_close(exit_px, exit_reason, exit_ts_ms)

    bt._close = _capturing_close  # type: ignore[method-assign]

    for index, bar in enumerate(scenario.bars):
        if bt._pos is None:
            break
        bt._last_close = bar[3]
        bt._last_ts = 60_000 + index * 60_000
        bt._manage_open(_candle(index, bar), snapshot)
    bt._flush_open_position()
    stop_at_exit = exit_stop.get("px", scenario.stop_px)
    stop_reason_at_exit = exit_stop.get("reason", "stop_hit")

    rows = journal_repo.get_journal_entries(db)
    assert len(rows) == 1, f"{scenario.name}: expected exactly one closed trade"
    row = rows[0]
    # The CLOSING leg's own fill price (the ledger's last row), distinct from the
    # journal's volume-weighted ``exit_px`` across every banked tranche.
    final_leg_px = float(bt._rows[-1]["avg_fill_px"])
    db.close()
    return {
        "scenario": scenario.name,
        "side": scenario.side.value,
        "entry_px": _round(ENTRY),
        "initial_stop_px": _round(scenario.stop_px),
        "stop_px_at_exit": _round(stop_at_exit),
        "stop_reason_at_exit": stop_reason_at_exit,
        "final_leg_fill_px": _round(final_leg_px),
        "exit_px_blended": _round(float(row["exit_px"])),
        "exit_reason": row["exit_reason"],
        "n_exits": int(row["n_exits"]),
        "realized_R_gross": _round(float(row["realized_R"])),
        "net_realized_R": _round(float(row["net_realized_R"])),
        "net_pnl_usd": _round(float(row["net_pnl_usd"])),
        "assumption_flags": dict(bt.assumption_flags),
    }


def _backtester(scenario: Scenario, db: DatabaseManager) -> PipelineBacktester:
    config = {
        **default_backtest_config(),
        "taker_fee_bps": FEE_BPS,
        "slippage_bps": SLIP_BPS,
        "time_stop_bars": scenario.time_stop_bars,
        "chandelier_period": scenario.chandelier_period,
    }
    bt = PipelineBacktester(config=config, capital_usd=100_000.0, variant="bt_golden")
    bt._reset("hl_v_reversal", db)
    return bt


def _position(scenario: Scenario) -> _OpenPosition:
    entry_fee = ENTRY * SIZE * (FEE_BPS / 10_000.0)
    entry_slip = ENTRY * SIZE * (SLIP_BPS / 10_000.0)
    return _OpenPosition(
        trade_id=f"BTC-golden-{scenario.name}",
        symbol="BTC",
        side=scenario.side,
        setup_id="hl_v_reversal",
        entry_px=ENTRY,
        entry_ts_ms=0,
        size=SIZE,
        initial_stop_px=scenario.stop_px,
        r_distance=R_DIST,
        stop_px=scenario.stop_px,
        stop_reason="stop_hit",
        target_px=scenario.target_px,
        regime="RANGE",
        risk_pct=0.01,
        entry_fee=entry_fee,
        entry_slippage=entry_slip,
        breakeven_enabled=scenario.breakeven_enabled,
        breakeven_at_r=scenario.breakeven_at_r,
        trail=(
            None
            if scenario.trail_k is None
            else ChandelierTrail(
                period=scenario.chandelier_period,
                k=scenario.trail_k,
                side=scenario.side.value,
            )
        ),
        initial_size=SIZE,
        tp_targets_px=scenario.tp_targets_px,
        tp_fractions=scenario.tp_fractions,
    )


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


def _round(value: float) -> float:
    """Round to 1e-9 so a float's last ULP cannot make a golden file churn.

    Coarse enough to absorb re-association noise, far finer than any real fill or
    fee difference (a 1e-9 USD change is not a re-pricing).
    """
    return round(value, 9)
