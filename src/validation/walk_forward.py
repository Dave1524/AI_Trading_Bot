"""Walk-forward backtest of the HL exit rules over replayed price paths (SPEC-009 S11.1).

Rolling windows, each split 70% in-sample / 30% out-of-sample (S11.1). Raw HL
events are replayed once via ``ReplayRunner`` (S11.1's named instrument), then each
window's in-sample / out-of-sample slice is driven through a small in-memory
``_SimTradeEngine`` that opens trades on a deliberately-minimal baseline breakout
trigger and manages the EXIT rules under test (ATR stop / R-target / time-stop,
Stories 02-04), recording each trade's realized R. Out-of-sample expectancy is
netted of costs via ``CostAdjustedExpectancy``.

Scope note: this is the OFFLINE exit-engine pre-live gate, distinct from
``backtest.walkforward.WalkForwardRunner`` (HL-PR-07), which measures USD-PnL of a
*fitted* strategy with train/embargo semantics. They are not interchangeable: this
harness measures R-multiple OOS folds + ruin inputs for SPEC-009 S11, and the entry
trigger is intentionally simple because the production entry strategy (TA agent) is
out of scope — only the exit/risk rules are validated here. HL-track only:
``Side.LONG``/``SHORT``, no ``contracts`` import, ``exchange_ts`` is int ms.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import TYPE_CHECKING

from domain import Candle, L2Book, Side
from execution.paper_sim import Order
from exits.time_stop import resolve_time_stop_bars
from features.ta import StreamingATR
from validation.cost_model import CostAdjustedExpectancy

if TYPE_CHECKING:  # pragma: no cover - type hints only, avoids runtime coupling
    from backtest.replay import ReplayRunner
    from execution.paper_sim import PaperSim

_METRIC_KEYS = (
    "n_trades", "win_rate", "avg_win_r", "avg_loss_r",
    "net_ev_r", "max_drawdown_pct", "sharpe",
)


@dataclass
class WalkForwardConfig:
    """Windowing + baseline-entry + cost params for the walk-forward backtest."""

    window_days: int = 30
    step_days: int = 7
    in_sample_frac: float = 0.70          # SPEC-009 S11.1: 70% in / 30% out
    min_trades_for_gate: int = 30
    atr_period: int = 14
    breakout_lookback: int = 1            # bars for the baseline Donchian entry trigger
    risk_pct: float = 0.005               # equity model for max_drawdown_pct
    fee_bps: float = 10.0                 # per-side taker [SPEC-009 S11.1: 0.1%]
    entry_slip_bps: float = 1.0
    stop_slip_bps: float = 2.0
    target_slip_bps: float = 1.0
    avg_funding_bps: float = 0.0          # net funding over avg hold (advisory)
    nominal_notional_usd: float = 1000.0  # sizing for the paper_sim entry fill


@dataclass
class WalkForwardWindow:
    """One rolling fold with in-sample and out-of-sample metric dicts. SPEC-009 S11.1."""

    in_sample_start: date
    in_sample_end: date
    out_of_sample_start: date
    out_of_sample_end: date
    skipped: bool
    in_sample_metrics: dict
    out_of_sample_metrics: dict


@dataclass
class _SimTrade:
    gross_r: float
    stop_distance_pct: float


@dataclass
class _Position:
    side: Side
    entry_px: float
    stop_px: float
    target_px: float
    stop_distance: float
    entry_ts_ms: int
    bars_held: int = 0


class WalkForwardRunner:
    """Replay-driven walk-forward over the exit rules. SPEC-009 S11.1."""

    def __init__(self, replay_runner: "ReplayRunner", paper_sim: "PaperSim", config: WalkForwardConfig) -> None:
        self._replay = replay_runner
        self._paper_sim = paper_sim
        self._config = config

    def run(
        self,
        symbols: list[str],
        date_range: tuple[date, date],
        exit_config: dict,
    ) -> list[WalkForwardWindow]:
        """Return one ``WalkForwardWindow`` per rolling fold (empty if no data)."""
        events = self._load_events(symbols, date_range)
        if not events:
            return []  # AC-08: missing replay files -> empty list, not an exception
        return [self._evaluate_window(events, span, exit_config)
                for span in _rolling_windows(date_range, self._config)]

    def _load_events(self, symbols: list[str], date_range: tuple[date, date]) -> list:
        """Replay the whole range once into a list (ReplayRunner emits in ts order)."""
        events: list = []
        self._replay.replay(symbols, date_range, events.append)
        return events

    def _evaluate_window(self, events: list, span, exit_config: dict) -> WalkForwardWindow:
        is_start, is_end, oos_start, oos_end = span
        in_trades = self._run_engine(_slice(events, is_start, is_end), exit_config)
        out_trades = self._run_engine(_slice(events, oos_start, oos_end), exit_config)
        return WalkForwardWindow(
            in_sample_start=is_start,
            in_sample_end=is_end,
            out_of_sample_start=oos_start,
            out_of_sample_end=oos_end,
            skipped=len(out_trades) < self._config.min_trades_for_gate,
            in_sample_metrics=_metrics_from_trades(in_trades, self._config),
            out_of_sample_metrics=_metrics_from_trades(out_trades, self._config),
        )

    def _run_engine(self, events: list, exit_config: dict) -> list[_SimTrade]:
        engine = _SimTradeEngine(self._config, self._paper_sim, exit_config)
        for event in events:
            engine.on_event(event)
        return engine.trades


class _SimTradeEngine:
    """In-memory trade lifecycle over replayed events (no Redis). SPEC-009 S11.1."""

    def __init__(self, config: WalkForwardConfig, paper_sim: "PaperSim", exit_config: dict) -> None:
        self._cfg = config
        self._paper_sim = paper_sim
        self._k_atr = float(exit_config.get("k_atr", 2.0))
        self._target_r = float(exit_config.get("target_r", exit_config.get("min_r", 2.0)))
        # Bars of the replayed clock, via the one owner (exits/time_stop.py) —
        # the same count the pipeline backtester enforces, so the two harnesses
        # cannot hold a position to different horizons (Snag #67).
        self._time_stop_bars = resolve_time_stop_bars(
            exit_config, context="walk-forward exit config"
        )
        self._atr = StreamingATR(config.atr_period)
        self._highs: deque = deque(maxlen=config.breakout_lookback)
        self._lows: deque = deque(maxlen=config.breakout_lookback)
        self._prev_close: float | None = None
        self._latest_l2: L2Book | None = None
        self._position: _Position | None = None
        self.trades: list[_SimTrade] = []

    def on_event(self, event) -> None:
        if isinstance(event, L2Book):
            self._latest_l2 = event
        elif isinstance(event, Candle):
            self._on_candle(event)

    def _on_candle(self, candle: Candle) -> None:
        atr = self._atr.update(candle.high, candle.low, self._prev_close)
        if self._position is not None:
            self._manage_open(candle)
        elif atr is not None:
            self._maybe_enter(candle, atr)
        self._highs.append(candle.high)
        self._lows.append(candle.low)
        self._prev_close = candle.close

    def _maybe_enter(self, candle: Candle, atr: float) -> None:
        if not self._highs:
            return
        stop_distance = self._k_atr * atr
        if stop_distance <= 0:
            return
        if candle.close > max(self._highs):
            self._open(candle, Side.LONG, stop_distance)
        elif candle.close < min(self._lows):
            self._open(candle, Side.SHORT, stop_distance)

    def _open(self, candle: Candle, side: Side, stop_distance: float) -> None:
        entry_px = self._entry_fill(candle, side)
        sign = 1.0 if side == Side.LONG else -1.0
        self._position = _Position(
            side=side,
            entry_px=entry_px,
            stop_px=entry_px - sign * stop_distance,
            target_px=entry_px + sign * self._target_r * stop_distance,
            stop_distance=stop_distance,
            entry_ts_ms=candle.exchange_ts,
        )

    def _entry_fill(self, candle: Candle, side: Side) -> float:
        """Realistic entry via paper_sim against the latest L2 snapshot; else bar close."""
        if self._latest_l2 is None or candle.close <= 0:
            return candle.close
        order = Order(market=candle.market, side=side, size=self._cfg.nominal_notional_usd / candle.close)
        snapshot = {"bids": self._latest_l2.bids, "asks": self._latest_l2.asks}
        result = self._paper_sim.fill(order, snapshot, oracle_px=candle.close, mid_px=candle.close)
        return result.avg_px if result.avg_px else candle.close

    def _manage_open(self, candle: Candle) -> None:
        pos = self._position
        exit_px = _exit_price(pos, candle)
        if exit_px is None:
            pos.bars_held += 1
            if self._time_stop_bars > 0 and pos.bars_held >= self._time_stop_bars:
                exit_px = candle.close
        if exit_px is None:
            return
        sign = 1.0 if pos.side == Side.LONG else -1.0
        gross_r = sign * (exit_px - pos.entry_px) / pos.stop_distance
        self.trades.append(_SimTrade(gross_r=gross_r, stop_distance_pct=pos.stop_distance / pos.entry_px))
        self._position = None


def _exit_price(pos: _Position, candle: Candle) -> float | None:
    """Worst-case bar-based exit: stop is checked before target. None if neither hit."""
    if pos.side == Side.LONG:
        if candle.low <= pos.stop_px:
            return pos.stop_px
        if candle.high >= pos.target_px:
            return pos.target_px
        return None
    if candle.high >= pos.stop_px:
        return pos.stop_px
    if candle.low <= pos.target_px:
        return pos.target_px
    return None


def _rolling_windows(date_range: tuple[date, date], cfg: WalkForwardConfig):
    """Yield (is_start, is_end, oos_start, oos_end) folds; 70/30 split, step_days stride."""
    start, end = date_range
    in_days = max(1, round(cfg.window_days * cfg.in_sample_frac))
    cursor = start
    while cursor + timedelta(days=cfg.window_days - 1) <= end:
        is_start = cursor
        is_end = cursor + timedelta(days=in_days - 1)
        oos_start = is_end + timedelta(days=1)
        oos_end = cursor + timedelta(days=cfg.window_days - 1)
        yield (is_start, is_end, oos_start, oos_end)
        cursor = cursor + timedelta(days=cfg.step_days)


def _slice(events: list, start_day: date, end_day: date) -> list:
    """Events whose exchange_ts (ms) falls in [start_day 00:00, end_day+1 00:00) UTC."""
    lo = _midnight_ms(start_day)
    hi = _midnight_ms(end_day + timedelta(days=1))
    return [e for e in events if lo <= getattr(e, "exchange_ts", -1) < hi]


def _midnight_ms(day: date) -> int:
    return int(datetime(day.year, day.month, day.day, tzinfo=timezone.utc).timestamp() * 1000)


def _metrics_from_trades(trades: list[_SimTrade], cfg: WalkForwardConfig) -> dict:
    """Net-of-cost expectancy + drawdown + sharpe for a set of trades. SPEC-009 S7/S11.1."""
    n = len(trades)
    if n == 0:
        return {key: 0.0 for key in _METRIC_KEYS}

    r_values = [t.gross_r for t in trades]
    wins = [r for r in r_values if r > 0]
    losses = [-r for r in r_values if r <= 0]
    win_rate = len(wins) / n
    # avg_win_r / avg_loss_r are GROSS per-side R; the cost adjustment is applied
    # below at the expectancy level (net_ev_r). Callers wanting a net per-side edge
    # for downstream MC should net costs themselves (SPEC-009 S11.2).
    avg_win_r = sum(wins) / len(wins) if wins else 0.0
    avg_loss_r = sum(losses) / len(losses) if losses else 0.0
    # Floor only triggers on degenerate windows (every trade had a 0 stop distance);
    # a real window always has positive stop distances.
    mean_stop_pct = sum(t.stop_distance_pct for t in trades) / n

    net = CostAdjustedExpectancy.compute(
        win_rate=win_rate,
        avg_win_r=avg_win_r,
        avg_loss_r=avg_loss_r,
        entry_slip_bps=cfg.entry_slip_bps,
        stop_slip_bps=cfg.stop_slip_bps,
        target_slip_bps=cfg.target_slip_bps,
        fee_bps=cfg.fee_bps,
        avg_funding_bps=cfg.avg_funding_bps,
        stop_distance_pct=mean_stop_pct if mean_stop_pct > 0 else 0.01,
    )
    return {
        "n_trades": n,
        "win_rate": win_rate,
        "avg_win_r": avg_win_r,
        "avg_loss_r": avg_loss_r,
        "net_ev_r": net.net_ev_r,
        "max_drawdown_pct": _max_drawdown_pct(r_values, cfg.risk_pct),
        "sharpe": _sharpe(r_values),
    }


def _max_drawdown_pct(r_values: list[float], risk_pct: float) -> float:
    """Peak-relative max drawdown of the fixed-fractional equity curve (fraction)."""
    equity = 1.0
    peak = 1.0
    max_dd = 0.0
    for r in r_values:
        equity *= max(1.0 + r * risk_pct, 0.0)
        peak = max(peak, equity)
        max_dd = max(max_dd, (peak - equity) / peak)
    return max_dd


def _sharpe(r_values: list[float]) -> float:
    """Per-trade information ratio (mean/std of realized R). 0 if degenerate."""
    n = len(r_values)
    if n < 2:
        return 0.0
    mean = sum(r_values) / n
    variance = sum((r - mean) ** 2 for r in r_values) / n
    std = variance ** 0.5
    return mean / std if std > 0 else 0.0
