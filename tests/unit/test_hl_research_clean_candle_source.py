"""S0 conditioning tests — RESEARCH-001 Phase 0.

Proves ``condition_events`` collapses the WS in-progress candle flood (repeated
same-``exchange_ts`` candle records) to last-wins while passing Trade / L2Book / OI
through untouched and preserving ascending order. Named ``test_hl_*`` so the
``make test-hl`` ``-k "test_hl"`` gate collects it.
"""

from __future__ import annotations

from domain.events import OI, Candle, L2Book, Trade
from domain.types import Side, Timeframe
from research.clean_candle_source import CleanCandleSource, condition_events


def _candle(ts: int, close: float, *, market: str = "BTC", volume: float = 1.0) -> Candle:
    return Candle(
        exchange_ts=ts,
        market=market,
        timeframe=Timeframe.M1,
        open=100.0,
        high=close + 1.0,
        low=99.0,
        close=close,
        volume=volume,
        trades=3,
    )


def _l2(ts: int, *, market: str = "BTC") -> L2Book:
    return L2Book(exchange_ts=ts, market=market, bids=[[100.0, 2.0]], asks=[[100.5, 2.0]])


def _oi(ts: int, *, market: str = "BTC") -> OI:
    return OI(exchange_ts=ts, market=market, open_interest=1000.0, funding_rate=0.0001)


def _trade(ts: int, *, market: str = "BTC") -> Trade:
    return Trade(exchange_ts=ts, market=market, side=Side.LONG, price=100.0, qty=1.0, trade_id=f"t{ts}")


def test_hl_research_conditioning_collapses_same_ts_candle_last_wins() -> None:
    """N in-progress records at one exchange_ts collapse to exactly the LAST."""
    flood = [_candle(60_000, 100.0), _candle(60_000, 100.5), _candle(60_000, 101.0)]
    out = list(condition_events(flood))
    assert len(out) == 1
    assert out[0].close == 101.0


def test_hl_research_conditioning_distinct_ts_preserved() -> None:
    """Candles at ascending distinct ts all survive, in order."""
    events = [_candle(60_000, 100.0), _candle(120_000, 101.0), _candle(180_000, 102.0)]
    out = list(condition_events(events))
    assert [c.exchange_ts for c in out] == [60_000, 120_000, 180_000]
    assert [c.close for c in out] == [100.0, 101.0, 102.0]


def test_hl_research_conditioning_flood_then_next_bar() -> None:
    """A flood at T collapses to last; the next bar at T+60s is untouched."""
    events = [
        _candle(60_000, 100.0),
        _candle(60_000, 100.9),  # final close for the 60s bar
        _candle(120_000, 101.0),
        _candle(120_000, 101.7),  # final close for the 120s bar
    ]
    out = list(condition_events(events))
    assert [(c.exchange_ts, c.close) for c in out] == [(60_000, 100.9), (120_000, 101.7)]


def test_hl_research_conditioning_passes_through_non_candle_events() -> None:
    """Trade / L2Book / OI pass through unchanged and keep their position."""
    l2, oi, trade = _l2(50_000), _oi(55_000), _trade(58_000)
    events = [trade, l2, _candle(60_000, 100.0), _candle(60_000, 100.5), oi]
    out = list(condition_events(events))
    assert out[0] is trade
    assert out[1] is l2
    assert isinstance(out[2], Candle) and out[2].close == 100.5
    assert out[3] is oi
    assert len(out) == 4


def test_hl_research_conditioning_interleaved_symbols_independent() -> None:
    """Same ts but different symbol = different key — both survive, no cross-merge."""
    events = [_candle(60_000, 100.0, market="BTC"), _candle(60_000, 200.0, market="ETH")]
    out = list(condition_events(events))
    assert len(out) == 2
    assert {(c.market, c.close) for c in out} == {("BTC", 100.0), ("ETH", 200.0)}


def test_hl_research_conditioning_empty_and_single() -> None:
    assert list(condition_events([])) == []
    single = _candle(60_000, 100.0)
    out = list(condition_events([single]))
    assert out == [single]


def test_hl_research_clean_candle_source_wraps_a_data_source() -> None:
    """CleanCandleSource.events() applies S0 over a BacktestDataSource-shaped feed."""

    class _Source:
        def events(self):
            return iter([_candle(60_000, 100.0), _candle(60_000, 100.5), _l2(60_000)])

    out = list(CleanCandleSource(_Source()).events())
    assert len(out) == 2
    assert isinstance(out[0], Candle) and out[0].close == 100.5
    assert isinstance(out[1], L2Book)
