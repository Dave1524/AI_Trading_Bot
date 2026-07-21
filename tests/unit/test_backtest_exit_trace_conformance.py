"""P1/P7 conformance for the conservative OHLC execution policy (ohlc-threshold-v2).

Three layers, deliberately not sharing code with each other or with production:

1. POLICY (``bar_exit_resolver``) — the rules asserted symmetrically for LONG and
   SHORT on hand-built bars.
2. LEDGER (``PipelineBacktester``) — whole-trade traces whose expected net USD /
   net R / n_exits come from :func:`_oracle_net_usd` below: a plain arithmetic
   reconstruction from entry/exit prices, quantities, and the config's bps. It
   imports neither the resolver nor the backtester, so it cannot agree with a
   broken fill model by construction.
3. FLAGS (P7) — the run's aggregate ambiguity/gap counters, asserted against
   hand-counted bar scenarios.

Why the direction of the error matters: an OPTIMISTIC fill INFLATES measured net
edge. That is the failure mode that manufactures a strategy appearing to clear the
~12 bps fee floor when it does not, so every ambiguous bar below must resolve
AGAINST the trade.

The rules under test (``bar_exit_resolver`` module docstring is the spec):
  R1  a protective stop gapped through at the bar OPEN fills at the adverse open,
      never at the more favourable stop price;
  R2  a crossed TP fills at its stated limit price — no price improvement, even
      when the bar opens beyond it;
  R3  a bar containing both a stop and a TP resolves the STOP;
  R4  a multi-rung bar banks no later rung once a stop is selected;
  R5  a stop the bar itself installed (ratchet / breakeven / trail) is resolved
      against that same bar — the v2 addition. Its dedicated behavioural suite is
      ``test_backtest_intrabar_stop_moves``; what lives here is R5's effect on
      the P7 counters and on the accepted-version set.
"""

from __future__ import annotations

from collections.abc import Sequence

import pytest

from backtest.bar_exit_resolver import (
    ExitContext,
    resolve_bar_exit,
    resolve_bar_ladder_exit,
)
from backtest import run_metrics
from backtest.pipeline_backtester import (
    PipelineBacktester,
    _OpenPosition,
    default_backtest_config,
)
from backtest.run_manifest import (
    ACCEPTED_EXECUTION_MODEL_VERSIONS,
    EXECUTION_MODEL_VERSION,
)
from backtest.run_metrics_types import BacktestRunMetrics
from domain.events import Candle
from domain.types import Side, Timeframe
from research import labeling
from research.promotion_gate import PromotionGateError, evaluate_gate
from storage import backtest_run_repo, hl_fills_repo, journal_repo
from storage.database import DatabaseManager


def _bar(*, open: float, high: float, low: float, close: float | None = None) -> Candle:
    """One OHLC bar. ``open`` is explicit on purpose — the v1 policy reads it, and
    the pre-v1 resolver's blindness to it is exactly what these tests pin."""
    return Candle(
        exchange_ts=60_000,
        market="BTC",
        timeframe=Timeframe.M1,
        open=open,
        high=high,
        low=low,
        close=close if close is not None else open,
        volume=10.0,
        trades=0,
    )


def _oracle_net_usd(
    *,
    side: Side,
    entry_px: float,
    legs: Sequence[tuple[float, float]],
    fee_bps: float,
    slippage_bps: float,
) -> float:
    """Expected whole-trade net USD, reconstructed from raw numbers only.

    ``legs`` is the hand-written exit schedule — ``(fill_px, qty)`` per leg, in
    fill order. Entry cost is charged once on the summed qty; each leg then pays
    its own fee+slippage on its own notional.

    Precisely what makes it independent: this function CALLS nothing from
    ``bar_exit_resolver`` or ``pipeline_backtester``, and its ``legs`` are written
    down from the SCENARIO (which bar touches which level) rather than read back
    off the harness's output. A wrong fill price in production therefore shows up
    as a disagreement, not as a matching pair of wrong numbers. (The test module
    does import both — the isolation claim is about this function's inputs and
    call graph, not the file's import list.)
    """
    cost_frac = (fee_bps + slippage_bps) / 10_000.0
    direction = 1.0 if side == Side.LONG else -1.0
    total_qty = sum(qty for _px, qty in legs)
    net = -(entry_px * total_qty * cost_frac)
    for fill_px, qty in legs:
        net += direction * (fill_px - entry_px) * qty
        net -= fill_px * qty * cost_frac
    return net


# ─────────────────────────────────────────────────────────────────────────────
# R1 — an adverse stop gap fills at the OPEN, not the stop
# ─────────────────────────────────────────────────────────────────────────────


class TestAdverseStopGapFillsAtOpen:
    def test_long_stop_gapped_through_fills_at_the_adverse_open(self) -> None:
        ctx = ExitContext(side=Side.LONG, stop_px=99.0, target_px=110.0)

        exit_ = resolve_bar_exit(ctx, _bar(open=95.0, high=96.0, low=94.0))

        assert exit_ is not None
        assert exit_.exit_reason == "stop_hit"
        assert exit_.exit_px == 95.0, "a bar opening BELOW a long stop cannot fill at the stop"
        assert exit_.gapped is True

    def test_short_stop_gapped_through_fills_at_the_adverse_open(self) -> None:
        ctx = ExitContext(side=Side.SHORT, stop_px=101.0, target_px=90.0)

        exit_ = resolve_bar_exit(ctx, _bar(open=105.0, high=106.0, low=104.0))

        assert exit_ is not None
        assert exit_.exit_reason == "stop_hit"
        assert exit_.exit_px == 105.0, "a bar opening ABOVE a short stop cannot fill at the stop"
        assert exit_.gapped is True

    def test_intrabar_stop_touch_without_a_gap_still_fills_at_the_stop(self) -> None:
        """The non-gap path is unchanged: the open is on the live side of the
        stop, so the stop order fills at its own price."""
        ctx = ExitContext(side=Side.LONG, stop_px=99.0, target_px=110.0)

        exit_ = resolve_bar_exit(ctx, _bar(open=100.0, high=101.0, low=98.5))

        assert exit_ is not None
        assert exit_.exit_px == 99.0
        assert exit_.gapped is False

    def test_open_exactly_at_the_stop_is_not_a_gap(self) -> None:
        """Boundary: open == stop fills at the same price either way, so it is
        not reported as a gap (the flag would otherwise over-count)."""
        ctx = ExitContext(side=Side.LONG, stop_px=99.0, target_px=110.0)

        exit_ = resolve_bar_exit(ctx, _bar(open=99.0, high=100.0, low=98.0))

        assert exit_ is not None
        assert exit_.exit_px == 99.0
        assert exit_.gapped is False

    def test_gapped_fill_is_carried_on_the_moved_stop_reason(self) -> None:
        ctx = ExitContext(
            side=Side.LONG, stop_px=99.0, target_px=110.0, stop_reason="runner_trail_stop"
        )

        exit_ = resolve_bar_exit(ctx, _bar(open=90.0, high=91.0, low=89.0))

        assert exit_ is not None
        assert exit_.exit_reason == "runner_trail_stop"
        assert exit_.exit_px == 90.0


# ─────────────────────────────────────────────────────────────────────────────
# R2 — a crossed TP fills at its limit price; a favourable gap earns nothing
# ─────────────────────────────────────────────────────────────────────────────


class TestNoPriceImprovementOnTargets:
    @pytest.mark.parametrize(
        ("side", "stop_px", "target_px", "open_px", "high", "low"),
        [
            (Side.LONG, 99.0, 110.0, 115.0, 116.0, 114.0),
            (Side.SHORT, 101.0, 90.0, 85.0, 86.0, 84.0),
        ],
        ids=["long_gaps_past_target", "short_gaps_past_target"],
    )
    def test_favourable_gap_through_the_target_fills_at_the_limit(
        self, side: Side, stop_px: float, target_px: float, open_px: float, high: float, low: float
    ) -> None:
        ctx = ExitContext(side=side, stop_px=stop_px, target_px=target_px)

        exit_ = resolve_bar_exit(ctx, _bar(open=open_px, high=high, low=low))

        assert exit_ is not None
        assert exit_.exit_reason == "target_hit"
        assert exit_.exit_px == target_px, "a favourable gap must not be banked as improvement"
        assert exit_.gapped is False


# ─────────────────────────────────────────────────────────────────────────────
# R3 — a bar holding both a stop and a TP resolves AGAINST the trade
# ─────────────────────────────────────────────────────────────────────────────


class TestSameBarAmbiguityResolvesAgainstTheTrade:
    @pytest.mark.parametrize(
        ("side", "stop_px", "target_px", "open_px", "high", "low"),
        [
            (Side.LONG, 99.0, 110.0, 100.0, 111.0, 98.0),
            (Side.SHORT, 101.0, 90.0, 100.0, 102.0, 89.0),
        ],
        ids=["long", "short"],
    )
    def test_stop_wins_and_the_bar_is_flagged_ambiguous(
        self, side: Side, stop_px: float, target_px: float, open_px: float, high: float, low: float
    ) -> None:
        ctx = ExitContext(side=side, stop_px=stop_px, target_px=target_px)

        exit_ = resolve_bar_exit(ctx, _bar(open=open_px, high=high, low=low))

        assert exit_ is not None
        assert exit_.exit_reason == "stop_hit"
        assert exit_.exit_px == stop_px
        assert exit_.ambiguous is True

    def test_an_unambiguous_stop_bar_is_not_flagged(self) -> None:
        ctx = ExitContext(side=Side.LONG, stop_px=99.0, target_px=110.0)

        exit_ = resolve_bar_exit(ctx, _bar(open=100.0, high=101.0, low=98.0))

        assert exit_ is not None
        assert exit_.ambiguous is False

    def test_a_bar_opening_beyond_the_target_still_resolves_the_stop(self) -> None:
        """The open is the one intrabar instant whose order IS known, so a bar
        opening past the TP is arguably a certain TP fill. v1 deliberately does
        NOT take that credit: the rule is one-directional (resolve against the
        trade), and a carve-out here would be the only place the policy hands
        the trade a favourable intrabar assumption."""
        ctx = ExitContext(side=Side.LONG, stop_px=99.0, target_px=110.0)

        exit_ = resolve_bar_exit(ctx, _bar(open=112.0, high=115.0, low=98.0))

        assert exit_ is not None
        assert exit_.exit_reason == "stop_hit"
        assert exit_.exit_px == 99.0
        assert exit_.ambiguous is True


# ─────────────────────────────────────────────────────────────────────────────
# R4 — the ladder: no later rung once a stop is selected; gaps after partials
# ─────────────────────────────────────────────────────────────────────────────


class TestLadderPolicy:
    def test_stop_gap_after_partial_fills_banks_no_further_rung(self) -> None:
        """The 'gap after one or more partial fills' case: the caller has already
        banked TP1, the stop has ratcheted to entry, and the next bar opens below
        it while its high still crosses TP2. No rung fills; the stop takes the
        adverse open."""
        ctx = ExitContext(side=Side.LONG, stop_px=100.0, stop_reason="ratchet_stop")

        ladder = resolve_bar_ladder_exit(
            ctx, _bar(open=96.0, high=112.0, low=95.0), remaining_rungs=(110.0,)
        )

        assert ladder.fills == ()
        assert ladder.stop_exit is not None
        assert ladder.stop_exit.exit_px == 96.0
        assert ladder.stop_exit.exit_reason == "ratchet_stop"
        assert ladder.stop_exit.gapped is True
        assert ladder.stop_exit.ambiguous is True

    def test_short_stop_gap_after_partial_fills_mirrors(self) -> None:
        ctx = ExitContext(side=Side.SHORT, stop_px=100.0, stop_reason="ratchet_stop")

        ladder = resolve_bar_ladder_exit(
            ctx, _bar(open=104.0, high=105.0, low=88.0), remaining_rungs=(90.0,)
        )

        assert ladder.fills == ()
        assert ladder.stop_exit is not None
        assert ladder.stop_exit.exit_px == 104.0
        assert ladder.stop_exit.gapped is True
        assert ladder.stop_exit.ambiguous is True

    def test_rungs_still_bank_at_their_own_prices_when_no_stop_is_touched(self) -> None:
        """The favourable multi-rung gap is unchanged by v1: both rungs fill at
        their OWN limit prices, never at the bar's better open/high."""
        ctx = ExitContext(side=Side.LONG, stop_px=95.0)

        ladder = resolve_bar_ladder_exit(
            ctx, _bar(open=112.0, high=125.0, low=111.0), remaining_rungs=(110.0, 120.0)
        )

        assert ladder.stop_exit is None
        assert ladder.fills == (110.0, 120.0)

    def test_a_stop_bar_with_no_reachable_rung_is_not_ambiguous(self) -> None:
        ctx = ExitContext(side=Side.LONG, stop_px=100.0)

        ladder = resolve_bar_ladder_exit(
            ctx, _bar(open=101.0, high=102.0, low=99.0), remaining_rungs=(110.0,)
        )

        assert ladder.stop_exit is not None
        assert ladder.stop_exit.ambiguous is False
        assert ladder.stop_exit.gapped is False


# ─────────────────────────────────────────────────────────────────────────────
# Whole-trade ledger traces — the harness against an independent oracle
# ─────────────────────────────────────────────────────────────────────────────

FEE_BPS = 2.5
SLIP_BPS = 3.5  # 2.5 + 3.5 per leg = the honest ~12 bps round trip
COST_FRAC = (FEE_BPS + SLIP_BPS) / 10_000.0

ENTRY = 50_000.0
LONG_STOP = 49_850.0
SHORT_STOP = 50_150.0
R_DIST = 150.0
TP1 = 50_300.0
TP2 = 50_600.0
SIZE = 0.01

# No ``atr_1m`` on purpose: ``ChandelierTrail.update`` returns None without an
# ATR, so the runner trail cannot move the stop and these traces isolate the
# LADDER/RATCHET behaviour under test.
NO_ATR: dict[str, object] = {}


def _trace_bt(db: DatabaseManager, *, exit_style: str = "ratchet") -> PipelineBacktester:
    """A backtester with the honest cost model pinned BY THE TEST.

    The preset's ``zero_slippage_backcompat`` overlay would otherwise supply
    ``slippage_bps=0``, silently halving the round-trip cost the oracle below
    reconstructs from ``FEE_BPS``/``SLIP_BPS``.
    """
    config = {
        **default_backtest_config(),
        "exit_style": exit_style,
        "taker_fee_bps": FEE_BPS,
        "slippage_bps": SLIP_BPS,
    }
    bt = PipelineBacktester(config=config, capital_usd=100_000.0, variant="bt_trace")
    bt._reset("hl_v_reversal", db)
    return bt


def _position(
    *,
    side: Side,
    stop_px: float,
    tp_targets_px: tuple[float, ...] = (),
    tp_fractions: tuple[float, ...] = (),
    target_px: float | None = None,
    stop_reason: str = "stop_hit",
) -> _OpenPosition:
    """One open position with the entry leg's cost already charged, exactly as
    ``_open_position`` would have charged it."""
    entry_cost = ENTRY * SIZE * (FEE_BPS / 10_000.0)
    entry_slip = ENTRY * SIZE * (SLIP_BPS / 10_000.0)
    return _OpenPosition(
        trade_id="BTC-trace-1",
        symbol="BTC",
        side=side,
        setup_id="hl_v_reversal",
        entry_px=ENTRY,
        entry_ts_ms=0,
        size=SIZE,
        initial_stop_px=stop_px,
        r_distance=R_DIST,
        stop_px=stop_px,
        stop_reason=stop_reason,
        target_px=target_px,
        regime="RANGE",
        risk_pct=0.01,
        entry_fee=entry_cost,
        entry_slippage=entry_slip,
        breakeven_enabled=False,
        breakeven_at_r=1.0,
        trail=None,
        initial_size=SIZE,
        tp_targets_px=tp_targets_px,
        tp_fractions=tp_fractions,
    )


def _only_journal_row(db: DatabaseManager) -> dict:
    rows = journal_repo.get_journal_entries(db)
    assert len(rows) == 1
    return rows[0]


@pytest.fixture
def trace_db() -> DatabaseManager:
    db = DatabaseManager(":memory:")
    hl_fills_repo.initialize_journal(db)
    backtest_run_repo.initialize_backtest_runs(db)
    return db


class TestWholeTradeLedgerTraces:
    """Each trace states its exit schedule as hand-written ``(price, qty)`` legs,
    prices the schedule with :func:`_oracle_net_usd`, and requires the harness to
    match to the cent. The legs are read off the SCENARIO (which bar touches
    what), never off the harness's own output."""

    def test_long_no_ladder_adverse_stop_gap(self, trace_db: DatabaseManager) -> None:
        bt = _trace_bt(trace_db)
        bt._pos = _position(side=Side.LONG, stop_px=LONG_STOP, target_px=51_000.0)

        # Opens 850 below the stop and never trades back up to it.
        bt._manage_open(_bar(open=49_000.0, high=49_100.0, low=48_900.0, close=49_050.0), NO_ATR)

        legs = [(49_000.0, SIZE)]
        expected_net = _oracle_net_usd(
            side=Side.LONG, entry_px=ENTRY, legs=legs, fee_bps=FEE_BPS, slippage_bps=SLIP_BPS
        )
        row = _only_journal_row(trace_db)
        assert bt._pos is None
        assert row["exit_reason"] == "stop_hit"
        assert row["exit_px"] == pytest.approx(49_000.0)
        assert row["n_exits"] == 1
        assert row["net_pnl_usd"] == pytest.approx(expected_net)
        assert row["net_realized_R"] == pytest.approx(expected_net / (R_DIST * SIZE))
        assert row["realized_R"] == pytest.approx((49_000.0 - ENTRY) / R_DIST)
        # The point of v1: the pre-v1 model booked this at the stop price, an
        # 850-point improvement it never earned.
        optimistic = _oracle_net_usd(
            side=Side.LONG, entry_px=ENTRY, legs=[(LONG_STOP, SIZE)],
            fee_bps=FEE_BPS, slippage_bps=SLIP_BPS,
        )
        assert expected_net < optimistic
        assert row["net_pnl_usd"] < optimistic

    def test_short_no_ladder_adverse_stop_gap(self, trace_db: DatabaseManager) -> None:
        bt = _trace_bt(trace_db)
        bt._pos = _position(side=Side.SHORT, stop_px=SHORT_STOP, target_px=49_000.0)

        bt._manage_open(_bar(open=51_000.0, high=51_100.0, low=50_900.0, close=50_950.0), NO_ATR)

        legs = [(51_000.0, SIZE)]
        expected_net = _oracle_net_usd(
            side=Side.SHORT, entry_px=ENTRY, legs=legs, fee_bps=FEE_BPS, slippage_bps=SLIP_BPS
        )
        row = _only_journal_row(trace_db)
        assert row["exit_px"] == pytest.approx(51_000.0)
        assert row["exit_reason"] == "stop_hit"
        assert row["net_pnl_usd"] == pytest.approx(expected_net)
        assert row["net_realized_R"] == pytest.approx(expected_net / (R_DIST * SIZE))

    def test_long_ladder_tp1_tp2_then_gapped_runner_stop(self, trace_db: DatabaseManager) -> None:
        """40/40/20: both rungs bank at their own prices, the stop ratchets to
        TP1, then a gap takes the 20% runner well below it."""
        bt = _trace_bt(trace_db)
        bt._pos = _position(
            side=Side.LONG, stop_px=LONG_STOP, tp_targets_px=(TP1, TP2), tp_fractions=(0.4, 0.4)
        )

        bt._manage_open(_bar(open=50_100.0, high=TP1, low=50_050.0, close=TP1), NO_ATR)
        assert bt._pos is not None
        assert bt._pos.tranches_filled == 1
        assert bt._pos.stop_px == pytest.approx(ENTRY)  # ratchet: stop -> entry after TP1

        bt._manage_open(_bar(open=50_350.0, high=TP2, low=50_320.0, close=TP2), NO_ATR)
        assert bt._pos is not None
        assert bt._pos.tranches_filled == 2
        assert bt._pos.stop_px == pytest.approx(TP1)  # ratchet: stop -> TP1 after TP2
        assert bt._pos.size == pytest.approx(SIZE * 0.2)

        bt._manage_open(_bar(open=50_000.0, high=50_100.0, low=49_900.0, close=49_950.0), NO_ATR)

        legs = [(TP1, SIZE * 0.4), (TP2, SIZE * 0.4), (50_000.0, SIZE * 0.2)]
        expected_net = _oracle_net_usd(
            side=Side.LONG, entry_px=ENTRY, legs=legs, fee_bps=FEE_BPS, slippage_bps=SLIP_BPS
        )
        row = _only_journal_row(trace_db)
        assert bt._pos is None
        assert row["exit_reason"] == "ratchet_stop"
        assert row["n_exits"] == 3
        assert row["net_pnl_usd"] == pytest.approx(expected_net)
        assert row["net_realized_R"] == pytest.approx(expected_net / (R_DIST * SIZE))
        # Blended (volume-weighted) exit across all three legs drives gross R.
        vwap = sum(px * qty for px, qty in legs) / SIZE
        assert row["exit_px"] == pytest.approx(vwap)
        assert row["realized_R"] == pytest.approx((vwap - ENTRY) / R_DIST)

    def test_same_bar_stop_and_target_books_the_stop_not_the_target(
        self, trace_db: DatabaseManager
    ) -> None:
        bt = _trace_bt(trace_db)
        bt._pos = _position(side=Side.LONG, stop_px=LONG_STOP, target_px=TP1)

        # A bar wide enough to hold both levels; v1 books the stop (R3).
        bt._manage_open(_bar(open=50_000.0, high=TP1 + 50.0, low=LONG_STOP - 50.0), NO_ATR)

        expected_net = _oracle_net_usd(
            side=Side.LONG, entry_px=ENTRY, legs=[(LONG_STOP, SIZE)],
            fee_bps=FEE_BPS, slippage_bps=SLIP_BPS,
        )
        row = _only_journal_row(trace_db)
        assert row["exit_reason"] == "stop_hit"
        assert row["exit_px"] == pytest.approx(LONG_STOP)
        assert row["net_pnl_usd"] == pytest.approx(expected_net)
        assert row["net_pnl_usd"] < 0.0

    def test_end_of_data_close_marks_at_the_last_close(self, trace_db: DatabaseManager) -> None:
        bt = _trace_bt(trace_db)
        bt._pos = _position(side=Side.LONG, stop_px=LONG_STOP, target_px=51_000.0)
        bt._last_close = 50_120.0
        bt._last_ts = 120_000

        bt._flush_open_position()

        expected_net = _oracle_net_usd(
            side=Side.LONG, entry_px=ENTRY, legs=[(50_120.0, SIZE)],
            fee_bps=FEE_BPS, slippage_bps=SLIP_BPS,
        )
        row = _only_journal_row(trace_db)
        assert row["exit_reason"] == "end_of_data"
        assert row["net_pnl_usd"] == pytest.approx(expected_net)


# ─────────────────────────────────────────────────────────────────────────────
# P7 — the run's aggregate assumption flags
# ─────────────────────────────────────────────────────────────────────────────


class TestRunAssumptionFlags:
    def test_a_gapped_stop_increments_only_the_gap_counter(
        self, trace_db: DatabaseManager
    ) -> None:
        bt = _trace_bt(trace_db)
        bt._pos = _position(side=Side.LONG, stop_px=LONG_STOP, target_px=51_000.0)

        bt._manage_open(_bar(open=49_000.0, high=49_100.0, low=48_900.0), NO_ATR)

        # A stop still carrying its original ``stop_hit`` nature: this trade took
        # a worse loss than its plan allowed for, so it counts in BOTH the total
        # and the protective partition.
        assert bt.assumption_flags == {
            "adverse_stop_gaps": 1,
            "protective_stop_gaps": 1,
            "same_bar_ambiguities": 0,
        }

    def test_an_ambiguous_bar_increments_only_the_ambiguity_counter(
        self, trace_db: DatabaseManager
    ) -> None:
        bt = _trace_bt(trace_db)
        bt._pos = _position(side=Side.LONG, stop_px=LONG_STOP, target_px=TP1)

        bt._manage_open(_bar(open=50_000.0, high=TP1 + 50.0, low=LONG_STOP - 50.0), NO_ATR)

        assert bt.assumption_flags == {
            "adverse_stop_gaps": 0,
            "protective_stop_gaps": 0,
            "same_bar_ambiguities": 1,
        }

    def test_a_clean_stop_increments_neither(self, trace_db: DatabaseManager) -> None:
        bt = _trace_bt(trace_db)
        bt._pos = _position(side=Side.LONG, stop_px=LONG_STOP, target_px=51_000.0)

        bt._manage_open(_bar(open=50_000.0, high=50_010.0, low=LONG_STOP - 10.0), NO_ATR)

        assert bt.assumption_flags == {
            "adverse_stop_gaps": 0,
            "protective_stop_gaps": 0,
            "same_bar_ambiguities": 0,
        }

    def test_a_ladder_stop_gap_after_partials_is_counted(
        self, trace_db: DatabaseManager
    ) -> None:
        bt = _trace_bt(trace_db)
        bt._pos = _position(
            side=Side.LONG, stop_px=LONG_STOP, tp_targets_px=(TP1, TP2), tp_fractions=(0.4, 0.4)
        )
        bt._manage_open(_bar(open=50_100.0, high=TP1, low=50_050.0, close=TP1), NO_ATR)

        # Stop now at entry; this bar opens below it AND still reaches TP2.
        bt._manage_open(_bar(open=49_600.0, high=TP2 + 10.0, low=49_500.0), NO_ATR)

        assert bt._pos is None
        # THE case the partition exists for: the gapped stop is the entry-level
        # RATCHET, a level that only exists because the trade went the right way
        # first. It gaps, so it counts in the total — but calling it a protective
        # gap is what let ``adverse_stop_gaps`` read 74 of 75 trades on a
        # 97%-winner run and carry no information at all.
        assert bt.assumption_flags == {
            "adverse_stop_gaps": 1,
            "protective_stop_gaps": 0,
            "same_bar_ambiguities": 1,
        }
        # The runner leg fills at the gapped OPEN (49_600), not at the entry-level
        # ratcheted stop — visible through both the blended exit and the net.
        legs = [(TP1, SIZE * 0.4), (49_600.0, SIZE * 0.6)]
        row = _only_journal_row(trace_db)
        assert row["exit_px"] == pytest.approx(sum(px * qty for px, qty in legs) / SIZE)
        assert row["net_pnl_usd"] == pytest.approx(
            _oracle_net_usd(
                side=Side.LONG, entry_px=ENTRY, legs=legs,
                fee_bps=FEE_BPS, slippage_bps=SLIP_BPS,
            )
        )

    def test_flags_reset_between_runs(self, trace_db: DatabaseManager) -> None:
        bt = _trace_bt(trace_db)
        bt._pos = _position(side=Side.LONG, stop_px=LONG_STOP, target_px=51_000.0)
        bt._manage_open(_bar(open=49_000.0, high=49_100.0, low=48_900.0), NO_ATR)
        assert bt.assumption_flags["adverse_stop_gaps"] == 1

        bt._reset("hl_v_reversal", trace_db)

        assert bt.assumption_flags == {
            "adverse_stop_gaps": 0,
            "protective_stop_gaps": 0,
            "same_bar_ambiguities": 0,
        }


# ─────────────────────────────────────────────────────────────────────────────
# P7 — the execution-model version is a promotion precondition
# ─────────────────────────────────────────────────────────────────────────────


class TestExecutionModelVersionIsAcceptedOrRefused:
    def test_the_shipped_version_is_the_conservative_one(self) -> None:
        assert EXECUTION_MODEL_VERSION == "ohlc-threshold-v2"
        assert EXECUTION_MODEL_VERSION in ACCEPTED_EXECUTION_MODEL_VERSIONS

    @pytest.mark.parametrize("superseded", ["ohlc-threshold-v0", "ohlc-threshold-v1"])
    def test_every_superseded_model_is_refused_for_promotion(
        self, superseded: str
    ) -> None:
        """Each earlier model credited the trade with an intrabar assumption it
        did not earn: v0 filled a gapped stop at the stop price, v1 never tested
        a stop the bar itself installed. Rows written under either stay auditable
        but can never clear the gate — the whole reason the policy is versioned
        rather than patched in place. Patching would have made every historical
        v1 row retroactively claim a conservatism it was never computed with."""
        assert superseded not in ACCEPTED_EXECUTION_MODEL_VERSIONS

    @pytest.mark.parametrize(
        "version",
        ["ohlc-threshold-v0", "ohlc-threshold-v1", "", "v2", "ohlc-threshold-v3", "unknown"],
    )
    def test_gate_refuses_a_run_whose_execution_model_is_not_accepted(
        self, version: str
    ) -> None:
        metrics = _gate_metrics(execution_model_version=version)

        with pytest.raises(PromotionGateError, match="execution_model_version"):
            evaluate_gate(
                metrics, n_trials=3, trial_sharpes=[0.1, 0.2, 0.3], bar_interval="1d"
            )

    def test_gate_computes_a_verdict_for_the_accepted_version(self) -> None:
        """The complement of the refusal: with the accepted version the gate
        returns a REPORT (a failing verdict is honest output, not an error), so
        the parametrised refusal above is not passing for some unrelated reason."""
        metrics = _gate_metrics(execution_model_version=EXECUTION_MODEL_VERSION)

        report = evaluate_gate(
            metrics, n_trials=3, trial_sharpes=[0.1, 0.2, 0.3], bar_interval="1d"
        )

        assert report.run_id == "trace-run"


class TestThePolicyReachesItsOtherConsumer:
    """The resolver is shared with ``research.labeling``'s triple barrier, and that
    sharing is the train-serve parity contract: a label computed under a more
    optimistic fill model than the harness would teach the meta-model to keep
    exactly the trades the harness then prices as losses.

    So the gap rule must show up in the LABEL, not only in the backtester.
    """

    def test_a_gapped_stop_labels_worse_than_a_clean_minus_one_r(self) -> None:
        barrier = labeling.TripleBarrier(
            side=Side.LONG, entry_px=100.0, stop_px=99.0, target_px=110.0, max_hold_bars=3
        )

        gapped = labeling.label_triple_barrier(
            barrier, 0, [_bar(open=95.0, high=96.0, low=94.0, close=95.5)]
        )
        clean = labeling.label_triple_barrier(
            barrier, 0, [_bar(open=100.0, high=100.5, low=98.5, close=99.0)]
        )

        assert clean.exit_reason == "stop_hit"
        assert clean.gross_r == pytest.approx(-1.0)
        assert gapped.exit_reason == "stop_hit"
        assert gapped.exit_px == 95.0, "the label must use the gapped open, not the stop"
        assert gapped.gross_r == pytest.approx(-5.0)
        assert gapped.net_r < clean.net_r
        assert gapped.y == 0

    def test_the_label_earns_no_price_improvement_on_a_target_gap(self) -> None:
        barrier = labeling.TripleBarrier(
            side=Side.LONG, entry_px=100.0, stop_px=99.0, target_px=110.0, max_hold_bars=3
        )

        label = labeling.label_triple_barrier(
            barrier, 0, [_bar(open=115.0, high=116.0, low=114.0, close=115.5)]
        )

        assert label.exit_reason == "target_hit"
        assert label.exit_px == 110.0
        assert label.gross_r == pytest.approx(10.0)


def _gate_metrics(*, execution_model_version: str) -> BacktestRunMetrics:
    """A clean, promotable-shaped metrics value that varies ONLY by version."""
    series = (0.5, -1.0, 1.5, -0.4, 0.9)
    return BacktestRunMetrics(
        run_id="trace-run",
        variant="bt_trace",
        strategy_id="hl_v_reversal",
        code_revision="abc1234",
        provenance_clean=True,
        execution_model_version=execution_model_version,
        config_sha256="0" * 64,
        assumption_flags={"adverse_stop_gaps": 0, "protective_stop_gaps": 0, "same_bar_ambiguities": 0},
        n_trades=len(series),
        net_r=series,
        gross_r=series,
        net_pnl_usd=75.0,
        capital_usd=10_000.0,
        final_equity_usd=10_075.0,
        first_exit_ts_ms=1,
        last_exit_ts_ms=5,
        bar_interval="1d",
        observed_bar_ms=60_000,
        mean_bars_held=1.0,
    )


# ─────────────────────────────────────────────────────────────────────────────
# P7 — flags survive a real run, all the way to the metrics reader
# ─────────────────────────────────────────────────────────────────────────────


class _StaticSource:
    def __init__(self, candles: list[Candle]) -> None:
        self._candles = candles

    def events(self):
        return iter(self._candles)


def _v_shape_then(final_bar: tuple[float, float, float, float]) -> list[Candle]:
    """The shipped e2e V-shape, closed by a caller-chosen final (o, h, l, c) bar.

    ``hl_v_reversal`` enters on the impulse out of the V and sets its protective
    stop just under the trough; the final bar decides HOW that stop resolves.
    """
    closes = [100.0 + i * 0.5 for i in range(110)]
    closes += [152.5, 150.5, 148.5]
    closes += [150.5, 152.5, 154.5]
    candles = [
        Candle(
            exchange_ts=60_000 + i * 60_000,
            market="BTC",
            timeframe=Timeframe.M1,
            open=c,
            high=c + 0.4,
            low=c - 0.4,
            close=c,
            volume=10.0,
            trades=0,
        )
        for i, c in enumerate(closes)
    ]
    o, h, low, c = final_bar
    candles.append(
        Candle(
            exchange_ts=60_000 + len(candles) * 60_000,
            market="BTC",
            timeframe=Timeframe.M1,
            open=o,
            high=h,
            low=low,
            close=c,
            volume=10.0,
            trades=0,
        )
    )
    return candles


def _run_v_reversal(db: DatabaseManager, candles: list[Candle]) -> PipelineBacktester:
    config = {**default_backtest_config(), "vol_atr_percentile": 101.0}
    bt = PipelineBacktester(config=config, capital_usd=10_000.0, variant="bt_yahoo")
    bt.run("hl_v_reversal", _StaticSource(candles), db=db)
    return bt


class TestFlagsReachTheManifestAndTheReader:
    def test_a_gapped_run_records_the_gap_in_its_completed_manifest(
        self, trace_db: DatabaseManager
    ) -> None:
        # Final bar OPENS below the V-trough stop (~148.43) — a genuine gap.
        bt = _run_v_reversal(trace_db, _v_shape_then((145.0, 146.0, 140.0, 142.0)))

        record = backtest_run_repo.load_completed(trace_db, bt.run_id)
        assert record.assumption_flags == {
            "adverse_stop_gaps": 1,
            "protective_stop_gaps": 1,
            "same_bar_ambiguities": 0,
        }
        row = _only_journal_row(trace_db)
        assert row["exit_reason"] == "stop_hit"
        assert row["exit_px"] == pytest.approx(145.0), "must fill at the gapped open"

    def test_an_ungapped_run_records_zero_flags(self, trace_db: DatabaseManager) -> None:
        # The shipped e2e final bar: opens ABOVE the stop and pierces intrabar.
        bt = _run_v_reversal(trace_db, _v_shape_then((154.5, 154.5, 140.0, 142.0)))

        record = backtest_run_repo.load_completed(trace_db, bt.run_id)
        assert record.assumption_flags == {
            "adverse_stop_gaps": 0,
            "protective_stop_gaps": 0,
            "same_bar_ambiguities": 0,
        }
        row = _only_journal_row(trace_db)
        assert row["exit_px"] == pytest.approx(148.42575), "unchanged: no gap, fills at the stop"

    def test_the_metrics_reader_carries_the_flags_through(
        self, trace_db: DatabaseManager
    ) -> None:
        """The flags must reach the reader every promotion consumer shares —
        otherwise P7's 'report them' obligation dies at the DB boundary."""
        bt = _run_v_reversal(trace_db, _v_shape_then((145.0, 146.0, 140.0, 142.0)))

        metrics = run_metrics.load_completed_run_metrics(
            trace_db, bt.run_id, variant="bt_yahoo", require_clean_revision=False
        )

        assert metrics.assumption_flags == {
            "adverse_stop_gaps": 1,
            "protective_stop_gaps": 1,
            "same_bar_ambiguities": 0,
        }
        assert metrics.execution_model_version == EXECUTION_MODEL_VERSION

    def test_the_run_records_the_conservative_execution_model(
        self, trace_db: DatabaseManager
    ) -> None:
        bt = _run_v_reversal(trace_db, _v_shape_then((154.5, 154.5, 140.0, 142.0)))

        record = backtest_run_repo.load_completed(trace_db, bt.run_id)
        assert record.manifest.execution_model_version == "ohlc-threshold-v2"
