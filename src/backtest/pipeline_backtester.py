"""PipelineBacktester — replay a strategy through the full HL pipeline over OHLC.

Wires the REAL pure functions (no live agents, no Redis): feature engine → strategy
adapter → risk gates (no-trade-zone, volatile, stop plan, target plan, edge-vs-cost,
stop-derived sizing) → intrabar exit resolver → fee accounting → journal. The output
is a ``SimResult`` (equity curve + trade ledger) consumable by ``reports.compute_metrics``,
plus R-tagged rows in ``hl_trade_journal`` (``variant=`` the run's tag) that the existing
scorecard / expectancy stack reads back.

Stubs for live-coupled stages (single-symbol Phase 1): allocator active-set =
strategy-under-test active; positions / PnL / exposure / heat = backtest-tracked
state reset per run; ``mark_px``/``oracle_px`` = bar close; funding = 0 when absent.
Regime is computed offline at entry time by ``RegimeClassifier`` (close as oracle_px
proxy) — entry-time, not the live close-time debt.
"""

from __future__ import annotations

import hashlib
import time
from dataclasses import dataclass
from typing import Any
from uuid import uuid4

import pandas as pd

from backtest.bar_exit_resolver import ExitContext, resolve_bar_exit, resolve_bar_ladder_exit
from backtest.data_source import BacktestDataSource
from backtest.journal_bridge import (
    DEFAULT_BACKTEST_VARIANT,
    build_closed_trade,
    record_backtest_trade,
)
from backtest.run_manifest import (
    EXECUTION_MODEL_VERSION,
    BacktestRunManifest,
    canonical_json,
    code_revision,
    config_hash,
    source_provenance,
)
from backtest.simulator import ExecutionKPIs, SimResult, _NullRedisOps
from backtest.strategy_adapter import StrategyAdapter
from domain.events import Candle
from domain.types import Side
from exits.chandelier import ChandelierTrail
from exits.default_management_profiles import DEFAULT_MANAGEMENT_PROFILES
from exits.ratchet import is_runner_phase, next_ratchet_stop_px
from exits.stop_engine import StopPlan, compute_stop_plan
from exits.target_planner import TargetPlan, compute_target_plan
from exits.trade_intent_hints import apply_stop_hint, apply_targets_hint
from features.online import OnlineFeatureEngine
from market_data.candles import bar_interval_seconds
from risk.hl_edge_vs_cost import edge_vs_cost_reason
from risk.hl_no_trade_zone import no_trade_zone_reason
from risk.hl_sizing import compute_size_from_stop
from risk.hl_volatile_gate import volatile_regime_reason
from storage import backtest_run_repo, hl_fills_repo
from storage.database import DatabaseManager
from strategy.regime_classifier import RegimeClassifier

_BPS = 10_000.0
_DEFAULT_TAKER_FEE_BPS = 2.5  # per leg (≈ 5 bps round trip), mirrors PaperSim
_DEFAULT_SLIPPAGE_BPS = 0.0  # per leg; 0 = back-compat (sim charged no slippage historically)
# Track-A honest cost: 2.5 fee + 3.5 slip per leg = 12 bps round trip — the live
# cost floor the as-deployed path pays (brief AC6). The archive preset charges it
# by default; OHLC (Track B) keeps 0 slip for back-compat unless overridden.
_DEFAULT_ARCHIVE_SLIPPAGE_BPS = 3.5
_DEFAULT_CHANDELIER_PERIOD = 3
# Every OHLC source (yahoo/hl) stamps synthetic uniform timestamps 60_000 ms apart —
# one base ``Timeframe.M1`` candle per source bar regardless of ``--interval`` (see
# yahoo_source / hl_source). A strategy that samples ONE close per bar window buckets
# on ``updated_ts_ms // *_bar_interval_ms``; its knob must therefore equal that 60_000
# spacing or it under-samples. hl_ewmac shipped a 86_400_000 (1d) default → a 1440×
# under-sample → its 256-bar warmup was never reached on any OHLC run (0 trades). The
# preset pins EVERY per-strategy bar-window knob to the synthetic spacing so one source
# bar advances every strategy's sampler by exactly one bar.
_SYNTHETIC_BAR_INTERVAL_MS = 60_000
_BAR_INTERVAL_MS_KNOBS = (
    "ewmac_bar_interval_ms",
    "carry_bar_interval_ms",
    "v_reversal_bar_interval_ms",
)
# Ladder runner trail k (fix-hl-backtest-ratchet-exit-style): regime-independent,
# mirrors live's ``tp_cfg.get("k_trail", 3.0)`` used uniformly for the runner-only
# Chandelier (REC 2) — unlike the legacy whole-position trail, which instead reads
# the regime-adaptive ``target_plan.trailing_atr_multiplier``.
_DEFAULT_K_TRAIL_RUNNER = 3.0

# The snapshot ``funding_rate`` is the per-8h HL rate (domain/events.py, SPEC-009 S5.1).
# Funding accrues continuously; the backtest charges/credits it per held bar pro-rated
# by the bar's wall-clock fraction of the funding interval.
_FUNDING_INTERVAL_HOURS = 8.0
_SECONDS_PER_HOUR = 3600.0


# Interval-appropriate stop floors (fix-hl-interval-aware-stop-cost-floor). The 10 bps
# ``min_atr_pct`` floor is calibrated for 1m noise; on a daily bar (range often >100 bps)
# it places the stop a fraction of the move away, inflating R multiples and Sharpe. These
# widen the floor to each interval's noise band. k_atr is NOT overridden — k × ATR already
# scales with interval because the snapshot ATR is the fed-bar's ATR.
_STOP_PARAMS_BY_INTERVAL: dict[str, dict[str, Any]] = {
    "1h": {"min_atr_pct": 0.0050},  # 50 bps floor — hourly noise band (> 36 bps cost floor)
    "1d": {"min_atr_pct": 0.0100},  # 100 bps floor — daily noise band
}

# Per-interval strategy params (fix-hl-timeframe-aware-strategy-params). The retest band is
# an ATR fraction (auto-scales with no constant); rel_volume_min is the per-interval knob.
# COUNTERINTUITIVE (verified on BTC-USD 2021-2024 daily): a daily breakout demands a LOWER,
# not higher, multiplier — daily volume is smoother so relative-volume spikes are smaller
# (p95 ≈ 1.6 vs the 1m world). The brief's 2.2 prior starves the setup to 0 trades; 1.8 (the
# detected-break threshold) fires ~5 and keeps the high-conviction breaks that actually retest.
# Nested interval → setup; live 1m is a pure no-op fallback.
_TIMEFRAME_PARAMS: dict[str, dict[str, dict[str, Any]]] = {
    "1d": {"hl_abrupte_ontsnapping": {"rel_volume_min": 1.8}},
}


def default_backtest_config(bar_interval: str = "1d") -> dict[str, Any]:
    """A price-action-mode config preset for OHLC research runs.

    Microstructure gates OFF (no order book on OHLC); the optional-veto gates
    (edge-vs-cost, no-trade-zone, volatile-veto) default OFF so a run produces
    trades with current SPEC-009 stop/target/sizing defaults. Tuning these per
    timeframe is the documented follow-up (the M1 thresholds do not transfer).

    ``bar_interval`` stamps the source interval so the stop engine overlays
    interval-appropriate stop floors (``_STOP_PARAMS_BY_INTERVAL``); the cost
    floor is enabled here too so HTF backtests match live's fee-aware sizing.

    Every per-strategy bar-window knob is pinned to the OHLC sources' 60_000-ms
    synthetic spacing (``_BAR_INTERVAL_MS_KNOBS``) so each source bar advances a
    strategy's close sampler by exactly one bar — the parity that the hl_ewmac
    0-trades bug (a 1d bucket over a 1m-spaced stream) violated.
    """
    bar_interval_knobs = {
        knob: _SYNTHETIC_BAR_INTERVAL_MS for knob in _BAR_INTERVAL_MS_KNOBS
    }
    return {
        **bar_interval_knobs,
        "require_microstructure_gates": False,
        "risk_per_trade_pct": 0.005,
        "max_leverage": 3.0,
        "taker_fee_bps": _DEFAULT_TAKER_FEE_BPS,
        "slippage_bps": _DEFAULT_SLIPPAGE_BPS,
        "chandelier_period": _DEFAULT_CHANDELIER_PERIOD,
        "time_stop_bars": 0,  # 0 = disabled; bar-count time-stop (not wall-clock)
        "edge_vs_cost_enabled": False,
        "no_trade_zone_enabled": False,
        "volatile_regime_mode": "off",
        "bar_interval": str(bar_interval),
        "stop_params_by_interval": _STOP_PARAMS_BY_INTERVAL,
        "min_stop_cost_mult": 3.0,
        "edge_vs_cost_round_trip_bps": 12.0,
        "timeframe_params": _TIMEFRAME_PARAMS,
        # fix-hl-backtest-ratchet-exit-style: stop management once a tp_split ladder
        # is present. "ratchet" matches current live behavior (stop -> entry after
        # TP1, -> TP(k-1) after TPk, then Chandelier-trail the runner); "frozen"
        # never moves the stop from its initial level (the research A/B toggle).
        "exit_style": "ratchet",
        # fix-hl-backtest-ratchet-exit-style-parity: without this, no strategy ever
        # gets a tp_split ladder in the harness (management_profile_for() resolves to
        # None), so --exit-style ratchet/frozen has nothing to act on and silently
        # replays as identical single-target trades — not the as-deployed behavior
        # the harness exists to measure. Same source live uses (run_hl.py).
        "management_profiles": DEFAULT_MANAGEMENT_PROFILES,
    }


def default_archive_config(bar_interval: str = "1m") -> dict[str, Any]:
    """Track-A preset: the as-deployed microstructure-gated pipeline over the archive.

    Identical to the OHLC research preset (``default_backtest_config``) EXCEPT:

    - **microstructure gates ON** (``require_microstructure_gates=True``) — the
      recorded L2 book feeds ``l2_imbalance`` and the real OI stream feeds
      ``funding_rate``, so the entry confirmation runs exactly as live. This is
      the one fidelity question the archive can answer: does feeding the gated
      pipeline real L2 + funding change which trades fire vs Track B's gates-OFF
      OHLC approximation, and by how much.
    - **honest live cost** — 2.5 fee + 3.5 slip per leg (12 bps round trip), the
      cost floor the live path pays. Track B leaves slip at 0 for back-compat.

    The recorded candle stream is 1m, so ``bar_interval`` defaults to ``"1m"`` —
    the as-deployed live cadence (no HTF stop-floor overlay; the live 1m floor
    governs). The optional-veto gates (edge-vs-cost, no-trade-zone, volatile)
    stay OFF as in Track B so the ON/OFF divergence is attributable to the
    microstructure gate alone.
    """
    config = default_backtest_config(bar_interval=bar_interval)
    config["require_microstructure_gates"] = True
    config["slippage_bps"] = _DEFAULT_ARCHIVE_SLIPPAGE_BPS
    return config


@dataclass
class _OpenPosition:
    """Backtest-tracked state for one open position."""

    trade_id: str
    symbol: str
    side: Side
    setup_id: str
    entry_px: float
    entry_ts_ms: int
    size: float
    initial_stop_px: float
    r_distance: float
    stop_px: float
    stop_reason: str
    target_px: float | None
    regime: str
    risk_pct: float
    entry_fee: float
    entry_slippage: float
    breakeven_enabled: bool
    breakeven_at_r: float
    trail: ChandelierTrail | None
    bars_held: int = 0
    breakeven_done: bool = False
    mae_px: float = 0.0
    mfe_px: float = 0.0
    funding_usd: float = 0.0  # accrued funding over the hold (B2: +cost / -credit)
    # fix-hl-backtest-ratchet-exit-style: multi-rung ladder (empty = legacy single
    # target/trail path, untouched). Mirrors live's _OpenPosition ladder fields.
    initial_size: float = 0.0
    tp_targets_px: tuple[float, ...] = ()
    tp_fractions: tuple[float, ...] = ()
    tranches_filled: int = 0
    closed_size: float = 0.0
    closed_notional: float = 0.0
    runner_trailing: bool = False
    exit_style: str = "ratchet"
    # Net PnL (post-fee/slippage) already realized by banked tranches — the
    # runner's own close (_close) adds its own leg on top so the journal/ledger
    # report the WHOLE trade's net, not just the final leg's.
    realized_tranche_net: float = 0.0


class PipelineBacktester:
    """Replay one strategy through the full pipeline over a ``BacktestDataSource``."""

    def __init__(
        self,
        *,
        config: dict[str, Any],
        capital_usd: float,
        variant: str = DEFAULT_BACKTEST_VARIANT,
    ) -> None:
        self._config = config
        self._capital_usd = capital_usd
        self._variant = variant
        self._fee_frac = float(config.get("taker_fee_bps", _DEFAULT_TAKER_FEE_BPS)) / _BPS
        self._slippage_bps = float(config.get("slippage_bps", _DEFAULT_SLIPPAGE_BPS))
        self._slippage_frac = self._slippage_bps / _BPS
        self._chandelier_period = int(config.get("chandelier_period", _DEFAULT_CHANDELIER_PERIOD))
        self._time_stop_bars = int(config.get("time_stop_bars", 0))
        self._k_trail_runner = float(config.get("k_trail", _DEFAULT_K_TRAIL_RUNNER))
        # Funding accrual (B2): per-bar wall-clock fraction of the per-8h funding interval.
        bar_interval = str(config.get("bar_interval", "1d"))
        self._bar_seconds = float(
            config.get("bar_seconds", bar_interval_seconds(bar_interval, default=86400.0))
        )

    def run(
        self,
        strategy_id: str,
        source: BacktestDataSource,
        *,
        db: DatabaseManager | None = None,
    ) -> SimResult:
        """Replay ``strategy_id`` over ``source``; persist journal rows when ``db`` set.

        P2 run-provenance lifecycle (slice 1): ``_reset`` mints the run_id and
        raises for an unknown strategy BEFORE any manifest row exists; a 'running'
        manifest is inserted immediately after, before a single event is consumed.
        The ``try`` wraps the ``for`` statement itself — not just its body —
        because a source's ``events()`` generator (e.g. ``ArchiveDataSource`` over
        a corrupt gzip) only executes its body on the first ``next()``, so a load
        failure surfaces from the iteration protocol. A failure marks the run
        'failed' with the ORIGINAL exception re-raised (a failing ``fail()`` call
        itself is caught separately so it cannot mask the real error); success
        reconciles the closed-trade count against what actually persisted and
        marks the run 'completed'. No journal rollback on failure — trade rows
        commit per-trade, so 'failed' is an out-of-band exclusion marker, not a
        transactional undo.
        """
        self._reset(strategy_id, db)
        if db is not None:
            self._start_manifest(strategy_id, source)
        try:
            for event in source.events():
                self._fold_event(event)
                if isinstance(event, Candle):
                    self._on_candle(event)
                else:
                    # Non-candle events (e.g. OI carrying funding_rate) feed the
                    # engine so the next candle's snapshot reflects the macro
                    # state. Funding-aware sources interleave OI events to drive
                    # carry accrual (B2).
                    self._engine.on_event(event)
            self._flush_open_position()
            result = self._build_result()
        except BaseException as exc:
            if self._db is not None:
                try:
                    self._fail_manifest(exc)
                except Exception as fail_exc:
                    # A failing fail() must never mask the original error — chain
                    # it as the cause and re-raise the ORIGINAL exception.
                    raise exc from fail_exc
            raise
        if db is not None:
            self._complete_manifest()
        return result

    # ------------------------------------------------------------------
    # Run lifecycle
    # ------------------------------------------------------------------

    def _reset(self, strategy_id: str, db: DatabaseManager | None) -> None:
        self._run_id = uuid4().hex
        self._adapter = StrategyAdapter(strategy_id, self._config)
        self._engine = OnlineFeatureEngine(_NullRedisOps())
        self._regime = RegimeClassifier(self._config)
        self._db = db
        self._digest = hashlib.sha256()
        self._event_count = 0
        if db is not None:
            hl_fills_repo.initialize_journal(db)
            backtest_run_repo.initialize_backtest_runs(db)
        self._pos: _OpenPosition | None = None
        self._realized_net = 0.0
        self._total_r = 0.0
        self._trade_seq = 0
        self._closed_count = 0
        self._rows: list[dict[str, Any]] = []
        self._equity_points: list[tuple[int, float]] = []
        self._last_close = 0.0
        self._last_ts = 0

    def _fold_event(self, event: Any) -> None:
        """Fold one event into the run's event-stream digest (P2/P7 provenance)."""
        payload = {"type": type(event).__name__, **event.model_dump()}
        self._digest.update(canonical_json(payload).encode("utf-8"))
        self._event_count += 1

    def _start_manifest(self, strategy_id: str, source: BacktestDataSource) -> None:
        manifest = BacktestRunManifest(
            run_id=self._run_id,
            strategy_id=strategy_id,
            variant=self._variant,
            provenance=source_provenance(source),
            config=self._config,
            config_sha256=config_hash(self._config),
            code_revision=code_revision(),
            execution_model_version=EXECUTION_MODEL_VERSION,
            started_at=time.time(),
        )
        backtest_run_repo.start(self._db, manifest)

    def _complete_manifest(self) -> None:
        backtest_run_repo.complete(
            self._db,
            self._run_id,
            expected_trade_count=self._closed_count,
            persisted_trade_count=self._persisted_trade_count(),
            event_digest=self._digest.hexdigest(),
            event_count=self._event_count,
            assumption_flags={},
        )

    def _fail_manifest(self, exc: BaseException) -> None:
        backtest_run_repo.fail(self._db, self._run_id, f"{type(exc).__name__}: {exc}")

    def _persisted_trade_count(self) -> int:
        cursor = self._db.execute(
            "SELECT COUNT(*) AS n FROM hl_trade_journal WHERE run_id = ? AND variant = ?",
            (self._run_id, self._variant),
        )
        row = cursor.fetchone()
        return int(row["n"]) if row is not None else 0

    def _on_candle(self, candle: Candle) -> None:
        self._engine.on_event(candle)
        snapshot = self._snapshot_for(candle)
        regime = self._classify(snapshot)
        self._last_close = float(candle.close)
        self._last_ts = candle.exchange_ts

        if self._pos is not None:
            self._manage_open(candle, snapshot)
        if self._pos is None:
            self._try_enter(candle, snapshot, regime)
        self._equity_points.append((candle.exchange_ts, self._equity(self._last_close)))

    def _snapshot_for(self, candle: Candle) -> dict[str, Any]:
        """Feature snapshot with bar-close price overlay + event-time stamping.

        OHLC sources carry no OI event, so ``mark_px``/``oracle_px`` are absent;
        we proxy both with the bar close. ``updated_ts_ms`` is overridden with the
        event's ``exchange_ts`` (the engine stamps wall-clock) so bar-bucketing
        and staleness logic are deterministic on event time (AC8).
        """
        snapshot = self._engine.get_snapshot(candle.market)
        snapshot["mark_px"] = float(candle.close)
        snapshot["oracle_px"] = float(candle.close)
        snapshot["updated_ts_ms"] = candle.exchange_ts
        return snapshot

    def _classify(self, snapshot: dict[str, Any]) -> str:
        decision = self._regime.classify(snapshot)
        return decision.regime if decision is not None else "unknown"

    # ------------------------------------------------------------------
    # Entry: the pure risk pipeline
    # ------------------------------------------------------------------

    def _try_enter(self, candle: Candle, snapshot: dict[str, Any], regime: str) -> None:
        signal = self._adapter.on_bar(snapshot)
        if signal is None:
            return
        entry_px = float(candle.close)
        if not self._entry_gates_pass(signal.side, entry_px, snapshot, regime):
            return
        stop_plan = self._stop_plan(signal, entry_px, snapshot, regime)
        if stop_plan is None:
            return
        target_plan = self._target_plan(signal, stop_plan, entry_px, snapshot)
        if target_plan is None:
            return
        if edge_vs_cost_reason(target_plan, entry_px, self._config) is not None:
            return
        size = self._size(signal, entry_px, stop_plan)
        if size <= 0.0:
            return
        self._open_position(signal, candle, stop_plan, target_plan, size, regime)

    def _entry_gates_pass(
        self, side: Side, entry_px: float, snapshot: dict[str, Any], regime: str
    ) -> bool:
        # B8b parity: the veto is 1m-scoped. self._config carries the run's
        # bar_interval (default_backtest_config), so a 1d run is exempt exactly as
        # the live risk agent exempts a 1d setup — no train-serve skew.
        bar_interval = str(self._config.get("bar_interval", "1m"))
        if no_trade_zone_reason(side, entry_px, snapshot, self._config, bar_interval) is not None:
            return False
        if volatile_regime_reason({"regime": regime}, self._config) is not None:
            return False
        return True

    def _stop_plan(
        self, signal: Any, entry_px: float, snapshot: dict[str, Any], regime: str
    ) -> StopPlan | None:
        plan = compute_stop_plan(
            entry_px, signal.side.value, snapshot, {"regime": regime}, self._config
        )
        return apply_stop_hint(plan, signal.stop_px, entry_px, signal.side.value, self._config)

    def _target_plan(
        self, signal: Any, stop_plan: StopPlan, entry_px: float, snapshot: dict[str, Any]
    ) -> TargetPlan | None:
        profile = signal.management_profile
        tp_split = profile.tp_split if profile is not None else None
        plan = compute_target_plan(
            stop_plan, entry_px, signal.side.value, snapshot, self._config, tp_split
        )
        return apply_targets_hint(plan, signal.targets, entry_px, signal.side.value)

    def _size(self, signal: Any, entry_px: float, stop_plan: StopPlan) -> float:
        signal.price = entry_px
        sizing_cfg = {**self._config, "reduce_size": stop_plan.reduce_size_signal}
        return compute_size_from_stop(signal, self._capital_usd, stop_plan.stop_distance, sizing_cfg)

    def _open_position(
        self,
        signal: Any,
        candle: Candle,
        stop_plan: StopPlan,
        target_plan: TargetPlan,
        size: float,
        regime: str,
    ) -> None:
        entry_px = float(candle.close)
        tp_targets_px = target_plan.targets_px
        tp_fractions = target_plan.tranche_fractions
        if tp_targets_px:
            # Ladder present: the multi-rung scale-out (_manage_ladder) owns exits —
            # the whole-position trail/fixed-target choice below is a no-ladder-only
            # concern (a lazily-created runner-only trail takes over once exhausted).
            target_px, trail = tp_targets_px[0], None
        else:
            target_px, trail = self._exit_style(signal.side, target_plan)
        entry_fee = entry_px * size * self._fee_frac
        entry_slippage = entry_px * size * self._slippage_frac
        self._realized_net -= entry_fee + entry_slippage
        self._trade_seq += 1
        self._pos = _OpenPosition(
            # setup_id in the id keeps two strategies run under the SAME (symbol,
            # variant) from colliding on hl_trade_journal's UNIQUE(trade_id, variant)
            # — without it the second run's rows are silently dropped (INSERT OR IGNORE).
            trade_id=(
                f"{candle.market}-{signal.setup_id}-{self._variant}-"
                f"{self._run_id}-{self._trade_seq}"
            ),
            symbol=candle.market,
            side=signal.side,
            setup_id=signal.setup_id,
            entry_px=entry_px,
            entry_ts_ms=candle.exchange_ts,
            size=size,
            initial_stop_px=stop_plan.stop_px,
            r_distance=stop_plan.stop_distance,
            stop_px=stop_plan.stop_px,
            stop_reason="stop_hit",
            target_px=target_px,
            regime=regime,
            risk_pct=float(self._config.get("risk_per_trade_pct", 0.005)),
            entry_fee=entry_fee,
            entry_slippage=entry_slippage,
            breakeven_enabled=target_plan.breakeven_enabled,
            breakeven_at_r=target_plan.breakeven_at_r,
            trail=trail,
            initial_size=size,
            tp_targets_px=tp_targets_px,
            tp_fractions=tp_fractions,
            exit_style=str(self._config.get("exit_style", "ratchet")),
        )
        self._record_row(candle.exchange_ts, signal.side, size, entry_px, entry_fee, 0.0)

    def _exit_style(
        self, side: Side, target_plan: TargetPlan
    ) -> tuple[float | None, ChandelierTrail | None]:
        """TRENDING (trailing multiplier set) trails the runner with no fixed TP;
        RANGE exits at the fixed first target. Partial scale-out is a Phase-1 non-goal."""
        if target_plan.trailing_atr_multiplier is not None:
            trail = ChandelierTrail(
                period=self._chandelier_period,
                k=target_plan.trailing_atr_multiplier,
                side=side.value,
            )
            return None, trail
        return target_plan.net_target_1_px, None

    # ------------------------------------------------------------------
    # Open-position management
    # ------------------------------------------------------------------

    def _manage_open(self, candle: Candle, snapshot: dict[str, Any]) -> None:
        pos = self._pos
        assert pos is not None
        if pos.tp_targets_px:
            self._manage_ladder(pos, candle, snapshot)
            return
        ctx = ExitContext(
            side=pos.side,
            stop_px=pos.stop_px,
            target_px=pos.target_px,
            stop_reason=pos.stop_reason,
        )
        bar_exit = resolve_bar_exit(ctx, candle)
        if bar_exit is not None:
            self._close(bar_exit.exit_px, bar_exit.exit_reason, candle.exchange_ts)
            return
        pos.bars_held += 1
        self._accrue_funding(pos, candle, snapshot)
        self._sample_excursion(pos, candle)
        if self._time_stop_bars > 0 and pos.bars_held >= self._time_stop_bars:
            self._close(float(candle.close), "time_stop", candle.exchange_ts)
            return
        self._advance_breakeven(pos)
        self._advance_trail(pos, candle, snapshot)

    # --- Multi-rung ladder management (fix-hl-backtest-ratchet-exit-style) ---

    def _manage_ladder(
        self, pos: _OpenPosition, candle: Candle, snapshot: dict[str, Any]
    ) -> None:
        """Multi-rung ladder position management, mirroring live's per-cycle
        order: stop checked before the scale-out, every crossed rung fills at
        its own price, the stop ratchets between fills (unless frozen), then
        the runner Chandelier-trails once the ladder is exhausted."""
        remaining = pos.tp_targets_px[pos.tranches_filled :]
        ctx = ExitContext(side=pos.side, stop_px=pos.stop_px, stop_reason=pos.stop_reason)
        ladder_exit = resolve_bar_ladder_exit(ctx, candle, remaining)
        if ladder_exit.stop_exit is not None:
            self._close(ladder_exit.stop_exit.exit_px, ladder_exit.stop_exit.exit_reason, candle.exchange_ts)
            return
        for fill_px in ladder_exit.fills:
            if self._is_final_ladder_rung(pos):
                self._close(fill_px, "target_hit", candle.exchange_ts)
                return
            self._fill_ladder_tranche(pos, fill_px)
        pos.bars_held += 1
        self._accrue_funding(pos, candle, snapshot)
        self._sample_excursion(pos, candle)
        if self._time_stop_bars > 0 and pos.bars_held >= self._time_stop_bars:
            self._close(float(candle.close), "time_stop", candle.exchange_ts)
            return
        self._advance_ladder_runner(pos, candle, snapshot)

    @staticmethod
    def _is_final_ladder_rung(pos: _OpenPosition) -> bool:
        """Last priced rung with no runner fraction closes the WHOLE remainder —
        mirrors live's ``_is_final_full_close_rung``."""
        is_last = pos.tranches_filled == len(pos.tp_targets_px) - 1
        has_runner = sum(pos.tp_fractions) < 1.0 - 1e-9
        return is_last and not has_runner

    def _fill_ladder_tranche(self, pos: _OpenPosition, fill_px: float) -> None:
        """Bank one tranche at its rung: realize net PnL on the tranche size
        (fraction of INITIAL size, clamped to remaining), then ratchet the stop
        (unless frozen) — mirrors live's ``_fill_tranche``/``_maybe_ratchet_stop``."""
        idx = pos.tranches_filled
        fraction = pos.tp_fractions[idx]
        closed = min(pos.initial_size * fraction, pos.size)
        gross = _excursion(pos.side, pos.entry_px, fill_px) * closed
        fee = fill_px * closed * self._fee_frac
        slippage = fill_px * closed * self._slippage_frac
        net = gross - fee - slippage
        self._realized_net += net
        pos.realized_tranche_net += net
        pos.size -= closed
        pos.closed_size += closed
        pos.closed_notional += closed * fill_px
        pos.tranches_filled = idx + 1
        pos.target_px = (
            pos.tp_targets_px[pos.tranches_filled]
            if pos.tranches_filled < len(pos.tp_targets_px)
            else 0.0
        )
        if pos.exit_style != "frozen":
            self._maybe_ratchet_ladder_stop(pos)

    def _maybe_ratchet_ladder_stop(self, pos: _OpenPosition) -> None:
        rung = next_ratchet_stop_px(pos.entry_px, pos.tp_targets_px, pos.tranches_filled, pos.side)
        if rung is None:
            return
        tightened = _tighter(pos.side, pos.stop_px, rung)
        if tightened != pos.stop_px:
            pos.stop_px = tightened
            pos.stop_reason = "ratchet_stop"

    def _advance_ladder_runner(
        self, pos: _OpenPosition, candle: Candle, snapshot: dict[str, Any]
    ) -> None:
        """REC 2 runner-only Chandelier: trail the surviving runner once every
        priced rung has filled — mirrors live's ``_maybe_advance_runner_trail``.
        A no-op under ``exit_style="frozen"`` (the stop never moves)."""
        if pos.exit_style == "frozen":
            return
        if not is_runner_phase(pos.tp_targets_px, pos.tranches_filled, pos.size, _dust_threshold(pos)):
            return
        if pos.trail is None:
            pos.trail = ChandelierTrail(
                period=self._chandelier_period, k=self._k_trail_runner, side=pos.side.value
            )
        extreme = float(candle.high) if pos.side == Side.LONG else float(candle.low)
        level = pos.trail.update(extreme, snapshot.get("atr_1m"))
        if level is None:
            return
        tightened = _tighter(pos.side, pos.stop_px, level)
        if tightened != pos.stop_px:
            pos.stop_px = tightened
            pos.stop_reason = "runner_trail_stop"
            pos.runner_trailing = True

    def _accrue_funding(
        self, pos: _OpenPosition, candle: Candle, snapshot: dict[str, Any]
    ) -> None:
        """Charge/credit one bar's worth of funding over the hold (B2 carry).

        The snapshot ``funding_rate`` is the per-8h HL rate. A position pays when
        it is on the rate's losing side: LONG pays when the rate is positive
        (longs pay shorts), SHORT pays when negative. ``funding_usd`` accumulates
        as a SIGNED P&L (positive = a credit collected, negative = a cost paid),
        pro-rated by the bar's fraction of the funding interval. Absent funding
        (OHLC-only source) is a no-op (failure-safe — a zero-funding window costs
        nothing and the carry sleeve is meaningless without a funding source).
        """
        rate = snapshot.get("funding_rate")
        if rate is None:
            return
        try:
            rate = float(rate)
        except (TypeError, ValueError):
            return
        if rate == 0.0:
            return
        notional = pos.entry_px * pos.size
        interval_fraction = (self._bar_seconds / _SECONDS_PER_HOUR) / _FUNDING_INTERVAL_HOURS
        accrual = notional * rate * interval_fraction
        # SHORT collects when rate>0; LONG pays. signed P&L from the position's view.
        side_sign = 1.0 if pos.side == Side.SHORT else -1.0
        pos.funding_usd += side_sign * accrual

    def _sample_excursion(self, pos: _OpenPosition, candle: Candle) -> None:
        for mark in (float(candle.high), float(candle.low)):
            excursion = _excursion(pos.side, pos.entry_px, mark)
            pos.mae_px = min(pos.mae_px, excursion)
            pos.mfe_px = max(pos.mfe_px, excursion)

    def _advance_breakeven(self, pos: _OpenPosition) -> None:
        if not pos.breakeven_enabled or pos.breakeven_done or pos.r_distance <= 0:
            return
        if pos.mfe_px / pos.r_distance < pos.breakeven_at_r:
            return
        pos.stop_px = _tighter(pos.side, pos.stop_px, pos.entry_px)
        pos.stop_reason = "breakeven_stop"
        pos.breakeven_done = True

    def _advance_trail(self, pos: _OpenPosition, candle: Candle, snapshot: dict[str, Any]) -> None:
        if pos.trail is None:
            return
        extreme = float(candle.high) if pos.side == Side.LONG else float(candle.low)
        level = pos.trail.update(extreme, snapshot.get("atr_1m"))
        if level is None:
            return
        tightened = _tighter(pos.side, pos.stop_px, level)
        if tightened != pos.stop_px:
            pos.stop_px = tightened
            pos.stop_reason = "runner_trail_stop"

    def _flush_open_position(self) -> None:
        """Close a still-open position at data end and OVERWRITE the final
        equity-curve point (B1, HL PR-25 slice 2).

        The final ``_on_candle`` call already appended an equity point BEFORE
        this flush ran — with the position still open, so it carries the
        gross unrealized excursion via ``_equity()``'s ``pos is not None``
        branch. ``_close()`` above realizes the position net-of-fee/slippage
        into ``_realized_net`` but never touches ``_equity_points``, so
        without this overwrite the last point stays stale (wrong by exactly
        the un-charged exit fee+slippage). OVERWRITE, never append — tests
        assume exactly one point per candle; guard the (untested in practice)
        empty-list case with an append instead of an IndexError.
        """
        if self._pos is not None:
            self._close(self._last_close, "end_of_data", self._last_ts)
            point = (self._last_ts, self._equity(self._last_close))
            if self._equity_points:
                self._equity_points[-1] = point
            else:
                self._equity_points.append(point)

    def _close(self, exit_px: float, exit_reason: str, exit_ts_ms: int) -> None:
        pos = self._pos
        assert pos is not None
        gross = _excursion(pos.side, pos.entry_px, exit_px) * pos.size
        exit_fee = exit_px * pos.size * self._fee_frac
        exit_slippage = exit_px * pos.size * self._slippage_frac
        # funding_usd is signed (positive = credit collected, negative = cost paid).
        self._realized_net += gross - exit_fee - exit_slippage + pos.funding_usd
        # Whole-trade accounting: any banked tranches already realized their net
        # PnL at their own prices (realized_tranche_net, 0.0 on the legacy no-ladder
        # path) — added here so the journal/ledger report the true blended trade.
        net = (
            pos.realized_tranche_net
            + gross
            - pos.entry_fee
            - pos.entry_slippage
            - exit_fee
            - exit_slippage
            + pos.funding_usd
        )
        vwap_px = _blended_exit_px(pos, exit_px)
        net_realized_r = (
            net / (pos.r_distance * pos.initial_size)
            if pos.r_distance > 0.0 and pos.initial_size > 0.0
            else 0.0
        )
        if pos.r_distance > 0:
            self._total_r += _excursion(pos.side, pos.entry_px, vwap_px) / pos.r_distance
        self._closed_count += 1
        self._write_journal(
            pos,
            vwap_px,
            exit_reason,
            exit_ts_ms,
            n_exits=pos.tranches_filled + 1,
            net_realized_r=net_realized_r,
            # Dollar-native on purpose (B8). Do NOT "simplify" this to
            # net_realized_r * r_distance * initial_size: that round-trip is exact
            # while r_distance > 0 — so every existing test would stay green — but
            # silently zeroes the dollar column on the r_distance <= 0 branch
            # above, where net is still genuinely nonzero.
            # Pinned by test_net_pnl_usd_survives_zero_r_distance.
            net_pnl_usd=net,
        )
        self._record_row(
            exit_ts_ms,
            _closing_side(pos.side),
            pos.size,
            exit_px,
            exit_fee,
            net,
            funding_usd=pos.funding_usd,
        )
        self._pos = None

    def _write_journal(
        self,
        pos: _OpenPosition,
        exit_px: float,
        exit_reason: str,
        exit_ts_ms: int,
        *,
        n_exits: int = 1,
        net_realized_r: float | None = None,
        net_pnl_usd: float | None = None,
    ) -> None:
        if self._db is None:
            return
        closed = build_closed_trade(
            trade_id=pos.trade_id,
            symbol=pos.symbol,
            side=pos.side,
            entry_px=pos.entry_px,
            exit_px=exit_px,
            stop_px=pos.initial_stop_px,
            entry_ts_ms=pos.entry_ts_ms,
            exit_ts_ms=exit_ts_ms,
            capital_usd=self._capital_usd,
            risk_pct=pos.risk_pct,
            mae_px=pos.mae_px,
            mfe_px=pos.mfe_px,
            exit_reason=exit_reason,
            regime=pos.regime,
            setup_id=pos.setup_id,
            variant=self._variant,
            n_exits=n_exits,
            net_realized_R=net_realized_r,
            run_id=self._run_id,
            net_pnl_usd=net_pnl_usd,
        )
        record_backtest_trade(self._db, closed)

    # ------------------------------------------------------------------
    # Equity + result assembly
    # ------------------------------------------------------------------

    def _equity(self, mark_px: float) -> float:
        """capital + realized_net (+ gross unrealized leg while a position is open).

        The equity curve is NET, not gross: ``_realized_net`` is debited at
        open, per ladder tranche, and at close, net of fee/slippage/funding
        (see ``_open_position``, ``_fill_ladder_tranche``, ``_close``).
        ``_flush_open_position`` (B1, HL PR-25 slice 2) overwrites the final
        point so a run ending mid-position reflects the post-close net, not a
        stale gross-unrealized snapshot.

        OUT OF SCOPE (documented, not fixed here — a different bug class):
        this method never reads ``pos.funding_usd`` while a position is open,
        so a held position's continuous mark-to-market under-states accrued
        funding between bars. That is a continuous-MTM-fidelity gap, not the
        end-of-run staleness B1 fixes — it needs its own brief.
        """
        equity = self._capital_usd + self._realized_net
        if self._pos is not None:
            equity += _excursion(self._pos.side, self._pos.entry_px, mark_px) * self._pos.size
        return equity

    def _record_row(
        self,
        ts_ms: int,
        side: Side,
        size: float,
        fill_px: float,
        fee_usd: float,
        realized_pnl_usd: float,
        *,
        funding_usd: float = 0.0,
    ) -> None:
        self._rows.append(
            {
                "ts_ms": ts_ms,
                "action": "buy" if side == Side.LONG else "sell",
                "requested_qty": size,
                "filled_qty": size,
                "filled": True,
                "avg_fill_px": fill_px,
                "fee_usd": fee_usd,
                "funding_usd": funding_usd,
                "slippage_bps": self._slippage_bps,
                "realized_pnl_usd": realized_pnl_usd,
                "equity_after_usd": self._capital_usd + self._realized_net,
            }
        )

    def _build_result(self) -> SimResult:
        equity_curve = pd.Series(
            [value for _, value in self._equity_points],
            index=[ts for ts, _ in self._equity_points],
            dtype=float,
        )
        if equity_curve.empty:
            equity_curve = pd.Series([self._capital_usd], index=[0], dtype=float)
        trade_ledger = pd.DataFrame(self._rows) if self._rows else _empty_ledger()
        return SimResult(
            equity_curve=equity_curve,
            trade_ledger=trade_ledger,
            exec_kpis=ExecutionKPIs(0.0, 0.0, 0.0, 1.0, 0.0),
        )

    @property
    def closed_trades(self) -> int:
        return self._closed_count

    @property
    def total_r(self) -> float:
        return self._total_r

    @property
    def run_id(self) -> str:
        """Immutable identifier for the most recently replayed backtest run."""
        return self._run_id


def _excursion(side: Side, entry_px: float, mark_px: float) -> float:
    if side == Side.LONG:
        return mark_px - entry_px
    return entry_px - mark_px


def _tighter(side: Side, current_stop: float, candidate: float) -> float:
    """Move the stop only in the trade's favour: never loosen it."""
    if side == Side.LONG:
        return max(current_stop, candidate)
    return min(current_stop, candidate)


def _closing_side(side: Side) -> Side:
    return Side.SHORT if side == Side.LONG else Side.LONG


def _blended_exit_px(pos: _OpenPosition, final_px: float) -> float:
    """Volume-weighted average exit across all banked tranches + the final
    close — mirrors live's ``_blended_exit_px``. Returns ``final_px`` unchanged
    when nothing was banked (``closed_size == 0.0``, always true on the legacy
    no-ladder path), so R/journal accounting there is untouched."""
    total = pos.closed_size + pos.size
    if pos.closed_size <= 0 or total <= 0:
        return final_px
    return (pos.closed_notional + pos.size * final_px) / total


def _dust_threshold(pos: _OpenPosition) -> float:
    return max(pos.initial_size, 1.0) * 1e-9


def _empty_ledger() -> pd.DataFrame:
    return pd.DataFrame(
        columns=[
            "ts_ms", "action", "requested_qty", "filled_qty", "filled",
            "avg_fill_px", "fee_usd", "funding_usd", "slippage_bps",
            "realized_pnl_usd", "equity_after_usd",
        ]
    )
