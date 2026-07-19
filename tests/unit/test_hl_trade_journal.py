"""Unit tests for the in-process MAE/MFE trade journal (hl-exit-01 brief)."""

from __future__ import annotations

import pytest

from domain.types import Side
from exits.trade_journal import ClosedTrade, JournalEntry, TradeJournal

# risk_pct 0.01 at entry 50_000 → r_unit = 500 USD per unit of base.
_ENTRY = 50_000.0
_R_UNIT = 500.0


def _journal() -> TradeJournal:
    return TradeJournal(risk_pct=0.01)


def test_open_creates_entry() -> None:
    journal = _journal()
    entry = journal.open(
        "t1", "BTC", Side.LONG, entry_px=_ENTRY, entry_ts_ms=0, capital_usd=10_000.0
    )
    assert isinstance(entry, JournalEntry)
    assert entry.r_unit == pytest.approx(_R_UNIT)
    assert journal.is_open("t1")
    assert entry.mae_R == 0.0
    assert entry.mfe_R == 0.0


def test_open_carries_setup_id() -> None:
    journal = _journal()
    entry = journal.open(
        "t1", "BTC", Side.LONG, entry_px=_ENTRY, entry_ts_ms=0,
        capital_usd=10_000.0, setup_id="trend_continuation",
    )
    assert entry.setup_id == "trend_continuation"


def test_sample_updates_mae_long() -> None:
    journal = _journal()
    entry = journal.open("t1", "BTC", Side.LONG, _ENTRY, 0, 10_000.0)
    journal.sample("t1", 49_000.0)  # 1000 adverse = 2 r_units
    assert entry.mae_R == pytest.approx(-2.0)
    assert entry.mfe_R == 0.0


def test_sample_updates_mfe_long() -> None:
    journal = _journal()
    entry = journal.open("t1", "BTC", Side.LONG, _ENTRY, 0, 10_000.0)
    journal.sample("t1", 51_000.0)  # 1000 favorable = 2 r_units
    assert entry.mfe_R == pytest.approx(2.0)
    assert entry.mfe_R > 0
    assert entry.mae_R == 0.0


def test_sample_updates_mae_short() -> None:
    journal = _journal()
    entry = journal.open("t1", "BTC", Side.SHORT, _ENTRY, 0, 10_000.0)
    journal.sample("t1", 51_000.0)  # price up is adverse for a short
    assert entry.mae_R == pytest.approx(-2.0)
    assert entry.mae_R <= 0


def test_sample_tracks_running_extremes() -> None:
    journal = _journal()
    entry = journal.open("t1", "BTC", Side.LONG, _ENTRY, 0, 10_000.0)
    journal.sample("t1", 49_000.0)  # adverse
    journal.sample("t1", 52_000.0)  # favorable
    journal.sample("t1", 49_500.0)  # less adverse than the first low
    assert entry.mae_R == pytest.approx(-2.0)   # worst adverse held
    assert entry.mfe_R == pytest.approx(4.0)    # best favorable held
    assert entry.sample_count == 3


@pytest.mark.parametrize("bad_mark", [None, 0.0, -10.0])
def test_sample_noop_on_invalid_mark(bad_mark: float | None) -> None:
    journal = _journal()
    entry = journal.open("t1", "BTC", Side.LONG, _ENTRY, 0, 10_000.0)
    journal.sample("t1", bad_mark)
    assert entry.mae_px == 0.0
    assert entry.mfe_px == 0.0
    assert entry.sample_count == 0


def test_sample_unknown_trade_id() -> None:
    journal = _journal()
    journal.sample("nonexistent", 49_000.0)  # must not raise


def test_close_computes_realized_R_long() -> None:
    journal = _journal()
    journal.open("t1", "BTC", Side.LONG, _ENTRY, 0, 10_000.0)
    closed = journal.close("t1", exit_px=51_000.0, exit_ts_ms=1, exit_reason="reversal_signal")
    assert closed.realized_R == pytest.approx(2.0)
    assert "t1" not in journal.open_trade_ids()


def test_close_computes_realized_R_short() -> None:
    journal = _journal()
    journal.open("t1", "BTC", Side.SHORT, _ENTRY, 0, 10_000.0)
    closed = journal.close("t1", exit_px=49_000.0, exit_ts_ms=1, exit_reason="reversal_signal")
    assert closed.realized_R == pytest.approx(2.0)


def test_close_preserves_mae_mfe() -> None:
    journal = _journal()
    journal.open("t1", "BTC", Side.LONG, _ENTRY, 0, 10_000.0)
    journal.sample("t1", 49_000.0)  # adverse
    journal.sample("t1", 51_500.0)  # favorable
    closed = journal.close("t1", exit_px=50_500.0, exit_ts_ms=1, exit_reason="reversal_signal")
    assert isinstance(closed, ClosedTrade)
    assert closed.mae_R <= 0
    assert closed.mfe_R >= 0
    assert closed.mae_R == pytest.approx(-2.0)
    assert closed.mfe_R == pytest.approx(3.0)


def test_close_carries_metadata() -> None:
    journal = _journal()
    journal.open(
        "t1", "BTC", Side.LONG, _ENTRY, 0, 10_000.0, setup_id="trend_continuation"
    )
    closed = journal.close(
        "t1", exit_px=51_000.0, exit_ts_ms=1, exit_reason="reversal_signal", regime="TRENDING"
    )
    assert closed.setup_id == "trend_continuation"
    assert closed.regime == "TRENDING"
    assert closed.exit_reason == "reversal_signal"
    assert closed.side == "LONG"


def test_close_unknown_raises() -> None:
    journal = _journal()
    with pytest.raises(ValueError):
        journal.close("nonexistent", exit_px=1.0, exit_ts_ms=1, exit_reason="x")


def test_time_in_trade_sec() -> None:
    journal = _journal()
    journal.open("t1", "BTC", Side.LONG, _ENTRY, entry_ts_ms=1_000, capital_usd=10_000.0)
    closed = journal.close("t1", exit_px=_ENTRY, exit_ts_ms=6_000, exit_reason="reversal_signal")
    assert closed.time_in_trade_sec == pytest.approx(5.0)


def test_r_unit_zero_guard() -> None:
    journal = _journal()
    entry = journal.open("t1", "BTC", Side.LONG, entry_px=0.0, entry_ts_ms=0, capital_usd=10_000.0)
    journal.sample("t1", 49_000.0)  # must not raise even with r_unit == 0
    assert entry.mae_R == 0.0
    assert entry.mfe_R == 0.0
    closed = journal.close("t1", exit_px=51_000.0, exit_ts_ms=1, exit_reason="reversal_signal")
    assert closed.realized_R == 0.0
    assert closed.mae_R == 0.0
    assert closed.mfe_R == 0.0


def test_multiple_symbols_independent() -> None:
    journal = _journal()
    btc = journal.open("btc1", "BTC", Side.LONG, 50_000.0, 0, 10_000.0)
    eth = journal.open("eth1", "ETH", Side.LONG, 2_500.0, 0, 10_000.0)
    journal.sample("btc1", 49_000.0)  # only BTC moves
    assert btc.mae_R == pytest.approx(-2.0)
    assert eth.mae_R == 0.0
    assert eth.mfe_R == 0.0
    assert set(journal.open_trade_ids()) == {"btc1", "eth1"}


def test_risk_pct_override_at_open() -> None:
    journal = TradeJournal(risk_pct=0.01)
    entry = journal.open(
        "t1", "BTC", Side.LONG, _ENTRY, 0, 10_000.0, risk_pct=0.02
    )
    assert entry.risk_pct == pytest.approx(0.02)
    assert entry.r_unit == pytest.approx(1_000.0)  # 50_000 * 0.02


def test_open_with_excursion_seed() -> None:
    journal = _journal()
    entry = journal.open(
        "t1", "BTC", Side.LONG, _ENTRY, 0, 10_000.0,
        mae_px=-1_000.0, mfe_px=1_500.0, sample_count=42,
    )
    assert entry.mae_px == pytest.approx(-1_000.0)
    assert entry.mfe_px == pytest.approx(1_500.0)
    assert entry.sample_count == 42
    assert entry.mae_R == pytest.approx(-2.0)  # -1000 / r_unit 500
    assert entry.mfe_R == pytest.approx(3.0)


def test_open_seed_clamps_invalid_signs() -> None:
    journal = _journal()
    entry = journal.open(
        "t1", "BTC", Side.LONG, _ENTRY, 0, 10_000.0,
        mae_px=500.0, mfe_px=-500.0, sample_count=-3,
    )
    assert entry.mae_px == 0.0  # MAE is adverse-or-zero by invariant
    assert entry.mfe_px == 0.0  # MFE is favorable-or-zero by invariant
    assert entry.sample_count == 0


def test_sample_extends_seeded_extremes_monotonically() -> None:
    journal = _journal()
    entry = journal.open(
        "t1", "BTC", Side.LONG, _ENTRY, 0, 10_000.0,
        mae_px=-1_000.0, mfe_px=1_500.0, sample_count=10,
    )
    journal.sample("t1", 49_500.0)  # milder adverse than the seed — seed held
    journal.sample("t1", 52_000.0)  # beyond the seeded favorable — extends
    assert entry.mae_px == pytest.approx(-1_000.0)
    assert entry.mfe_px == pytest.approx(2_000.0)
    assert entry.sample_count == 12


def test_close_carries_seeded_excursions() -> None:
    journal = _journal()
    journal.open(
        "t1", "BTC", Side.LONG, _ENTRY, 0, 10_000.0,
        mae_px=-1_000.0, mfe_px=1_500.0, sample_count=10,
    )
    closed = journal.close("t1", exit_px=50_500.0, exit_ts_ms=1, exit_reason="reversal_signal")
    assert closed.mae_R == pytest.approx(-2.0)
    assert closed.mfe_R == pytest.approx(3.0)


def test_peek_returns_live_open_entry() -> None:
    journal = _journal()
    journal.open("t1", "BTC", Side.LONG, _ENTRY, 0, 10_000.0)
    journal.sample("t1", 49_000.0)  # 1000 adverse
    entry = journal.peek("t1")
    assert entry is not None
    assert entry.trade_id == "t1"
    assert entry.mae_px == pytest.approx(-1_000.0)  # raw excursion, not R


def test_peek_unknown_trade_returns_none() -> None:
    assert _journal().peek("missing") is None


def test_peek_after_close_returns_none() -> None:
    journal = _journal()
    journal.open("t1", "BTC", Side.LONG, _ENTRY, 0, 10_000.0)
    journal.close("t1", exit_px=_ENTRY, exit_ts_ms=1, exit_reason="reversal_signal")
    assert journal.peek("t1") is None


# --- r_unit = actual stop distance (2026-06-12 R-scale fix) -----------------
#
# The journal divided by entry_px * risk_pct (1% of price) while real stops
# were ~0.1% wide, so every stop_hit journaled at ~-0.1R instead of -1R and
# all realized_R/mae_R/mfe_R were ~10x understated.


def test_open_with_explicit_r_unit_uses_stop_distance() -> None:
    journal = _journal()
    entry = journal.open(
        "t1", "BTC", Side.LONG, entry_px=_ENTRY, entry_ts_ms=0,
        capital_usd=10_000.0, r_unit=50.0,  # 0.1% stop, not 1% of price
    )
    assert entry.r_unit == pytest.approx(50.0)


def test_stop_hit_at_actual_stop_realizes_minus_one_r() -> None:
    journal = _journal()
    stop_px = _ENTRY - 50.0
    journal.open(
        "t1", "BTC", Side.LONG, entry_px=_ENTRY, entry_ts_ms=0,
        capital_usd=10_000.0, r_unit=_ENTRY - stop_px,
    )
    closed = journal.close("t1", exit_px=stop_px, exit_ts_ms=1_000, exit_reason="stop_hit")
    assert closed.realized_R == pytest.approx(-1.0)
    assert closed.r_unit == pytest.approx(50.0)


def test_mae_mfe_divide_by_explicit_r_unit() -> None:
    journal = _journal()
    entry = journal.open(
        "t1", "BTC", Side.LONG, entry_px=_ENTRY, entry_ts_ms=0,
        capital_usd=10_000.0, r_unit=50.0,
    )
    journal.sample("t1", _ENTRY - 100.0)
    assert entry.mae_R == pytest.approx(-2.0)


def test_open_falls_back_to_risk_pct_approximation_without_r_unit() -> None:
    journal = _journal()
    entry = journal.open("t1", "BTC", Side.LONG, _ENTRY, 0, 10_000.0, r_unit=None)
    assert entry.r_unit == pytest.approx(_R_UNIT)


def test_open_ignores_nonpositive_r_unit() -> None:
    journal = _journal()
    entry = journal.open("t1", "BTC", Side.LONG, _ENTRY, 0, 10_000.0, r_unit=0.0)
    assert entry.r_unit == pytest.approx(_R_UNIT)


def test_live_close_leaves_net_pnl_usd_none() -> None:
    """HL PR-25 slice 2: ``net_pnl_usd`` is a BACKTEST-only column. The live
    producer must never populate it — dollar-net accounting exists only in the
    simulator, so a live row carrying a value here would be fabricated and would
    silently enter the promotion series as if it were measured.

    Pins the real ``TradeJournal.close()`` path rather than a hand-built
    ``ClosedTrade``, which is what makes it a live-behaviour guard: the field's
    ``None`` default would satisfy a hand-built assertion no matter what
    ``close()`` did.
    """
    journal = _journal()
    journal.open("t1", "BTC", Side.LONG, entry_px=_ENTRY, entry_ts_ms=0, capital_usd=10_000.0)
    closed = journal.close("t1", exit_px=_ENTRY + _R_UNIT, exit_ts_ms=1_000, exit_reason="target")

    assert isinstance(closed, ClosedTrade)
    assert closed.net_pnl_usd is None
    assert closed.variant == "live"
