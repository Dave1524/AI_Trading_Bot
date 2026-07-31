"""B2 Part 1 — backtest funding accounting (HTF re-basing epic).

The carry sleeve's entire P&L is funding accrued over the hold minus cost, so a
backtest that ignores funding is meaningless for carry. ``PipelineBacktester`` now
charges/credits funding per held bar from the snapshot ``funding_rate`` (the per-8h
HL rate), pro-rated by the bar's fraction of the funding interval. A LONG pays when
the rate is positive; a SHORT collects. A zero-funding window is a no-op (failure-safe,
byte-identical to the no-funding path).

Funding is driven into the replay by interleaving ``OI`` events (which carry
``funding_rate``) with the candle stream — the engine surfaces it into the snapshot.

Gate: make test + make lint.
"""

from __future__ import annotations

import pytest

from backtest.pipeline_backtester import PipelineBacktester, default_backtest_config
from domain.events import Candle, OI
from domain.types import Timeframe

BASE_TS = 60_000
_FUNDING_INTERVAL_HOURS = 8.0
_SECONDS_PER_HOUR = 3600.0
# The fixtures below emit candles 60 s apart; the accrual must derive that from
# the stream rather than from whatever interval the config declares (PR-28).
_OBSERVED_SPACING_SEC = 60.0


def _candle(i: int, o: float, h: float, low: float, c: float) -> Candle:
    return Candle(
        exchange_ts=BASE_TS + i * 60_000,
        market="BTC",
        timeframe=Timeframe.M1,
        open=o,
        high=h,
        low=low,
        close=c,
        volume=10.0,
        trades=0,
    )


def _oi(i: int, funding_rate: float) -> OI:
    return OI(
        exchange_ts=BASE_TS + i * 60_000,
        market="BTC",
        open_interest=1000.0,
        funding_rate=funding_rate,
        mark_px=None,
        oracle_px=None,
    )


def _long_hold_candles() -> list[Candle]:
    """Warmup uptrend → a clean V (LONG entry) → a long sideways drift held to EOD."""
    closes = [100.0 + i * 0.5 for i in range(110)]
    closes += [152.5, 150.5, 148.5]   # the V dip
    closes += [150.5, 152.5, 154.5]   # recovery → LONG entry
    closes += [154.0, 154.5, 154.2, 154.6, 154.3]  # sideways drift (held bars)
    return [_candle(i, c, c + 0.3, c - 0.3, c) for i, c in enumerate(closes)]


class _CandleSource:
    def __init__(self, candles: list[Candle]) -> None:
        self._candles = candles

    def events(self):
        return iter(self._candles)


class _FundingSource:
    """Interleaves an OI funding event before each candle (flat funding window)."""

    def __init__(self, candles: list[Candle], funding_rate: float) -> None:
        self._candles = candles
        self._rate = funding_rate

    def events(self):
        for i, c in enumerate(self._candles):
            yield _oi(i, self._rate)
            yield c


def _config(bar_interval: str = "1m") -> dict:
    return {**default_backtest_config(bar_interval=bar_interval), "vol_atr_percentile": 101.0}


def _run(source, bar_interval: str = "1m") -> tuple[PipelineBacktester, object]:
    bt = PipelineBacktester(config=_config(bar_interval), capital_usd=10_000.0)
    result = bt.run("hl_v_reversal", source)
    return bt, result


def _close_row(result) -> dict:
    return result.trade_ledger.iloc[-1].to_dict()


def test_zero_funding_window_is_noop() -> None:
    """A zero-funding window leaves equity byte-identical to the no-OI path."""
    candles = _long_hold_candles()
    _, no_funding = _run(_CandleSource(candles))
    _, zero_funding = _run(_FundingSource(candles, 0.0))
    assert list(no_funding.equity_curve) == list(zero_funding.equity_curve)
    assert _close_row(zero_funding)["funding_usd"] == 0.0


def test_long_pays_positive_funding() -> None:
    """A LONG held through a positive-funding window accrues a funding COST (<0)."""
    candles = _long_hold_candles()
    _, base = _run(_CandleSource(candles))
    _, charged = _run(_FundingSource(candles, 0.0001))

    charged_row = _close_row(charged)
    funding_usd = charged_row["funding_usd"]
    assert funding_usd < 0.0  # LONG pays positive funding

    # The close-row net P&L drops by exactly the accrued funding cost vs the
    # no-funding run (same entry/exit prices, same fees).
    base_net = _close_row(base)["realized_pnl_usd"]
    charged_net = charged_row["realized_pnl_usd"]
    assert charged_net - base_net == pytest.approx(funding_usd)


def test_long_collects_negative_funding() -> None:
    """A LONG held through a negative-funding window accrues a CREDIT (>0)."""
    candles = _long_hold_candles()
    _, credited = _run(_FundingSource(candles, -0.0001))
    assert _close_row(credited)["funding_usd"] > 0.0


def test_funding_scales_with_rate() -> None:
    """Doubling the funding rate doubles the accrued funding over the same hold."""
    candles = _long_hold_candles()
    _, single = _run(_FundingSource(candles, 0.0001))
    _, double = _run(_FundingSource(candles, 0.0002))
    f_single = _close_row(single)["funding_usd"]
    f_double = _close_row(double)["funding_usd"]
    assert f_double == pytest.approx(2.0 * f_single)


def test_equity_curve_marks_accrued_funding_mid_hold() -> None:
    """Backtest trap #7 (B2): the CURVE includes accrued funding while a
    position is open — before this, mid-hold equity under-stated funding for
    the whole hold, making curve-derived drawdown/Sharpe/ruin optimistic on
    funding-paying holds. Entry/exit prices and fees are identical across the
    two runs, so any mid-hold curve gap beyond the accrued funding is a bug;
    the final points already agreed via close-time realization."""
    candles = _long_hold_candles()
    _, base = _run(_CandleSource(candles))
    _, charged = _run(_FundingSource(candles, 0.0001))
    funding_total = _close_row(charged)["funding_usd"]
    assert funding_total < 0.0
    diffs = [c - b for b, c in zip(base.equity_curve, charged.equity_curve)]
    # Mid-hold points now sit BELOW the no-funding run (the accruing cost is
    # marked as it accrues, not banked in one step at close)...
    assert min(diffs) < 0.0
    mid_hold_marked = [d for d in diffs if d < 0.0]
    assert len(mid_hold_marked) > 1  # ...continuously, not on a single bar.
    # No point diverges by more than the whole trade's accrued funding.
    assert min(diffs) >= funding_total - 1e-9
    # And the runs end apart by exactly the realized funding.
    assert diffs[-1] == pytest.approx(funding_total)


# ------------------------------------------------------------------
# HL PR-28 / Snag #57 part 3 — pro-ration derives from OBSERVED spacing
# ------------------------------------------------------------------


def test_funding_ignores_the_declared_interval() -> None:
    """The DECLARED interval cannot change the accrual — only the stream can.

    THE 1440x REGRESSION FIXTURE. ``_bar_seconds`` used to come from
    ``config["bar_interval"]``, so declaring ``1d`` against these 60 s-spaced
    candles yielded 3.0 funding intervals per bar instead of 1/480 — measured at
    $182.34 against the honest $0.13, enough to flip a trade's net above its
    gross. Reachable in production via ``--source archive --interval 1d``
    (archive being the only source with real funding).

    Both runs replay the SAME bytes; only the label differs. Any dependence of
    the accrual on that label is the bug.
    """
    candles = _long_hold_candles()
    _, declared_1m = _run(_FundingSource(candles, 0.0001), bar_interval="1m")
    _, declared_1d = _run(_FundingSource(candles, 0.0001), bar_interval="1d")

    assert _close_row(declared_1d)["funding_usd"] == pytest.approx(
        _close_row(declared_1m)["funding_usd"]
    )


def test_funding_matches_the_hand_computed_per_bar_accrual() -> None:
    """Pin the accrual to arithmetic done by hand, not to the code's own formula.

    One bar of a 60 s stream is (60/3600)/8 = 1/480 of the per-8h funding
    interval. Rebuilding the expectation from the row's own entry price/size and
    the raw rate keeps this from degenerating into ``a == f(b)``: it would still
    fail if ``_accrue_funding`` silently switched back to a declared-interval
    divisor, which is the whole point.
    """
    candles = _long_hold_candles()
    rate = 0.0001
    _, run = _run(_FundingSource(candles, rate), bar_interval="1d")

    entry_row = run.trade_ledger.iloc[0].to_dict()
    exit_row = _close_row(run)
    notional = entry_row["avg_fill_px"] * entry_row["filled_qty"]
    bars_held = (exit_row["ts_ms"] - entry_row["ts_ms"]) / (_OBSERVED_SPACING_SEC * 1000.0)
    per_bar_fraction = (_OBSERVED_SPACING_SEC / _SECONDS_PER_HOUR) / _FUNDING_INTERVAL_HOURS
    expected_cost = -notional * rate * per_bar_fraction * bars_held

    assert exit_row["funding_usd"] == pytest.approx(expected_cost, rel=1e-6)


def test_funding_tracks_a_genuinely_slower_stream() -> None:
    """A real 1 h stream accrues 60x a 1 m stream — spacing is measured, not assumed.

    The complement of the test above: proving the accrual ignores the label is
    only half the claim; it must still RESPOND to the stream's real cadence,
    otherwise a hardcoded 60_000 ms would pass both.
    """
    minute_candles = _long_hold_candles()
    hour_candles = [
        c.model_copy(update={"exchange_ts": BASE_TS + i * 3_600_000})
        for i, c in enumerate(minute_candles)
    ]

    _, minutes = _run(_FundingSource(minute_candles, 0.0001), bar_interval="1m")
    _, hours = _run(_FundingSource(hour_candles, 0.0001), bar_interval="1m")

    assert _close_row(hours)["funding_usd"] == pytest.approx(
        60.0 * _close_row(minutes)["funding_usd"], rel=1e-6
    )
