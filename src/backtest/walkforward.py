"""Walk-forward runner with strict train/test/embargo window separation."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from backtest.simulator import BacktestSimulator, SimResult


class WalkForwardRunner:
    """Run repeated train/embargo/test splits over event history."""

    def __init__(self, config: dict[str, Any] | None, strategy_class: type) -> None:
        self._config = config or {}
        self._strategy_class = strategy_class

    def run(
        self,
        events: list[object],
        train_days: int,
        test_days: int,
        embargo_days: int,
    ) -> list[SimResult]:
        if not events:
            return []

        ordered = sorted(events, key=lambda event: getattr(event, "exchange_ts", 0))
        first_day = _day_floor(getattr(ordered[0], "exchange_ts"))
        last_day = _day_floor(getattr(ordered[-1], "exchange_ts"))
        results: list[SimResult] = []

        cursor = first_day
        one_day = timedelta(days=1)

        while True:
            train_start = cursor
            train_end = train_start + timedelta(days=train_days)
            test_start = train_end + timedelta(days=embargo_days)
            test_end = test_start + timedelta(days=test_days)
            if test_start > last_day + one_day:
                break

            train_events = _slice_events(ordered, train_start, train_end)
            test_events = _slice_events(ordered, test_start, test_end)
            if not train_events or not test_events:
                break

            strategy = self._strategy_class(self._config)
            if hasattr(strategy, "fit"):
                strategy.fit(train_events)

            simulator = BacktestSimulator(self._config)
            results.append(simulator.run(strategy, test_events))
            cursor = cursor + timedelta(days=test_days)

        return results


def _day_floor(ts_ms: int) -> datetime:
    dt = datetime.fromtimestamp(ts_ms / 1000.0, tz=timezone.utc)
    return datetime(dt.year, dt.month, dt.day, tzinfo=timezone.utc)


def _slice_events(events: list[object], start: datetime, end: datetime) -> list[object]:
    start_ms = int(start.timestamp() * 1000)
    end_ms = int(end.timestamp() * 1000)
    return [
        event
        for event in events
        if start_ms <= getattr(event, "exchange_ts", -1) < end_ms
    ]
