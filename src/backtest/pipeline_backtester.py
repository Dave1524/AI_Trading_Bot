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

from backtest.bar_exit_resolver import (
    STOP_HIT,
    BarExit,
    ExitContext,
    resolve_bar_exit,
    resolve_bar_ladder_exit,
)
from backtest.config_adapter import (
    ARCHIVE_OVERLAYS,
    OHLC_OVERLAYS,
    build_research_config,
)
from backtest.data_source import BacktestDataSource
from backtest.journal_bridge import (
    DEFAULT_BACKTEST_VARIANT,
    build_closed_trade,
    record_backtest_trade,
)
from backtest.observed_spacing import ObservedBarSpacing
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
from config.schema import GlobalConfig
from domain.events import Candle
from domain.types import Side
from exits.chandelier import ChandelierTrail
from exits.ratchet import is_runner_phase, next_ratchet_stop_px
from exits.stop_engine import StopPlan, compute_stop_plan
from exits.target_planner import TAKER_FEE_BPS_PER_LEG, TargetPlan, compute_target_plan
from exits.time_stop import resolve_time_stop_bars
from exits.trade_intent_hints import apply_stop_hint, apply_targets_hint
from features.online import OnlineFeatureEngine
from risk.hl_edge_vs_cost import edge_vs_cost_reason
from risk.hl_no_trade_zone import no_trade_zone_reason
from risk.hl_sizing import compute_size_from_stop
from risk.hl_volatile_gate import volatile_regime_reason
from storage import backtest_run_repo, hl_fills_repo
from storage.database import DatabaseManager
from strategy.regime_classifier import RegimeClassifier

_BPS = 10_000.0
# Per leg, resolved from the ONE owner (exits.target_planner) so live paper and
# this harness cannot price a fill's fee differently. ≈ 5 bps round trip alone;
# the honest 12 bps floor adds 3.5 slip/leg via the archive/honest preset.
_DEFAULT_TAKER_FEE_BPS = TAKER_FEE_BPS_PER_LEG  # mirrors PaperSim / the paper executor
_DEFAULT_SLIPPAGE_BPS = 0.0  # per leg; 0 = back-compat (sim charged no slippage historically)
# Track-A honest cost: 2.5 fee + 3.5 slip per leg = 12 bps round trip — the live
# cost floor the as-deployed path pays (brief AC6). The archive preset charges it
# by default; OHLC (Track B) keeps 0 slip for back-compat unless overridden.
_DEFAULT_CHANDELIER_PERIOD = 3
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
_MS_PER_SECOND = 1000.0


# The interval stop-floor table and the per-interval strategy params used to be
# hand-copied here from DEFAULT_HL_RISK_CONFIG ("keep in sync"). They drifted: the copy
# carried only 1h/1d against live's 15m/1h/4h/1d, so a 4h research run silently fell
# back to the 1m 10 bps floor. Both now resolve from the live builder via
# config_adapter — there is no second copy to keep in sync.


def default_backtest_config(bar_interval: str = "1d") -> dict[str, Any]:
    """Track-B preset: the live runtime defaults under the OHLC research overlays.

    No longer a hand-written dict (HL PR-25 slice 3, P5). Every value resolves from
    ``config.hl_runtime_defaults`` and deviates only through the named overlays in
    ``OHLC_OVERLAYS``, each carrying a reason that reaches the run manifest:
    ``ohlc_no_orderbook`` (no L2 on OHLC), ``synthetic_bar_spacing`` (uniform 60 s
    source timestamps), ``optional_vetoes_off`` (attribution), and
    ``zero_slippage_backcompat`` (understates cost; preserves pre-2026-07 Track-B
    comparability).

    The previous hand-written form had silently diverged from live on sizing risk,
    the regime clock, and the interval stop-floor table — see ``config_adapter``.
    """
    return build_research_config(
        _research_global_config(), overlays=OHLC_OVERLAYS, bar_interval=bar_interval
    ).values


def default_archive_config(bar_interval: str = "1m") -> dict[str, Any]:
    """Track-A preset: the as-deployed microstructure-gated pipeline over the archive.

    Same live-derived base as Track B, differing only in its overlays: the archive
    replays a RECORDED L2 book and OI stream, so ``archive_recorded_l2`` runs the
    entry confirmation exactly as live, and no ``zero_slippage_backcompat`` is
    applied — the archive pays the honest ~12 bps round trip (2.5 fee + 3.5 slip
    per leg). That is the one fidelity question the archive answers that OHLC cannot.

    The recorded candle stream is 1m, so ``bar_interval`` defaults to ``"1m"`` — the
    as-deployed live cadence (no HTF stop-floor overlay; the live 1m floor governs).
    """
    return build_research_config(
        _research_global_config(), overlays=ARCHIVE_OVERLAYS, bar_interval=bar_interval
    ).values


def _research_global_config() -> GlobalConfig:
    """The ``GlobalConfig`` the presets resolve live defaults from.

    ``GlobalConfig()`` rather than ``load_config()`` deliberately: a preset that read
    ``defaults.yaml`` off disk would make every backtest's resolved config — and so
    its ``config_hash`` — depend on the caller's working directory and environment.
    ``HyperliquidConfig.exits`` defaults to ``{}``, so the documented HL-isolated
    fallbacks in ``hl_runtime_defaults`` govern, which is the same value live
    resolves whenever that YAML block is absent. A run that must honour a tuned
    ``defaults.yaml`` should call ``build_research_config`` with a loaded config.
    """
    return GlobalConfig()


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
        # Resolved through the one owner (exits/time_stop.py) so a config still
        # carrying the legacy wall-clock keys refuses loudly instead of silently
        # running clockless against a clocked live engine (Snag #67).
        self._time_stop_bars = resolve_time_stop_bars(config, context="backtest config")
        self._k_trail_runner = float(config.get("k_trail", _DEFAULT_K_TRAIL_RUNNER))
        # No bar duration is read from config here. Funding accrual (B2) pro-rates
        # by the bar's real elapsed time, measured per run by ``_spacing`` (set in
        # ``_reset`` with the rest of the run state) — config["bar_interval"] is a
        # label the caller typed and is routinely wrong about the data it labels
        # (HL PR-28 / Snag #57: declaring 1d over 60 s bars over-accrued 1440x).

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

        ``_complete_manifest()`` sits INSIDE the ``try`` (Snag #58). Completion is
        itself fallible — ``complete()`` raises on any expected-vs-persisted count
        mismatch, and the write can hit a locked database — and while it sat after
        the ``except`` those failures left the row at 'running' with a NULL
        ``error_summary`` forever, contradicting this method's own promise to
        record 'failed' on any exception. Reconcile failure is exactly the case
        most worth an audit trail: it means the journal and the pipeline's own
        bookkeeping disagree.

        Deliberately NOT a ``finally``: the completion write must run only on the
        success path and the failure write only on the exception path, so there is
        no unconditional cleanup for a ``finally`` to own. A row stranded at
        'running' by SIGKILL remains possible and no in-process construct can close
        that — the state machine treats 'running' as fail-closed for every reader
        precisely so it need not.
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
            if self._db is not None:
                self._complete_manifest()
        except BaseException as exc:
            if self._db is not None:
                try:
                    self._fail_manifest(exc)
                except Exception as fail_exc:
                    # A failing fail() must never mask the original error — chain
                    # it as the cause and re-raise the ORIGINAL exception.
                    raise exc from fail_exc
            raise
        return result

    # ------------------------------------------------------------------
    # Run lifecycle
    # ------------------------------------------------------------------

    def _reset(self, strategy_id: str, db: DatabaseManager | None) -> None:
        self._run_id = uuid4().hex
        self._adapter = StrategyAdapter(strategy_id, self._config)
        self._engine = OnlineFeatureEngine(_NullRedisOps())
        # Run state, like _pos/_digest below: a reused backtester must not carry
        # the previous stream's cadence into the next run's funding accrual.
        self._spacing = ObservedBarSpacing()
        self._regime = RegimeClassifier(self._config)
        self._db = db
        self._digest = hashlib.sha256()
        self._event_count = 0
        self._assumption_flags = {
            "adverse_stop_gaps": 0,
            "protective_stop_gaps": 0,
            "same_bar_ambiguities": 0,
        }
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
            assumption_flags=dict(self._assumption_flags),
            observed_bar_ms=self._spacing.representative_ms,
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
        # Observe BEFORE _manage_open: this bar's funding accrual pro-rates by the
        # gap that just elapsed, so the measurement has to precede its consumer.
        self._spacing.observe(candle.exchange_ts)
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
        # BEFORE any exit can return (Snag #59). This bar belongs to the trade's
        # path whether or not it is the bar that closes it, and both exit paths
        # early-return the moment a fill resolves — so sampling downstream of them
        # dropped the exit bar from every trade's excursion record. One site above
        # the ladder dispatch covers both paths exactly once per bar.
        #
        # Order-sensitive: ``_advance_breakeven`` READS ``pos.mfe_px``. It is
        # unaffected because it never runs on a bar that exits, and on a surviving
        # bar it already saw this sample — pinned by
        # ``test_backtest_exit_bar_excursion.TestSamplingTheExitBarDoesNotMoveAnExit``.
        self._sample_excursion(pos, candle)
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
            self._count_exit_assumptions(bar_exit)
            self._close(bar_exit.exit_px, bar_exit.exit_reason, candle.exchange_ts)
            return
        pos.bars_held += 1
        self._accrue_funding(pos, candle, snapshot)
        if self._time_stop_bars > 0 and pos.bars_held >= self._time_stop_bars:
            self._close(float(candle.close), "time_stop", candle.exchange_ts)
            return
        stop_before = pos.stop_px
        self._advance_breakeven(pos)
        self._advance_trail(pos, candle, snapshot)
        if pos.stop_px != stop_before:
            self._resolve_intrabar_stop_move(pos, candle)

    def _resolve_intrabar_stop_move(self, pos: _OpenPosition, candle: Candle) -> None:
        """Test a stop THIS bar installed against THIS bar's adverse extreme (R5).

        Both stop-moving paths funnel through here — the ladder's post-ratchet /
        post-trail check and the plain position's post-breakeven / post-trail
        check — so the two cannot drift apart the way the counting sites once did.

        No ``target_px``: the bar's targets were already resolved against the
        stop that stood at the open. Re-offering them here would hand the trade a
        second, more favourable bite at the same bar, which is precisely the
        asymmetry the whole policy exists to remove.
        """
        ctx = ExitContext(
            side=pos.side,
            stop_px=pos.stop_px,
            stop_reason=pos.stop_reason,
            stop_moved_intrabar=True,
        )
        bar_exit = resolve_bar_exit(ctx, candle)
        if bar_exit is None:
            return
        self._count_exit_assumptions(bar_exit)
        self._close(bar_exit.exit_px, bar_exit.exit_reason, candle.exchange_ts)

    # --- Multi-rung ladder management (fix-hl-backtest-ratchet-exit-style) ---

    def _manage_ladder(
        self, pos: _OpenPosition, candle: Candle, snapshot: dict[str, Any]
    ) -> None:
        """Multi-rung ladder position management, mirroring live's per-cycle
        order: stop checked before the scale-out, every crossed rung fills at
        its own price, the stop ratchets between fills (unless frozen), then
        the runner Chandelier-trails once the ladder is exhausted.

        ONE RUNG PER PASS (R5). Live re-checks the stop before the scale-out on
        every ~1s cycle, so between TP1 and TP2 it gets thousands of stop looks;
        banking the whole touched prefix in one go and only then re-resolving
        would still let a later rung fill at a moment the stop that TP1 installed
        had already been breached. Re-resolving after each fill is what makes the
        parity claim in ``default_management_profiles`` true rather than
        approximately true.

        Terminates because every pass either returns, breaks on no fills, or
        banks exactly one rung — and ``remaining`` shrinks by one each time.
        """
        stop_moved_intrabar = False
        while True:
            remaining = pos.tp_targets_px[pos.tranches_filled :]
            ctx = ExitContext(
                side=pos.side,
                stop_px=pos.stop_px,
                stop_reason=pos.stop_reason,
                stop_moved_intrabar=stop_moved_intrabar,
            )
            ladder_exit = resolve_bar_ladder_exit(ctx, candle, remaining)
            if ladder_exit.stop_exit is not None:
                self._count_exit_assumptions(ladder_exit.stop_exit)
                self._close(
                    ladder_exit.stop_exit.exit_px,
                    ladder_exit.stop_exit.exit_reason,
                    candle.exchange_ts,
                )
                return
            if not ladder_exit.fills:
                break
            if self._is_final_ladder_rung(pos):
                self._close(ladder_exit.fills[0], "target_hit", candle.exchange_ts)
                return
            stop_before = pos.stop_px
            self._fill_ladder_tranche(pos, ladder_exit.fills[0])
            stop_moved_intrabar = stop_moved_intrabar or pos.stop_px != stop_before
        pos.bars_held += 1
        self._accrue_funding(pos, candle, snapshot)
        if self._time_stop_bars > 0 and pos.bars_held >= self._time_stop_bars:
            self._close(float(candle.close), "time_stop", candle.exchange_ts)
            return
        stop_before = pos.stop_px
        self._advance_ladder_runner(pos, candle, snapshot)
        if pos.stop_px != stop_before:
            self._resolve_intrabar_stop_move(pos, candle)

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

    def _count_exit_assumptions(self, bar_exit: BarExit) -> None:
        """Tally one resolved stop against the run's P7 assumption flags.

        The ONE place any counter moves — the no-ladder path, the ladder path and
        the R5 re-resolve all funnel their stop exit through here, so they cannot
        drift. The counts are surfaced, never used to discard or "correct" a
        trade: an affected run stays promotable-in-principle but visibly
        annotated.

        ``adverse_stop_gaps`` is the total and is kept for continuity, but it
        read **74 of 75 trades** on a 97%-winner archive run — because it counts
        a profit-locking trailing stop gapping through identically to a
        protective stop gapping through. A counter that is on for ~99% of trades
        carries no information and cannot do P7's job, so
        ``protective_stop_gaps`` partitions out the subset that actually means
        "this trade took a worse loss than its plan allowed for": the stop still
        carrying its original ``stop_hit`` nature, never a ratchet, breakeven or
        trail level that only exists because the trade went the right way first.
        """
        if bar_exit.gapped:
            self._assumption_flags["adverse_stop_gaps"] += 1
            if bar_exit.exit_reason == STOP_HIT:
                self._assumption_flags["protective_stop_gaps"] += 1
        if bar_exit.ambiguous:
            self._assumption_flags["same_bar_ambiguities"] += 1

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

        The pro-ration divides by the bar's OBSERVED elapsed time (HL PR-28). It
        used to divide by ``config["bar_interval"]``, which the data never had to
        agree with: ``--source archive --interval 1d`` over the archive's real 60 s
        candles booked 3.0 funding intervals per bar instead of 1/480 — a 1440x
        over-accrual, measured at $182.34 against the honest $0.13. A bar with no
        measurable gap (the first bar, or a duplicate/backward timestamp) accrues
        nothing: no elapsed time, no funding.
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
        bar_gap_ms = self._spacing.last_gap_ms
        if bar_gap_ms is None:
            return
        notional = pos.entry_px * pos.size
        bar_seconds = bar_gap_ms / _MS_PER_SECOND
        interval_fraction = (bar_seconds / _SECONDS_PER_HOUR) / _FUNDING_INTERVAL_HOURS
        accrual = notional * rate * interval_fraction
        # SHORT collects when rate>0; LONG pays. signed P&L from the position's view.
        side_sign = 1.0 if pos.side == Side.SHORT else -1.0
        pos.funding_usd += side_sign * accrual

    def _sample_excursion(self, pos: _OpenPosition, candle: Candle) -> None:
        """Widen MAE/MFE by this bar's extremes. Called once per bar from the top
        of ``_manage_open``, INCLUDING the bar that closes the trade (Snag #59).

        Reported, never traded on: ``mae_R``/``mfe_R`` reach the journal and feed
        MAE-based stop studies, target-geometry screens and RESEARCH-001 meta-label
        features. They are not gate inputs, so a truncated distribution biased
        research rather than promotion — which is why the defect survived four
        slices of trust-hardening aimed at ``net``.
        """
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

    @property
    def assumption_flags(self) -> dict[str, int]:
        """P7 execution-model uncertainty counters for the current run.

        ``adverse_stop_gaps`` — stops filled at a gapped bar open rather than at
        the stop price; ``same_bar_ambiguities`` — bars holding both a stop and a
        reachable target, resolved against the trade. A copy, so a reader cannot
        mutate the run's own tally.
        """
        return dict(self._assumption_flags)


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
