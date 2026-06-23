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


def _config() -> dict:
    return {**default_backtest_config(bar_interval="1m"), "vol_atr_percentile": 101.0}


def _run(source) -> tuple[PipelineBacktester, object]:
    bt = PipelineBacktester(config=_config(), capital_usd=10_000.0)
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
