"""Drive ONE open position through a hand-written bar sequence, white-box.

Shared by the exit-policy behaviour suites (intrabar stop moves, exit-bar
excursion, exit timing). White-box (``_reset`` + ``_manage_open``) rather than
``run()`` for the same reason the golden traces are: ``run()`` mints a uuid4,
stamps the wall clock and shells out to git, none of which belongs in an
exit-policy assertion.

Lives here rather than inside one test module because three suites need the same
rig, and a stop-policy fixture that drifts between copies is precisely the
Shotgun-Surgery trap these tests exist to catch.
"""

from __future__ import annotations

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

FEE_BPS = 2.5
SLIP_BPS = 3.5
ENTRY = 50_000.0
R_DIST = 150.0
LONG_STOP = ENTRY - R_DIST  # 49_850
SHORT_STOP = ENTRY + R_DIST  # 50_150
TP1_LONG, TP2_LONG = 50_300.0, 50_600.0
TP1_SHORT, TP2_SHORT = 49_700.0, 49_400.0
SIZE = 0.01

_FIRST_TS_MS = 60_000
_BAR_MS = 60_000

Bar = tuple[float, float, float, float]  # (open, high, low, close)


def candle(index: int, bar: Bar) -> Candle:
    open_px, high, low, close = bar
    return Candle(
        exchange_ts=_FIRST_TS_MS + index * _BAR_MS,
        market="BTC",
        timeframe=Timeframe.M1,
        open=open_px,
        high=high,
        low=low,
        close=close,
        volume=10.0,
        trades=0,
    )


def bar_index_of_ts(exit_ts_ms: float) -> int:
    """Invert ``candle()``'s stamping so timing assertions read in bar numbers."""
    return int((int(exit_ts_ms) - _FIRST_TS_MS) // _BAR_MS)


def drive_position(
    *,
    side: Side,
    stop_px: float,
    bars: tuple[Bar, ...],
    target_px: float | None = None,
    tp_targets_px: tuple[float, ...] = (),
    tp_fractions: tuple[float, ...] = (),
    breakeven_enabled: bool = False,
    breakeven_at_r: float = 1.0,
    atr_1m: float | None = None,
    trail_k: float | None = None,
    time_stop_bars: int = 0,
) -> dict[str, Any]:
    """Drive one position through ``bars`` and return its journal row.

    The returned dict is the committed journal row plus white-box extras under
    ``_``-prefixed keys, so a test can assert on persisted accounting and on
    structural facts (which legs banked, whether the position survived the bar)
    in the same place.
    """
    db = DatabaseManager(":memory:")
    hl_fills_repo.initialize_journal(db)
    config = {
        **default_backtest_config(),
        "taker_fee_bps": FEE_BPS,
        "slippage_bps": SLIP_BPS,
        "chandelier_period": 1,
        "time_stop_bars": time_stop_bars,
    }
    bt = PipelineBacktester(config=config, capital_usd=100_000.0, variant="bt_driver")
    bt._reset("hl_v_reversal", db)
    bt._pos = _OpenPosition(
        trade_id="BTC-driver",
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
        breakeven_at_r=breakeven_at_r,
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
    stop_px_by_bar: list[float] = []
    for index, bar in enumerate(bars):
        if bt._pos is None:
            break
        bt._last_close = bar[3]
        bt._last_ts = _FIRST_TS_MS + index * _BAR_MS
        bt._manage_open(candle(index, bar), snapshot)
        stop_px_by_bar.append(bt._pos.stop_px if bt._pos is not None else float("nan"))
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
    row["_stop_px_by_bar"] = stop_px_by_bar
    row["_exit_bar_index"] = bar_index_of_ts(row["exit_ts_ms"])
    return row
