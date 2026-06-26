"""S2 net-of-fee triple-barrier labeling tests — RESEARCH-001 §4, §8 (Meta-Label Veto spike).

Proves ``label_triple_barrier`` simulates the triple barrier (reusing ``resolve_bar_exit``
for the intrabar stop-vs-target touch + pessimistic tie-break) and labels ``y=1`` iff net R
after the 12 bps round trip > 0 — the net-of-fee meta-label that the downstream veto learns.
Named ``test_hl_*`` so the ``make test-hl`` ``-k "test_hl"`` gate collects it.

R geometry used throughout: entry=100, stop 1.0 away → r_dist=1.0 (= 100 bps of price), so the
12 bps round trip costs 0.12 R. A clean stop is -1.0 R gross; a +2R target clears cost; a
+8 bps target (gross 0.08 R) does NOT.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from domain.events import Candle
from domain.types import Side, Timeframe
from research.labeling import (
    DEFAULT_ROUND_TRIP_BPS,
    STOP_HIT,
    TARGET_HIT,
    TIME_STOP,
    MetaLabel,
    TripleBarrier,
    barriers_from_plans,
    label_triple_barrier,
)


def _bar(ts: int, *, high: float, low: float, close: float, market: str = "BTC") -> Candle:
    return Candle(
        exchange_ts=ts,
        market=market,
        timeframe=Timeframe.M1,
        open=100.0,
        high=high,
        low=low,
        close=close,
        volume=1.0,
        trades=3,
    )


def _long_barrier(*, target_px: float | None = 102.0, max_hold_bars: int = 5) -> TripleBarrier:
    return TripleBarrier(
        side=Side.LONG, entry_px=100.0, stop_px=99.0, target_px=target_px, max_hold_bars=max_hold_bars
    )


def _short_barrier(*, target_px: float | None = 98.0, max_hold_bars: int = 5) -> TripleBarrier:
    return TripleBarrier(
        side=Side.SHORT, entry_px=100.0, stop_px=101.0, target_px=target_px, max_hold_bars=max_hold_bars
    )


def test_hl_research_labeling_long_target_hit() -> None:
    """LONG target inside an early bar → win that clears cost: y=1, TARGET_HIT, t1=that bar."""
    bars = [_bar(60_000, high=101.0, low=99.5, close=100.5), _bar(120_000, high=102.5, low=100.0, close=102.2)]
    label = label_triple_barrier(_long_barrier(), 0, bars)

    assert isinstance(label, MetaLabel)
    assert label.exit_reason == TARGET_HIT
    assert label.exit_px == pytest.approx(102.0)  # fills at the barrier, not the bar high
    assert label.gross_r == pytest.approx(2.0)
    assert label.cost_r == pytest.approx(0.12)
    assert label.net_r == pytest.approx(1.88)
    assert label.y == 1
    assert label.t0_ms == 0
    assert label.t1_ms == 120_000
    assert label.bars_held == 2
    assert label.complete is True


def test_hl_research_labeling_long_stop_hit() -> None:
    """LONG clean stop → gross exactly -1.0 R, net below zero: y=0."""
    bars = [_bar(60_000, high=100.2, low=98.5, close=99.0)]
    label = label_triple_barrier(_long_barrier(), 0, bars)

    assert label.exit_reason == STOP_HIT
    assert label.exit_px == pytest.approx(99.0)
    assert label.gross_r == pytest.approx(-1.0)
    assert label.net_r == pytest.approx(-1.12)
    assert label.y == 0
    assert label.t1_ms == 60_000


@pytest.mark.parametrize(
    ("barrier", "bar", "want_reason", "want_exit", "want_gross", "want_y"),
    [
        # SHORT target below entry → a win for a short.
        (_short_barrier(), _bar(60_000, high=100.5, low=97.8, close=98.0), TARGET_HIT, 98.0, 2.0, 1),
        # SHORT stop above entry → clean -1R.
        (_short_barrier(), _bar(60_000, high=101.5, low=99.8, close=101.0), STOP_HIT, 101.0, -1.0, 0),
    ],
)
def test_hl_research_labeling_short_mirror(
    barrier: TripleBarrier, bar: Candle, want_reason: str, want_exit: float, want_gross: float, want_y: int
) -> None:
    """SHORT mirrors LONG: stop on bar.high, target on bar.low; side_sign flips R sign."""
    label = label_triple_barrier(barrier, 0, [bar])
    assert label.exit_reason == want_reason
    assert label.exit_px == pytest.approx(want_exit)
    assert label.gross_r == pytest.approx(want_gross)
    assert label.y == want_y


def test_hl_research_labeling_sub_cost_winner_labeled_zero() -> None:
    """THE headline: gross +8 bps (0.08 R) target is hit but does NOT clear 12 bps → y=0."""
    barrier = _long_barrier(target_px=100.08)
    bars = [_bar(60_000, high=100.10, low=99.9, close=100.05)]
    label = label_triple_barrier(barrier, 0, bars)

    assert label.exit_reason == TARGET_HIT
    assert label.gross_r == pytest.approx(0.08)
    assert label.cost_r == pytest.approx(0.12)
    assert label.net_r == pytest.approx(-0.04)
    assert label.y == 0  # a winning trade by price, a losing trade net of fees


def test_hl_research_labeling_both_inside_bar_stop_wins() -> None:
    """Both stop and target inside one bar → pessimistic stop-wins (inherited from resolver)."""
    bars = [_bar(60_000, high=103.0, low=98.0, close=100.0)]  # straddles stop(99) and target(102)
    label = label_triple_barrier(_long_barrier(), 0, bars)

    assert label.exit_reason == STOP_HIT
    assert label.exit_px == pytest.approx(99.0)
    assert label.y == 0


def test_hl_research_labeling_vertical_barrier_time_stop() -> None:
    """No touch within max_hold_bars → exit at close of bar[max_hold_bars-1], complete=True."""
    barrier = _long_barrier(max_hold_bars=3)
    bars = [
        _bar(60_000, high=101.5, low=99.5, close=100.5),
        _bar(120_000, high=101.0, low=99.6, close=100.8),
        _bar(180_000, high=101.4, low=99.7, close=101.0),
        _bar(240_000, high=102.5, low=100.0, close=102.2),  # beyond the vertical barrier — ignored
    ]
    label = label_triple_barrier(barrier, 0, bars)

    assert label.exit_reason == TIME_STOP
    assert label.exit_px == pytest.approx(101.0)  # close of the 3rd bar
    assert label.t1_ms == 180_000
    assert label.bars_held == 3
    assert label.gross_r == pytest.approx(1.0)
    assert label.net_r == pytest.approx(0.88)
    assert label.y == 1
    assert label.complete is True


def test_hl_research_labeling_data_exhausted_incomplete() -> None:
    """Fewer bars than max_hold_bars and no touch → censored (complete=False) at last close."""
    barrier = _long_barrier(max_hold_bars=5)
    bars = [
        _bar(60_000, high=101.5, low=99.5, close=100.5),
        _bar(120_000, high=101.0, low=99.6, close=100.3),
    ]
    label = label_triple_barrier(barrier, 0, bars)

    assert label.exit_reason == TIME_STOP
    assert label.exit_px == pytest.approx(100.3)
    assert label.t1_ms == 120_000
    assert label.bars_held == 2
    assert label.complete is False


def test_hl_research_labeling_empty_forward_bars() -> None:
    """No forward data → censored zero-return label, y=0, t1=entry ts."""
    label = label_triple_barrier(_long_barrier(), 42, [])

    assert label.exit_reason == TIME_STOP
    assert label.exit_px == pytest.approx(100.0)
    assert label.gross_r == pytest.approx(0.0)
    assert label.net_r == pytest.approx(-0.12)
    assert label.y == 0
    assert label.t0_ms == 42
    assert label.t1_ms == 42
    assert label.bars_held == 0
    assert label.complete is False


def test_hl_research_labeling_max_hold_nonpositive_raises() -> None:
    with pytest.raises(ValueError, match="max_hold_bars"):
        label_triple_barrier(_long_barrier(max_hold_bars=0), 0, [_bar(60_000, high=101.0, low=99.5, close=100.0)])


def test_hl_research_labeling_zero_stop_distance_raises() -> None:
    barrier = TripleBarrier(side=Side.LONG, entry_px=100.0, stop_px=100.0, target_px=102.0, max_hold_bars=5)
    with pytest.raises(ValueError, match="stop_distance"):
        label_triple_barrier(barrier, 0, [_bar(60_000, high=101.0, low=99.5, close=100.0)])


def test_hl_research_labeling_round_trip_bps_flips_label() -> None:
    """Same +10 bps path: y=1 under an 8 bps cost, y=0 under the 12 bps default — cost is wired."""
    barrier = _long_barrier(target_px=100.10)
    bars = [_bar(60_000, high=100.15, low=99.9, close=100.12)]

    cheap = label_triple_barrier(barrier, 0, bars, round_trip_bps=8.0)
    assert cheap.cost_r == pytest.approx(0.08)
    assert cheap.net_r == pytest.approx(0.02)
    assert cheap.y == 1

    default = label_triple_barrier(barrier, 0, bars)  # 12 bps
    assert default.cost_r == pytest.approx(0.12)
    assert default.net_r == pytest.approx(-0.02)
    assert default.y == 0
    assert DEFAULT_ROUND_TRIP_BPS == pytest.approx(12.0)


def test_hl_research_labeling_barriers_from_plans_net_vs_gross() -> None:
    """Adapter selects net vs gross first target from the existing TargetPlan, reads StopPlan.stop_px."""
    stop_plan = SimpleNamespace(stop_px=99.0)
    target_plan = SimpleNamespace(net_target_1_px=101.5, gross_target_1_px=102.0)

    net = barriers_from_plans(
        entry_px=100.0, side=Side.LONG, stop_plan=stop_plan, target_plan=target_plan, max_hold_bars=10
    )
    assert net.stop_px == pytest.approx(99.0)
    assert net.target_px == pytest.approx(101.5)
    assert net.max_hold_bars == 10

    gross = barriers_from_plans(
        entry_px=100.0,
        side=Side.LONG,
        stop_plan=stop_plan,
        target_plan=target_plan,
        max_hold_bars=10,
        use_net_target=False,
    )
    assert gross.target_px == pytest.approx(102.0)


def test_hl_research_labeling_barriers_from_plans_none_target() -> None:
    """No target plan → stop-or-time-only barrier (target_px is None)."""
    barrier = barriers_from_plans(
        entry_px=100.0,
        side=Side.SHORT,
        stop_plan=SimpleNamespace(stop_px=101.0),
        target_plan=None,
        max_hold_bars=5,
    )
    assert barrier.target_px is None
    assert barrier.side == Side.SHORT


def test_hl_research_labeling_t1_is_exit_bar_ts() -> None:
    """t1 is the exact exchange_ts of the bar where the exit fired — the CPCV purge window end."""
    early_target = [
        _bar(60_000, high=101.0, low=99.5, close=100.5),
        _bar(120_000, high=102.5, low=100.2, close=102.1),
    ]
    assert label_triple_barrier(_long_barrier(), 0, early_target).t1_ms == 120_000

    early_stop = [_bar(60_000, high=100.5, low=98.5, close=99.0)]
    assert label_triple_barrier(_long_barrier(), 0, early_stop).t1_ms == 60_000
