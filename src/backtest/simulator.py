"""Hyperliquid backtest simulator with IOC taker execution and funding."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import pandas as pd

from domain import Candle, L2Book, OI, Side
from execution.paper_sim import Order, PaperSim, PaperSimConfig
from features.online import OnlineFeatureEngine


@dataclass
class ExecutionKPIs:
    slippage_p50_bps: float
    slippage_p95_bps: float
    reject_rate: float
    ioc_hit_rate: float
    fill_latency_mock_ms: float


@dataclass
class SimResult:
    equity_curve: pd.Series
    trade_ledger: pd.DataFrame
    exec_kpis: ExecutionKPIs


@dataclass
class _Position:
    qty: float = 0.0
    avg_entry_px: float = 0.0
    opened_ts: int = 0
    last_funding_ts: int = 0
    funding_rate: float = 0.0
    funding_paid_usd: float = 0.0
    funding_intervals_applied: int = 0
    entry_fee_usd: float = 0.0


class _NullRedisOps:
    """Minimal sink for the feature engine's Redis writes during replay."""

    def string_set(self, key: str, value: str, ttl: int | None = None) -> None:
        del key, value, ttl

    def sorted_set_add(self, key: str, mapping: dict) -> None:
        del key, mapping

    def sorted_set_trim(self, key: str, max_count: int) -> None:
        del key, max_count

    def sorted_set_remove_range_by_score(
        self, key: str, min_score: float, max_score: float
    ) -> None:
        del key, min_score, max_score


class BacktestSimulator:
    """Replay historical events through a strategy and simulate IOC fills."""

    FUNDING_INTERVAL_MS = 8 * 60 * 60 * 1000

    def __init__(self, config: dict[str, Any] | None = None) -> None:
        self._config = config or {}
        self._initial_cash = float(self._config.get("initial_cash_usd", 10_000.0))
        self._taker_fee_rate = float(self._config.get("taker_fee_bps", 5.0)) / 10_000.0
        self._maker_fee_rate = float(self._config.get("maker_fee_bps", 2.0)) / 10_000.0
        self._maker_mode = bool(self._config.get("maker_mode", False))
        self._fill_latency_mock_ms = float(self._config.get("fill_latency_mock_ms", 0.0))
        self._paper_sim = PaperSim(
            PaperSimConfig(
                min_notional_usd=float(self._config.get("min_notional_usd", 10.0)),
                oracle_distance_bps=float(self._config.get("oracle_distance_bps", 1_000_000.0)),
                latency_ms=self._fill_latency_mock_ms,
            )
        )
        self._feature_engine = OnlineFeatureEngine(_NullRedisOps())

    def run(self, strategy: object, events: list[object]) -> SimResult:
        self._feature_engine = OnlineFeatureEngine(_NullRedisOps())
        self._cash = self._initial_cash
        self._positions: dict[str, _Position] = {}
        self._latest_books: dict[str, L2Book] = {}
        self._latest_snapshots: dict[str, dict[str, Any]] = {}
        self._latest_prices: dict[str, float] = {}
        self._slippage_samples: list[float] = []
        self._attempted_orders = 0
        self._rejected_orders = 0
        self._full_ioc_hits = 0
        self._trade_rows: list[dict[str, Any]] = []
        self._event_funding_by_symbol: dict[str, float] = {}
        equity_points: list[tuple[int, float]] = []

        ordered_events = sorted(
            enumerate(events),
            key=lambda item: (getattr(item[1], "exchange_ts", 0), item[0]),
        )

        for _, event in ordered_events:
            symbol = getattr(event, "market", None)
            if symbol is None:
                continue

            self._ingest_event(event)
            snapshot = self._latest_snapshots.get(symbol, {"symbol": symbol})
            self._event_funding_by_symbol[symbol] = self._apply_periodic_funding(
                symbol, event.exchange_ts, snapshot
            )

            target_qty = self._strategy_target(strategy, event, snapshot, self._position_qty(symbol))
            if target_qty is not None:
                self._rebalance_to_target(symbol, float(target_qty), event.exchange_ts, snapshot)

            equity_points.append((event.exchange_ts, self._mark_to_market_equity()))

        if hasattr(strategy, "finalize"):
            strategy.finalize()

        equity_curve = pd.Series(
            [value for _, value in equity_points],
            index=[ts for ts, _ in equity_points],
            dtype=float,
        )
        if equity_curve.empty:
            equity_curve = pd.Series([self._initial_cash], index=[0], dtype=float)

        trade_ledger = pd.DataFrame(self._trade_rows)
        if trade_ledger.empty:
            trade_ledger = pd.DataFrame(
                columns=[
                    "ts_ms",
                    "symbol",
                    "action",
                    "requested_qty",
                    "filled_qty",
                    "filled",
                    "avg_fill_px",
                    "fee_usd",
                    "funding_usd",
                    "slippage_bps",
                    "realized_pnl_usd",
                    "equity_after_usd",
                    "reject_reason",
                ]
            )

        return SimResult(
            equity_curve=equity_curve,
            trade_ledger=trade_ledger,
            exec_kpis=self._build_exec_kpis(),
        )

    def _ingest_event(self, event: object) -> None:
        symbol = getattr(event, "market", None)
        if symbol is None:
            return

        self._feature_engine.on_event(event)
        self._latest_snapshots[symbol] = self._feature_engine.get_snapshot(symbol)

        if isinstance(event, L2Book):
            self._latest_books[symbol] = event
            mid = self._mid_from_book(event)
            if mid is not None:
                self._latest_prices[symbol] = mid
        elif isinstance(event, OI):
            if event.mark_px is not None:
                self._latest_prices[symbol] = float(event.mark_px)
            pos = self._positions.get(symbol)
            if pos is not None and event.funding_rate is not None:
                pos.funding_rate = float(event.funding_rate)
        elif isinstance(event, Candle):
            self._latest_prices[symbol] = float(event.close)

    def _strategy_target(
        self,
        strategy: object,
        event: object,
        snapshot: dict[str, Any],
        position_qty: float,
    ) -> float | None:
        if hasattr(strategy, "on_event"):
            return strategy.on_event(event, snapshot, position_qty)
        if callable(strategy):
            return strategy(event, snapshot, position_qty)
        return None

    def _rebalance_to_target(
        self,
        symbol: str,
        target_qty: float,
        ts_ms: int,
        snapshot: dict[str, Any],
    ) -> None:
        current_qty = self._position_qty(symbol)
        if abs(target_qty - current_qty) < 1e-12:
            return

        if current_qty > 0.0 and target_qty < 0.0:
            self._execute_order(symbol, Side.SHORT, current_qty, ts_ms, snapshot)
            current_qty = self._position_qty(symbol)
        elif current_qty < 0.0 and target_qty > 0.0:
            self._execute_order(symbol, Side.LONG, abs(current_qty), ts_ms, snapshot)
            current_qty = self._position_qty(symbol)

        delta = target_qty - current_qty
        if delta > 0.0:
            self._execute_order(symbol, Side.LONG, delta, ts_ms, snapshot)
        elif delta < 0.0:
            self._execute_order(symbol, Side.SHORT, abs(delta), ts_ms, snapshot)

    def _execute_order(
        self,
        symbol: str,
        side: Side,
        qty: float,
        ts_ms: int,
        snapshot: dict[str, Any],
    ) -> None:
        book = self._latest_books.get(symbol)
        if book is None:
            return

        mid_px = self._mid_from_book(book) or self._reference_price(symbol, snapshot, book)
        oracle_px = float(snapshot.get("oracle_px") or snapshot.get("mark_px") or mid_px)
        self._attempted_orders += 1
        fill = self._paper_sim.fill(
            Order(market=symbol, side=side, size=qty),
            book.model_dump(mode="json"),
            oracle_px=oracle_px,
            mid_px=mid_px,
        )

        if fill.reject_reason is not None:
            self._rejected_orders += 1
            self._record_trade_row(
                ts_ms=ts_ms,
                symbol=symbol,
                action="buy" if side == Side.LONG else "sell",
                requested_qty=qty,
                filled_qty=0.0,
                filled=False,
                avg_fill_px=None,
                fee_usd=0.0,
                funding_usd=0.0,
                slippage_bps=None,
                realized_pnl_usd=0.0,
                reject_reason=fill.reject_reason,
            )
            return

        if fill.filled_size <= 0.0 or fill.avg_px is None:
            self._record_trade_row(
                ts_ms=ts_ms,
                symbol=symbol,
                action="buy" if side == Side.LONG else "sell",
                requested_qty=qty,
                filled_qty=0.0,
                filled=False,
                avg_fill_px=None,
                fee_usd=0.0,
                funding_usd=0.0,
                slippage_bps=None,
                realized_pnl_usd=0.0,
                reject_reason=None,
            )
            return

        if fill.filled:
            self._full_ioc_hits += 1
        if fill.slippage_bps is not None:
            self._slippage_samples.append(float(fill.slippage_bps))

        fee_rate = self._maker_fee_rate if self._maker_mode else self._taker_fee_rate
        fill_value = fill.filled_size * fill.avg_px
        fee_usd = fill_value * fee_rate
        realized_pnl = 0.0
        funding_usd = self._event_funding_by_symbol.pop(symbol, 0.0)
        pos = self._positions.get(symbol)

        if side == Side.LONG:
            self._cash -= fill_value + fee_usd
        else:
            self._cash += fill_value - fee_usd

        if pos is None or abs(pos.qty) < 1e-12:
            new_qty = fill.filled_size if side == Side.LONG else -fill.filled_size
            self._positions[symbol] = _Position(
                qty=new_qty,
                avg_entry_px=float(fill.avg_px),
                opened_ts=ts_ms,
                last_funding_ts=ts_ms,
                funding_rate=float(snapshot.get("funding_rate") or 0.0),
                entry_fee_usd=fee_usd,
            )
        elif pos.qty > 0.0 and side == Side.LONG:
            total_qty = pos.qty + fill.filled_size
            pos.avg_entry_px = ((pos.avg_entry_px * pos.qty) + fill_value) / total_qty
            pos.qty = total_qty
            pos.entry_fee_usd += fee_usd
        elif pos.qty < 0.0 and side == Side.SHORT:
            total_qty = abs(pos.qty) + fill.filled_size
            pos.avg_entry_px = ((pos.avg_entry_px * abs(pos.qty)) + fill_value) / total_qty
            pos.qty = -total_qty
            pos.entry_fee_usd += fee_usd
        else:
            pre_close_qty = abs(pos.qty)
            close_qty = min(abs(pos.qty), fill.filled_size)
            direction = 1.0 if pos.qty > 0.0 else -1.0
            entry_fee_share = 0.0 if pre_close_qty <= 0.0 else pos.entry_fee_usd * (close_qty / pre_close_qty)
            realized_pnl = ((float(fill.avg_px) - pos.avg_entry_px) * close_qty * direction) - entry_fee_share - fee_usd
            if pos.funding_intervals_applied == 0:
                funding_usd = self._apply_close_funding(symbol, ts_ms, snapshot)
                pos = self._positions.get(symbol)
            if pos is not None:
                remaining_qty = abs(pos.qty) - close_qty
                if remaining_qty <= 1e-12:
                    del self._positions[symbol]
                else:
                    pos.qty = remaining_qty * direction
                    pos.entry_fee_usd -= entry_fee_share

        self._record_trade_row(
            ts_ms=ts_ms,
            symbol=symbol,
            action="buy" if side == Side.LONG else "sell",
            requested_qty=qty,
            filled_qty=fill.filled_size,
            filled=fill.filled,
            avg_fill_px=float(fill.avg_px),
            fee_usd=fee_usd,
            funding_usd=funding_usd,
            slippage_bps=float(fill.slippage_bps) if fill.slippage_bps is not None else None,
            realized_pnl_usd=realized_pnl - funding_usd,
            reject_reason=None,
        )

    def _apply_periodic_funding(self, symbol: str, ts_ms: int, snapshot: dict[str, Any]) -> float:
        pos = self._positions.get(symbol)
        if pos is None or abs(pos.qty) < 1e-12:
            return 0.0

        if snapshot.get("funding_rate") is not None:
            pos.funding_rate = float(snapshot["funding_rate"])

        elapsed = ts_ms - pos.last_funding_ts
        if elapsed < self.FUNDING_INTERVAL_MS:
            return 0.0

        intervals = elapsed // self.FUNDING_INTERVAL_MS
        price = self._reference_price(symbol, snapshot, self._latest_books.get(symbol))
        total_charge = 0.0
        for _ in range(int(intervals)):
            charge = abs(pos.qty) * price * pos.funding_rate
            if pos.qty < 0.0:
                charge *= -1.0
            self._cash -= charge
            pos.funding_paid_usd += charge
            pos.funding_intervals_applied += 1
            pos.last_funding_ts += self.FUNDING_INTERVAL_MS
            total_charge += charge
        return total_charge

    def _apply_close_funding(self, symbol: str, ts_ms: int, snapshot: dict[str, Any]) -> float:
        pos = self._positions.get(symbol)
        if pos is None or abs(pos.qty) < 1e-12:
            return 0.0

        if snapshot.get("funding_rate") is not None:
            pos.funding_rate = float(snapshot["funding_rate"])

        elapsed = ts_ms - pos.last_funding_ts
        if elapsed <= 0:
            return 0.0

        fraction = min(elapsed / self.FUNDING_INTERVAL_MS, 1.0)
        price = self._reference_price(symbol, snapshot, self._latest_books.get(symbol))
        charge = abs(pos.qty) * price * pos.funding_rate * fraction
        if pos.qty < 0.0:
            charge *= -1.0
        self._cash -= charge
        pos.funding_paid_usd += charge
        pos.last_funding_ts = ts_ms
        return charge

    def _position_qty(self, symbol: str) -> float:
        pos = self._positions.get(symbol)
        return 0.0 if pos is None else pos.qty

    def _reference_price(
        self,
        symbol: str,
        snapshot: dict[str, Any],
        book: L2Book | None,
    ) -> float:
        if snapshot.get("mark_px") is not None:
            return float(snapshot["mark_px"])
        if snapshot.get("oracle_px") is not None:
            return float(snapshot["oracle_px"])
        if book is not None:
            mid = self._mid_from_book(book)
            if mid is not None:
                return mid
        return float(self._latest_prices.get(symbol, 0.0))

    def _mid_from_book(self, book: L2Book) -> float | None:
        if not book.asks or not book.bids:
            return None
        return (float(book.asks[0][0]) + float(book.bids[0][0])) / 2.0

    def _mark_to_market_equity(self) -> float:
        equity = self._cash
        for symbol, pos in self._positions.items():
            equity += pos.qty * self._reference_price(
                symbol,
                self._latest_snapshots.get(symbol, {}),
                self._latest_books.get(symbol),
            )
        return equity

    def _record_trade_row(
        self,
        *,
        ts_ms: int,
        symbol: str,
        action: str,
        requested_qty: float,
        filled_qty: float,
        filled: bool,
        avg_fill_px: float | None,
        fee_usd: float,
        funding_usd: float,
        slippage_bps: float | None,
        realized_pnl_usd: float,
        reject_reason: str | None,
    ) -> None:
        self._trade_rows.append(
            {
                "ts_ms": ts_ms,
                "symbol": symbol,
                "action": action,
                "requested_qty": requested_qty,
                "filled_qty": filled_qty,
                "filled": filled,
                "avg_fill_px": avg_fill_px,
                "fee_usd": fee_usd,
                "funding_usd": funding_usd,
                "slippage_bps": slippage_bps,
                "realized_pnl_usd": realized_pnl_usd,
                "equity_after_usd": self._mark_to_market_equity(),
                "reject_reason": reject_reason,
            }
        )

    def _build_exec_kpis(self) -> ExecutionKPIs:
        slippage_series = pd.Series(self._slippage_samples, dtype=float)
        total_orders = max(self._attempted_orders, 1)
        return ExecutionKPIs(
            slippage_p50_bps=float(slippage_series.quantile(0.5)) if not slippage_series.empty else 0.0,
            slippage_p95_bps=float(slippage_series.quantile(0.95)) if not slippage_series.empty else 0.0,
            reject_rate=self._rejected_orders / total_orders,
            ioc_hit_rate=self._full_ioc_hits / total_orders,
            fill_latency_mock_ms=self._fill_latency_mock_ms,
        )
