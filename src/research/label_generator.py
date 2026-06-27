"""Net-of-fee triple-barrier label generator — RESEARCH-001 §3 S2, §10 (Spike).

Research-only (§9): never imported by the live bot/engine. Replays a Track-A event
source over a primary strategy and emits one net-of-fee ``LabeledRow`` per entry signal.

Reuses the live serve path end-to-end — the train-serve-parity guarantee is by
construction, because the SAME ``OnlineFeatureEngine`` the live bot runs produces the
entry-time feature snapshot (a superset of the parity-proven ``ResearchFeatureBuilder``
1m keys; the engine additionally supplies the 5m EMAs ``hl_trend_continuation`` gates its
direction on, which the 1m-only builder cannot). Pipeline:

    engine → strategy adapter → regime classifier → compute_stop_plan (+ stop hint) →
    compute_target_plan (+ targets hint) → barriers_from_plans → label_triple_barrier

EVERY bar is scanned and each entry is labeled INDEPENDENTLY (overlapping ``[t0, t1]``
windows are purged downstream by CPCV). This is the one behavioural difference from the
single-position ``PipelineBacktester``: no entry is dropped because a prior trade is open.
No optional veto gate (no-trade-zone / volatile / edge-vs-cost) is applied — the meta-
labeler IS the future veto, so the population is the as-deployed primary entries; an entry
is skipped only when the stop or target planner returns None (the live path also aborts).
"""

from __future__ import annotations

from dataclasses import dataclass

from backtest.strategy_adapter import StrategyAdapter
from domain.events import Candle
from exits.stop_engine import StopPlan, compute_stop_plan
from exits.target_planner import TargetPlan, compute_target_plan
from exits.trade_intent_hints import apply_stop_hint, apply_targets_hint
from features.online import OnlineFeatureEngine
from research.label_row import DEFAULT_VARIANT, LabeledRow
from research.labeling import DEFAULT_ROUND_TRIP_BPS, barriers_from_plans, label_triple_barrier
from research.null_redis_ops import NullRedisOps
from strategy.base import Signal
from strategy.regime_classifier import RegimeClassifier

_DEFAULT_MAX_HOLD_BARS = 60
_BAR_INTERVAL_SECONDS: dict[str, float] = {
    "1m": 60.0, "5m": 300.0, "15m": 900.0, "1h": 3600.0, "4h": 14400.0, "1d": 86400.0,
}


@dataclass
class _Entry:
    """One primary-signal entry captured during the scan, labeled in phase 2."""

    symbol: str
    bar_index: int
    signal: Signal
    snapshot: dict
    regime: str
    entry_px: float
    entry_ts_ms: int


def max_hold_bars_from_plan(target_plan: TargetPlan, bar_seconds: float, default: int) -> int:
    """The vertical barrier in bars = ``time_stop_sec / bar_seconds`` (>= 1).

    Falls back to ``default`` when the plan disables the time stop (``time_stop_sec``
    <= 0) or the interval is unknown — so a labeled trade always has a finite horizon.
    """
    time_stop_sec = int(getattr(target_plan, "time_stop_sec", 0) or 0)
    if time_stop_sec <= 0 or bar_seconds <= 0:
        return default
    return max(1, round(time_stop_sec / bar_seconds))


class LabelGenerator:
    """Replay a primary strategy over a data source and label every entry signal."""

    def __init__(
        self,
        *,
        strategy_id: str,
        config: dict,
        round_trip_bps: float = DEFAULT_ROUND_TRIP_BPS,
        default_max_hold_bars: int = _DEFAULT_MAX_HOLD_BARS,
        variant: str = DEFAULT_VARIANT,
    ) -> None:
        self._strategy_id = strategy_id
        self._config = config
        self._round_trip_bps = float(round_trip_bps)
        self._default_max_hold = int(default_max_hold_bars)
        self._variant = variant
        self._bar_seconds = float(
            config.get("bar_seconds")
            or _BAR_INTERVAL_SECONDS.get(str(config.get("bar_interval", "1m")), 60.0)
        )

    def generate(self, source: object) -> list[LabeledRow]:
        """Scan every bar for entries, then label each — returns one row per entry.

        Rows include censored (``complete=False``) entries; the writer drops them.
        """
        bars, entries = self._scan(source)
        rows = (self._label(entry, bars[entry.symbol]) for entry in entries)
        return [row for row in rows if row is not None]

    # ------------------------------------------------------------------
    # Phase 1 — scan every bar, collect entries
    # ------------------------------------------------------------------

    def _scan(self, source: object) -> tuple[dict[str, list[Candle]], list[_Entry]]:
        engine = OnlineFeatureEngine(NullRedisOps())
        adapters: dict[str, StrategyAdapter] = {}
        classifiers: dict[str, RegimeClassifier] = {}
        bars: dict[str, list[Candle]] = {}
        entries: list[_Entry] = []
        for event in source.events():  # type: ignore[attr-defined]
            engine.on_event(event)
            if isinstance(event, Candle):
                self._scan_candle(event, engine, adapters, classifiers, bars, entries)
        return bars, entries

    def _scan_candle(
        self,
        candle: Candle,
        engine: OnlineFeatureEngine,
        adapters: dict[str, StrategyAdapter],
        classifiers: dict[str, RegimeClassifier],
        bars: dict[str, list[Candle]],
        entries: list[_Entry],
    ) -> None:
        symbol = candle.market
        snapshot = self._snapshot_for(engine, candle)
        regime = self._classify(classifiers, symbol, snapshot)
        adapter = adapters.setdefault(symbol, StrategyAdapter(self._strategy_id, self._config))
        symbol_bars = bars.setdefault(symbol, [])
        signal = adapter.on_bar(snapshot)
        if signal is not None:
            entries.append(
                _Entry(symbol, len(symbol_bars), signal, snapshot, regime,
                       float(candle.close), candle.exchange_ts)
            )
        symbol_bars.append(candle)

    @staticmethod
    def _snapshot_for(engine: OnlineFeatureEngine, candle: Candle) -> dict:
        """Engine snapshot with the bar-close mark/oracle overlay + event-time stamp.

        OHLC-derived snapshots carry no OI, so ``mark_px``/``oracle_px`` proxy the bar
        close (the regime classifier needs ``oracle_px``); ``updated_ts_ms`` is the
        event ts so the entry ``t0`` is deterministic on event time, not wall clock.
        """
        snapshot = engine.get_snapshot(candle.market)
        snapshot["mark_px"] = float(candle.close)
        snapshot["oracle_px"] = float(candle.close)
        snapshot["updated_ts_ms"] = candle.exchange_ts
        return snapshot

    def _classify(
        self, classifiers: dict[str, RegimeClassifier], symbol: str, snapshot: dict
    ) -> str:
        classifier = classifiers.get(symbol)
        if classifier is None:
            classifier = RegimeClassifier(self._config)
            classifiers[symbol] = classifier
        decision = classifier.classify(snapshot)
        return decision.regime if decision is not None else "unknown"

    # ------------------------------------------------------------------
    # Phase 2 — label each entry's triple barrier
    # ------------------------------------------------------------------

    def _label(self, entry: _Entry, symbol_bars: list[Candle]) -> LabeledRow | None:
        stop_plan = self._stop_plan(entry)
        if stop_plan is None:
            return None
        target_plan = self._target_plan(entry, stop_plan)
        if target_plan is None:
            return None
        max_hold = max_hold_bars_from_plan(target_plan, self._bar_seconds, self._default_max_hold)
        barrier = barriers_from_plans(
            entry_px=entry.entry_px,
            side=entry.signal.side,
            stop_plan=stop_plan,
            target_plan=target_plan,
            max_hold_bars=max_hold,
        )
        forward = symbol_bars[entry.bar_index + 1 : entry.bar_index + 1 + max_hold]
        label = label_triple_barrier(
            barrier, entry.entry_ts_ms, forward, round_trip_bps=self._round_trip_bps
        )
        return self._row(entry, barrier, label)

    def _stop_plan(self, entry: _Entry) -> StopPlan | None:
        side = entry.signal.side.value
        plan = compute_stop_plan(
            entry.entry_px, side, entry.snapshot, {"regime": entry.regime}, self._config
        )
        return apply_stop_hint(plan, entry.signal.stop_px, entry.entry_px, side, self._config)

    def _target_plan(self, entry: _Entry, stop_plan: StopPlan) -> TargetPlan | None:
        side = entry.signal.side.value
        profile = entry.signal.management_profile
        tp_split = profile.tp_split if profile is not None else None
        plan = compute_target_plan(
            stop_plan, entry.entry_px, side, entry.snapshot, self._config, tp_split
        )
        return apply_targets_hint(plan, entry.signal.targets, entry.entry_px, side)

    def _row(self, entry: _Entry, barrier: object, label: object) -> LabeledRow:
        return LabeledRow(
            features=entry.snapshot,
            y=label.y,
            t0_ms=label.t0_ms,
            t1_ms=label.t1_ms,
            symbol=entry.symbol,
            side=entry.signal.side.value,
            setup_id=entry.signal.setup_id,
            regime=entry.regime,
            entry_px=entry.entry_px,
            stop_px=barrier.stop_px,
            target_px=barrier.target_px,
            gross_r=label.gross_r,
            net_r=label.net_r,
            cost_r=label.cost_r,
            exit_reason=label.exit_reason,
            bars_held=label.bars_held,
            complete=label.complete,
            variant=self._variant,
        )
