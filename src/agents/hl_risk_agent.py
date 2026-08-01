"""HLRiskAgent — consumes TA signals, applies sizing + pre-trade + risk gates, publishes approved."""

from __future__ import annotations

import json
import logging
import time
from collections import deque

from adapters.types import UnifiedSignal
from agents.base import BaseAgent
from agents.concerns import (
    HeartbeatPublisher,
    RedisHealthGuard,
    SafeStateManager,
    SyncCycleLoop,
)
from agents.staleness_gate import is_data_fresh
from allocator.config import AllocationConfig
from allocator.families import resolve_families
from config.hl_runtime_defaults import (
    DEFAULT_HL_MAX_LEVERAGE,
    DEFAULT_HL_RISK_PER_TRADE_PCT,
)
from config.schema import GlobalConfig
from domain.types import Side
from exits.management_profile import management_profile_from
from exits.stop_engine import StopPlan, compute_stop_plan
from exits.target_planner import TargetPlan, compute_target_plan
from exits.trade_intent_hints import apply_stop_hint, apply_targets_hint
from exits.tp_split_policy import TPSplitPolicy
from market_data.candles import bar_interval_seconds
from monitoring.metrics import MetricsEmitter
from pre_trade import PreTradeContextValidator, build_context_from_signal
from redis_layer.client import RedisClient
from redis_layer.keys import (
    hl_allocator_config,
    hl_dedupe,
    hl_executor_paused,
    hl_executor_positions,
    hl_executor_realized_pnl,
    hl_features,
    hl_risk_approved,
    hl_risk_feedback,
    regime_current,
)
from risk.hl_kelly_estimator import KellyStats, estimate_kelly_stats
from risk.hl_kill_switch import HLKillSwitch
from risk.hl_limits import HLRiskLimits
from risk.hl_edge_vs_cost import edge_vs_cost_reason
from risk.hl_no_trade_zone import no_trade_zone_reason
from risk.hl_position_anomaly import is_size_anomalous
from risk.hl_volatile_gate import volatile_regime_reason, volatile_regime_size_factor
from risk.hl_sizing import compute_size, compute_size_from_stop
from storage import journal_repo
from storage.database import DatabaseManager
from strategy.base import Signal
from strategy.feedback import FEEDBACK_TTL_SEC
from strategy.registry import StrategyNotRegisteredError, get_meta
from venues.hyperliquid.adapters import HLSignalSource
from venues.hyperliquid.config import HLConfig

logger = logging.getLogger("polyscalper.agents.hl_risk")

_APPROVAL_DEDUPE_TTL_SEC = 300

# Staleness ceiling for an HTF signal = this multiple of one bar's duration. A
# just-closed 1d bar's signal is legitimately ~86,400s old (the HTF snapshot is
# stamped with the bar's open_ts_ms), so a flat 30s window rejected every HTF
# signal (2026-07-12 B1 finding). 1.5x tolerates one late bar without admitting a
# stale replay from an interval ago.
_STALE_INTERVAL_MULTIPLIER = 1.5

# Cost-floor knobs the stop engine reads but ``hyperliquid.exits.stop_engine`` (YAML)
# does not declare — their one canonical home is the risk dict. Injected into the
# live stop config below so ``min_stop_distance`` resolves the SAME floor live and in
# research. Both have fail-open engine defaults (min_stop_cost_mult -> 0.0 = the
# pre-fix bare-ATR floor), so omitting them silently DISABLED the cost floor on the
# live path while the backtest applied it — a train-serve skew, not a config choice
# (Net-Edge Reset C-review, 2026-08-01; the fix DOC-004 [2026-06-14] described never
# actually reached the live stop path).
_COST_FLOOR_KEYS = ("min_stop_cost_mult", "edge_vs_cost_round_trip_bps")

# Phase 0 risk-based sizing (HL structural-R program) — HL-isolated sizing policy.
# These mirror config/defaults.yaml hyperliquid.exits.sizing and are the failure-safe
# fallback when that block omits a key (e.g. a GlobalConfig() built without YAML).
# risk_per_trade_pct is the fraction of capital lost if the stop is hit (DoopieCash 1%
# standard); max_leverage is the per-trade notional cap as a MULTIPLE of capital (3x) —
# NOT the shared RiskConfig.max_position_pct fraction (which the loader validator caps
# at <=1x leverage and Polymarket also reads).
#
# Owned by config.hl_runtime_defaults since HL PR-25 slice 3 (P5) so the backtest
# harness resolves the SAME fallbacks. While these were private to this module the
# harness could not read them and hardcoded 0.005 — every research trade sized at half
# live's risk, invisible in net R but not in net USD or the gate's ruin estimate.
# Re-exported under the original names so this module's readers are unchanged.
_DEFAULT_HL_RISK_PER_TRADE_PCT = DEFAULT_HL_RISK_PER_TRADE_PCT
_DEFAULT_HL_MAX_LEVERAGE = DEFAULT_HL_MAX_LEVERAGE


class HLRiskAgent(BaseAgent):
    """Risk gate between HLTAAgent and HLExecutorAgent."""

    def __init__(
        self,
        config: GlobalConfig,
        hl_config: HLConfig,
        redis_client: RedisClient,
        risk_config: dict,
        strategy_config: dict,
        capital_usd: float = 10_000.0,
        db: DatabaseManager | None = None,
    ) -> None:
        super().__init__("hl_risk", config, redis_client)
        self._hl_config = hl_config
        self._risk_config = risk_config
        self._db = db
        # SPEC-009 S4.3 "the learner": per-setup (last-computed-ts, stats) cache
        # throttling the SQLite read to kelly_refresh_interval_sec. None db (the
        # default) leaves this feature entirely inert.
        self._kelly_cache: dict[str, tuple[float, KellyStats | None]] = {}
        # Story 222: per-symbol rolling window of APPROVED sizes (USD) for the
        # position-size anomaly gate. Deques are created lazily per symbol with
        # maxlen=window. In-memory only (lost on restart → gate is a no-op until
        # the window refills; the absolute cap is the guard meanwhile).
        self._recent_sizes: dict[str, deque[float]] = {}
        self._anomaly_window = int(
            risk_config.get("position_size_anomaly_window", 50)
        )
        self._anomaly_multiplier = float(
            risk_config.get("position_size_anomaly_multiplier", 3.0)
        )
        self._strategy_config = strategy_config
        self._capital_usd = capital_usd
        self._kill_switch: HLKillSwitch | None = None
        self._risk_limits: HLRiskLimits | None = None
        self._pre_trade_validator: PreTradeContextValidator | None = None
        self._signal_source: HLSignalSource | None = None
        self._metrics: MetricsEmitter | None = None

        sys_cfg = config.system
        self._heartbeat = HeartbeatPublisher(
            agent_name=self.name,
            redis_ops=self.redis_ops,
            status_callback=lambda: self._status,
            interval_sec=sys_cfg.heartbeat_interval_sec,
            ttl_sec=sys_cfg.heartbeat_ttl_sec,
        )
        self._safe_state = SafeStateManager(
            agent_name=self.name,
            redis_ops=self.redis_ops,
            ttl_sec=sys_cfg.heartbeat_ttl_sec,
        )
        self._redis_health = RedisHealthGuard(
            agent_name=self.name,
            redis_client=self.redis_client,
            base_delay_sec=sys_cfg.redis_reconnect_base_delay_sec,
            max_delay_sec=sys_cfg.redis_reconnect_max_delay_sec,
        )
        self._sync_loop = SyncCycleLoop(
            agent_name=self.name,
            shutdown_event=self._shutdown_event,
            run_cycle=self.run_cycle,
            interval_sec_callable=self._get_cycle_interval_sec,
            safe_state=self._safe_state,
            redis_health=self._redis_health,
            running_callback=lambda: self._running,
            pause_resume_callbacks=(self._pause, self._resume),
        )

    def _get_cycle_interval_sec(self) -> float:
        return 1.0

    def _run_loop(self) -> None:
        self._sync_loop.run()

    def _initialize(self) -> None:
        try:
            self._kill_switch = HLKillSwitch(self.redis_ops)
            self._risk_limits = HLRiskLimits(self._risk_config)
            self._pre_trade_validator = PreTradeContextValidator(
                min_completeness_fields=int(
                    self._strategy_config.get("pre_trade_min_fields", 5)
                ),
                blocking=bool(self._strategy_config.get("pre_trade_blocking", False)),
            )
            self._signal_source = HLSignalSource(
                self.redis_ops, list(self._hl_config.symbols), skip_existing=True
            )
            self._metrics = MetricsEmitter(self.redis_ops)
            logger.info(
                "[hl_risk] Initialized symbols=%s capital=%.2f",
                self._hl_config.symbols,
                self._capital_usd,
            )
        except Exception as e:
            self._safe_state.enter(f"init_failure: {e}")
            raise
        self._heartbeat.start()

    def run_cycle(self) -> None:
        assert self._kill_switch is not None
        assert self._signal_source is not None
        assert self._metrics is not None
        assert self._risk_limits is not None
        assert self._pre_trade_validator is not None

        if self._kill_switch.is_active():
            return
        if not is_data_fresh(self.redis_ops):
            logger.warning("[hl_risk] Data stale — abstaining")
            return

        # M3.4: read the portfolio allocation snapshot once per cycle (fail-safe to
        # floor — all active, weight 1.0). Applied per-signal below: inactive setups
        # are vetoed, active ones have their stop-derived size scaled by capital weight.
        allocation = self._read_allocation()
        for unified in self._signal_source.get_signals():
            self._process_signal(unified, allocation)

    def _read_allocation(self) -> AllocationConfig:
        """Read hl:allocator:current_config; fail-safe to the floor config.

        AllocationConfig.from_json (m3-0) returns the floor (all active, weight 1.0,
        family "unknown") on a missing key or any parse/validation error, so this
        never raises and never blocks the risk path. A missing allocator reproduces
        pre-M3 behaviour exactly (the rollback guarantee).
        """
        try:
            raw = self.redis_ops.string_get(hl_allocator_config())
        except Exception:
            logger.warning("[hl_risk] allocator config read failed; using floor", exc_info=True)
            return AllocationConfig.floor()
        return AllocationConfig.from_json(raw)

    def _process_signal(
        self, unified: UnifiedSignal, allocation: AllocationConfig
    ) -> None:
        """Process one UnifiedSignal from HLSignalSource (already consumed from hl:signals)."""
        assert self._metrics is not None
        assert self._risk_limits is not None
        assert self._pre_trade_validator is not None

        symbol = unified.symbol

        if self._is_stale_signal(unified):
            logger.warning(
                "[hl_risk] Stale signal rejected symbol=%s setup=%s exchange_ts=%s",
                symbol,
                unified.setup_id,
                unified.timestamp_ms,
            )
            self._write_feedback(symbol, "stale_signal", float(unified.confidence))
            self._metrics.increment("rejects_total")
            return

        # Story 221: session-drawdown auto-pause. The executor sets hl:executor:paused
        # on a session-drawdown breach (TTL → next 00:00 UTC). While paused, veto every
        # NEW entry signal here. Exits are executor-internal and never traverse risk, so
        # this blanket veto cannot block an exit.
        if self.redis_ops.string_get(hl_executor_paused()) == "1":
            logger.info(
                "[hl_risk] Executor paused (session drawdown) — vetoing new entry symbol=%s",
                symbol,
            )
            self._write_feedback(symbol, "executor_paused", float(unified.confidence))
            self._metrics.increment("rejects_total")
            return

        raw = self.redis_ops.string_get(hl_features(symbol))
        if not raw:
            logger.debug("[hl_risk] No features for %s — skipping sized signal", symbol)
            return

        features = json.loads(raw)
        atr = features.get("atr_1m")
        ref_px = (
            float(unified.price)
            if unified.price and unified.price > 0
            else float(features.get("mark_px") or features.get("oracle_px") or 1.0)
        )

        try:
            side = Side(unified.direction)
        except ValueError:
            side = Side.LONG

        # DoopieCash structural no-trade-zone veto (snag #50): reads range_pct from
        # OnlineFeatureEngine and vetoes mid-range entries (side-agnostic Level 3) or
        # directional extremes (LONG at top, SHORT at bottom of the structural range).
        # Runs before sizing so a disqualified location wastes no stop/target compute.
        # B8b: range_pct is a 1m-scale feature — pass the signal's bar interval so a
        # 1d setup isn't vetoed for sitting mid-range on the minutes scale.
        nz_reason = no_trade_zone_reason(
            side, ref_px, features, self._risk_config, self._bar_interval(unified.setup_id or "")
        )
        if nz_reason is not None:
            logger.info(
                "[hl_risk] No-trade-zone veto symbol=%s setup=%s side=%s reason=%s",
                symbol,
                unified.setup_id,
                side.value,
                nz_reason,
            )
            self._write_feedback(symbol, nz_reason, float(unified.confidence))
            self._metrics.increment("rejects_total")
            return

        # VOLATILE-regime gate: veto (or further size-reduce) entries when the
        # RegimeClassifier labels this symbol VOLATILE. Runs before sizing so a
        # disqualified regime wastes no stop/target compute. Fail-open: missing or
        # unparseable regime key → regime_json is None → no gate fires.
        regime_json = self._read_regime(symbol)
        vr_reason = volatile_regime_reason(regime_json, self._risk_config)
        if vr_reason is not None:
            logger.info(
                "[hl_risk] Volatile-regime veto symbol=%s setup=%s side=%s",
                symbol,
                unified.setup_id,
                side.value,
            )
            self._write_feedback(symbol, vr_reason, float(unified.confidence))
            self._metrics.increment("rejects_total")
            return

        # M3.4 active-set gate: reject signals from strategies the allocator has
        # turned off. Floor config (missing/garbage key) marks every setup active,
        # so this is a no-op until the allocator publishes. Runs before sizing so a
        # deactivated strategy wastes no stop/target compute.
        # WI-3: gate against THIS symbol's per-symbol active set (falls back to the
        # flat map for OLD/floor configs that carry no per-symbol routing).
        setup_id = unified.setup_id or ""
        if not allocation.is_active(setup_id, symbol=symbol):
            logger.info(
                "[hl_risk] Allocator-inactive veto symbol=%s setup=%s side=%s",
                symbol,
                setup_id,
                side.value,
            )
            self._write_feedback(symbol, "allocator_inactive", float(unified.confidence))
            self._metrics.increment("rejects_total")
            self._metrics.increment("allocator_inactive_total")
            return

        signal = Signal(
            symbol=unified.symbol,
            side=side,
            size=0.0,
            confidence=float(unified.confidence),
            setup_id=setup_id,
            exchange_ts=int(unified.timestamp_ms),
            # M1 trade intent: carried so the stop/target planners can prefer a
            # validated strategy hint (exits.trade_intent_hints) over their own.
            stop_px=unified.stop_px,
            targets=list(unified.targets),
            rationale=unified.rationale,
        )
        signal.price = ref_px

        # M0.5: the strategy's declared exit profile rides the signal stream as
        # JSON. Fail-safe parse — absent/garbage means the legacy engine default
        # (single net TP + trail) at every downstream hop.
        profile = management_profile_from(unified.management_profile or None)
        stop_plan = self._compute_stop_plan(symbol, signal, features)
        target_plan = self._compute_target_plan(
            signal, stop_plan, features, tp_split=profile.tp_split if profile else None
        )

        # Edge-vs-cost gate: reject entries whose planned TP cannot clear round-trip
        # fees by the configured ratio. Runs after target_plan so the gate uses the
        # real computed target distance. Fail-open when target_plan is None.
        ec_reason = edge_vs_cost_reason(target_plan, ref_px, self._risk_config)
        if ec_reason is not None:
            logger.info(
                "[hl_risk] Edge-vs-cost veto symbol=%s setup=%s side=%s",
                symbol,
                unified.setup_id,
                side.value,
            )
            self._write_feedback(symbol, ec_reason, float(unified.confidence))
            self._metrics.increment("rejects_total")
            return

        # M3.4: scale the stop-derived size by this strategy's capital weight
        # (clamp to the HL max_leverage notional cap happens inside _size_signal).
        # Routed per symbol: the flat weight map only reflects the dominant
        # regime's split and reads 0.0 for a setup funded by THIS symbol's
        # regime alone (the weight-0 trap, VPS 2026-07-15).
        strategy_weight = allocation.weight_for(setup_id, symbol=symbol)
        signal.size = self._size_signal(signal, stop_plan, atr, strategy_weight)

        # reduce mode: apply a further size multiplier on top of SPEC-009's
        # wider stop — a gentler alternative to the hard veto for VOLATILE signals.
        vr_factor = volatile_regime_size_factor(regime_json, self._risk_config)
        if vr_factor is not None:
            signal.size *= vr_factor

        self._metrics.increment("signals_total")

        pre_trade_ctx = build_context_from_signal(
            symbol=symbol,
            setup_id=signal.setup_id,
            side=signal.side.value,
            confidence=signal.confidence,
            exchange_ts=signal.exchange_ts,
            features=features,
            stop_plan=stop_plan,
            target_plan=target_plan,
            management_profile=profile,
        )
        passed, pre_trade_score, block_reason = self._pre_trade_validator.validate(
            pre_trade_ctx
        )
        if not passed:
            logger.info(
                "[hl_risk] Pre-trade blocked symbol=%s setup=%s: %s",
                symbol,
                signal.setup_id,
                block_reason,
            )
            self._write_feedback(symbol, "pre_trade_block", signal.confidence)
            self._metrics.increment("rejects_total")
            return

        if block_reason:
            logger.debug(
                "[hl_risk] Pre-trade LOG-ONLY: %s (symbol=%s)", block_reason, symbol
            )

        ref_for_usd = float(
            features.get("mark_px") or features.get("oracle_px") or ref_px
        )

        pos_raw = self.redis_ops.string_get(hl_executor_positions()) or "{}"
        try:
            positions: dict = json.loads(pos_raw)
        except json.JSONDecodeError:
            positions = {}

        realized_raw = self.redis_ops.string_get(hl_executor_realized_pnl())
        realized_pnl = float(realized_raw) if realized_raw else 0.0
        unrealized_pnl = self._compute_open_mtm(positions, ref_for_usd)
        total_pnl = realized_pnl + unrealized_pnl
        dl = self._risk_limits.check_daily_loss(total_pnl, self._capital_usd)
        if not dl.approved:
            if unrealized_pnl < 0.0:
                cap = self._capital_usd * self._risk_config.get("daily_loss_cap_pct", 0.03)
                logger.warning(
                    "[hl_risk] Daily-loss gate: realized=%.2f unrealized=%.2f total=%.2f cap=-%.2f; new entry blocked",
                    realized_pnl,
                    unrealized_pnl,
                    total_pnl,
                    cap,
                )
            self._write_feedback(symbol, "daily_loss", signal.confidence)
            self._metrics.increment("rejects_total")
            return

        size_usd = signal.size * ref_for_usd
        ps = self._risk_limits.check_position_size(size_usd, self._capital_usd)
        if not ps.approved:
            self._write_feedback(symbol, "position_size", signal.confidence)
            self._metrics.increment("rejects_total")
            return

        # Story 222: peer-relative anomaly gate. Reject a proposal whose USD size
        # exceeds anomaly_multiplier x the rolling median of recently APPROVED
        # sizes for this symbol. No-op until the window is full — the absolute
        # cap (check_position_size, above) is the fallback in that regime; no
        # second cap call is added here.
        sizes = self._recent_sizes.get(symbol)
        if (
            sizes is not None
            and len(sizes) >= self._anomaly_window
            and is_size_anomalous(
                size_usd, list(sizes), self._anomaly_multiplier, self._anomaly_window
            )
        ):
            self._write_feedback(symbol, "position_size_anomaly", signal.confidence)
            self._metrics.increment("rejects_total")
            return

        open_sizes: list[float] = []
        for pdata in positions.values():
            if not isinstance(pdata, dict):
                continue
            sz = float(pdata.get("size", 0))
            px = float(pdata.get("entry_px", ref_for_usd))
            open_sizes.append(sz * px)

        exp = self._risk_limits.check_exposure(open_sizes, size_usd, self._capital_usd)
        if not exp.approved:
            self._write_feedback(symbol, "exposure", signal.confidence)
            self._metrics.increment("rejects_total")
            return

        # SPEC-009 S6 perps guards (Story 05 modules, wired live here in Story 06):
        # BLOCKING liquidation-buffer gate + advisory funding screen. Fail-CLOSED —
        # a leveraged position whose liquidation buffer cannot be confirmed is vetoed.
        # These gates REQUIRE a real stop (liq distance + heat R are stop-relative), so
        # they run only with a StopPlan. A no-stop signal cannot be heat/liq-checked and
        # must not be held (tenet #4 "no stop, no position"); with pre_trade_blocking=True
        # (the shipped default) the validator already rejects it upstream. Disabling
        # blocking is an explicit opt-out of the exit engine.
        if stop_plan is not None:
            perps = self._risk_limits.check_perps_guards(
                entry_px=ref_px,
                stop_px=stop_plan.stop_px,
                size_usd=size_usd,
                capital_usd=self._capital_usd,
                side=signal.side,
                features=features,
            )
            if not perps.approved:
                self._write_feedback(symbol, perps.reason, signal.confidence)
                self._metrics.increment("rejects_total")
                return

            # SPEC-009 S10 portfolio + sector heat gate (Story 07) + M3.2 family /
            # concurrency portfolio constraints — all wired live here.
            heat = self._check_heat(positions, symbol, signal, stop_plan, allocation)
            if not heat.approved:
                self._write_feedback(symbol, heat.reason, signal.confidence)
                self._metrics.increment("rejects_total")
                # Named counters for the two M3.2 gates (dashboard / attribution).
                if heat.reason == "family_heat_exceeded":
                    self._metrics.increment("family_heat_total")
                elif heat.reason == "concurrency_cap_exceeded":
                    self._metrics.increment("concurrency_cap_total")
                return

        fields = {
            "symbol": signal.symbol,
            "side": signal.side.value,
            "size": str(signal.size),
            "confidence": str(signal.confidence),
            "setup_id": signal.setup_id,
            "exchange_ts": str(signal.exchange_ts),
            "price": str(ref_px),
            "pre_trade_score": str(pre_trade_score),
            "pre_trade_context": pre_trade_ctx.to_json(),
            # M3.4 decision visibility: why the size is what it is. Both fields
            # route per symbol so the audit record matches the sizing decision.
            "strategy_weight": str(strategy_weight),
            "allocator_active": str(allocation.is_active(setup_id, symbol=symbol)),
        }
        if not self._claim_approval_once(symbol, fields):
            self._metrics.increment("risk_duplicate_approvals_suppressed_total")
            logger.debug(
                "[hl_risk] Duplicate approval suppressed symbol=%s setup=%s side=%s exchange_ts=%s",
                symbol,
                signal.setup_id,
                signal.side.value,
                signal.exchange_ts,
            )
            return
        self.redis_ops.stream_add(hl_risk_approved(symbol), fields, maxlen=1000)
        # Story 222: record the APPROVED size (USD) into this symbol's rolling
        # window so the median reflects sizes the system actually accepted (not
        # rejected proposals). O(1) append on a bounded deque; no I/O.
        self._recent_sizes.setdefault(
            symbol, deque(maxlen=self._anomaly_window)
        ).append(size_usd)
        logger.debug(
            "[hl_risk] Approved symbol=%s setup=%s size=%.6f", symbol, signal.setup_id, signal.size
        )

    def _claim_approval_once(self, symbol: str, fields: dict[str, str]) -> bool:
        """Return True only for the first matching logical approval in the TTL window.

        Redis streams are append-only, so duplicate TA entries or a second risk
        consumer can otherwise promote the same setup into multiple executable
        approvals. The key is intentionally based on the input signal identity
        (symbol/side/setup/exchange_ts/price), not computed size, so harmless
        sizing string-format differences do not defeat idempotency.
        """
        key = hl_dedupe("risk_approved", symbol)
        member = "|".join(
            (
                fields.get("symbol", ""),
                fields.get("side", ""),
                fields.get("setup_id", ""),
                fields.get("exchange_ts", ""),
                fields.get("price", ""),
            )
        )
        try:
            added = self.redis_ops.set_add(key, member)
            if added:
                self.redis_ops.set_ttl(key, _APPROVAL_DEDUPE_TTL_SEC)
            return added
        except Exception:
            logger.warning(
                "[hl_risk] Approval dedupe unavailable for %s; fail-open", symbol,
                exc_info=True,
            )
            return True

    def _is_stale_signal(self, unified: UnifiedSignal) -> bool:
        """Reject real epoch-ms signals older than the interval-aware stale window.

        The window scales with the signal's bar interval: a 1m signal must arrive
        within stale_data_threshold_sec (30s), but a 1d signal is legitimately
        ~86,400s old the moment its bar closes, so a flat 30s window rejected every
        HTF signal since the 06-23 deploy. See ``_max_signal_age_ms``.

        Unit tests and some synthetic adapters use tiny non-epoch timestamps; those
        are not age-checkable. Real Hyperliquid exchange_ts values are epoch
        milliseconds, so this still catches retained live-stream replays.
        """
        ts_ms = int(unified.timestamp_ms or 0)
        if ts_ms <= 0:
            return True
        if ts_ms < 1_000_000_000_000:
            return False
        age_ms = int(time.time() * 1000) - ts_ms
        return age_ms > self._max_signal_age_ms(unified.setup_id)

    def _bar_interval(self, setup_id: str) -> str:
        """Resolve a setup's declared bar interval; '1m' for unregistered/legacy setups.

        Single owner for the get_meta lookup shared by the staleness ceiling, the
        stop-engine overlay, and the no-trade-zone interval scope — so the fallback
        rule can never drift between them.

        C2 (Net-Edge Reset, story 258): this fallback used to be SILENT — an
        unregistered/typo'd setup_id would be judged stale against a 1m (90s)
        window with nothing in the logs to explain why. That is the same "dark,
        not loud" failure class as the 06-30 warmup incident and the 07-12 P0.
        The fallback logic is unchanged (no widening of the gate) — only made loud.
        """
        try:
            return get_meta(setup_id).bar_interval
        except (StrategyNotRegisteredError, AttributeError):
            logger.warning(
                "[hl_risk] setup_id=%s not registered (or missing bar_interval) — "
                "falling back to 1m for the staleness ceiling / stop-engine overlay "
                "/ no-trade-zone scope. A genuinely HTF setup_id here will be judged "
                "against a 1m window, not its real interval.",
                setup_id,
            )
            return "1m"

    def _max_signal_age_ms(self, setup_id: str) -> int:
        """Interval-aware staleness ceiling (ms) for a signal from ``setup_id``.

        The floor is stale_data_threshold_sec — the 1m default that catches
        retained replays on the fast path. For an HTF strategy the ceiling widens
        to ``_STALE_INTERVAL_MULTIPLIER`` bar durations so a just-closed bar is
        never mistaken for stale. An unregistered setup_id falls back to the floor
        interval, mirroring ``_stop_config_for_signal``.
        """
        floor_sec = float(self.config.risk.stale_data_threshold_sec)
        interval_sec = bar_interval_seconds(self._bar_interval(setup_id), default=floor_sec)
        return int(max(floor_sec, _STALE_INTERVAL_MULTIPLIER * interval_sec) * 1000)

    def _check_heat(
        self,
        positions: dict,
        symbol: str,
        signal: Signal,
        stop_plan: StopPlan,
        allocation: AllocationConfig,
    ):
        """Live portfolio + sector + family heat gate and concurrency floor (S10.3 + M3.2).

        Open-position R is computed from the published stop_px (HLExecutorAgent now
        writes it into hl:executor:positions); a position without a stop counts as 1R.
        new_trade_r is the sized trade's risk in R. Rejects when any cap is exceeded.

        M3.2 adds two PORTFOLIO constraints alongside the existing sector gate:
          * family heat — momentum (trend_continuation + breakout) cannot stack past
            ``allocator_max_family_heat_R``. The family of every open position (and of
            the new trade) is resolved from its setup_id via DEFAULT_FAMILIES +
            ``allocator_family_overrides`` — so this enforces even with the allocator
            disabled, because the family taxonomy is config, not allocator state.
          * concurrency — a NEW distinct setup is rejected once the book already holds
            ``allocator_max_concurrent_strategies`` distinct setups.
        """
        assert self._risk_limits is not None
        risk_pct = self.config.risk.risk_per_trade_pct
        new_trade_r = self._new_trade_r(signal, stop_plan, risk_pct)
        sector_map = self._risk_config.get("sector_assignments", {})
        family_by_symbol, open_setup_ids = self._build_family_map(positions, allocation)
        snapshot = self._risk_limits.compute_heat(
            positions, risk_pct, self._capital_usd, sector_map, family_by_symbol
        )
        portfolio = self._risk_limits.check_portfolio_heat(
            list(snapshot.per_position_R.values()), new_trade_r
        )
        if not portfolio.approved:
            return portfolio
        sector = sector_map.get(symbol, "other")
        sector_r = snapshot.sector_heat.get(sector, 0.0)
        sector_decision = self._risk_limits.check_sector_heat([sector_r], new_trade_r)
        if not sector_decision.approved:
            return sector_decision

        # M3.2 family / correlation heat — the new trade's family resolved the same
        # way the open-position map is.
        new_family = self._family_for(signal.setup_id, allocation)
        family_decision = self._risk_limits.check_family_heat(
            snapshot.family_heat,
            new_trade_r,
            new_family,
            float(self._risk_config.get("allocator_max_family_heat_R", 2.0)),
        )
        if not family_decision.approved:
            return family_decision

        # M3.2 concurrency floor — distinct active setups in the open book.
        return self._risk_limits.check_concurrency(
            open_setup_ids,
            signal.setup_id,
            int(self._risk_config.get("allocator_max_concurrent_strategies", 3)),
        )

    def _build_family_map(
        self, positions: dict, allocation: AllocationConfig
    ) -> tuple[dict[str, str], set[str]]:
        """Map each open position symbol → its strategy family, plus the distinct setup set.

        The family of a position comes from its ``setup_id`` (published on the
        hl:executor:positions record). We resolve via DEFAULT_FAMILIES merged with
        ``allocator_family_overrides`` so the taxonomy holds even when the allocator
        has published nothing (floor config). A position without a setup_id is left
        out of the family map (falls into DEFAULT_FAMILY inside compute_heat) and is
        NOT counted as a distinct concurrent setup.
        """
        setup_by_symbol: dict[str, str] = {}
        open_setup_ids: set[str] = set()
        for sym, pdata in positions.items():
            if not isinstance(pdata, dict):
                continue
            sid = str(pdata.get("setup_id", "") or "")
            if not sid:
                continue
            setup_by_symbol[sym] = sid
            open_setup_ids.add(sid)
        overrides = self._risk_config.get("allocator_family_overrides", {})
        family_by_setup = resolve_families(open_setup_ids, overrides)
        family_by_symbol = {
            sym: family_by_setup.get(sid, "unknown")
            for sym, sid in setup_by_symbol.items()
        }
        return family_by_symbol, open_setup_ids

    def _family_for(self, setup_id: str, allocation: AllocationConfig) -> str:
        """Resolve the new trade's family from its setup_id (config taxonomy first).

        DEFAULT_FAMILIES + allocator_family_overrides is the authority (works without
        the allocator); the published AllocationConfig.families is a fallback only
        when the config taxonomy returns "unknown".
        """
        overrides = self._risk_config.get("allocator_family_overrides", {})
        family = resolve_families([setup_id], overrides).get(setup_id, "unknown")
        if family == "unknown":
            family = allocation.family_for(setup_id)
        return family

    def _new_trade_r(self, signal: Signal, stop_plan: StopPlan, risk_pct: float) -> float:
        """R units the new trade risks = stop_distance * size / (risk% * capital)."""
        r_dollar = risk_pct * self._capital_usd
        if r_dollar <= 0:
            return 0.0
        return stop_plan.stop_distance * signal.size / r_dollar

    def _compute_target_plan(
        self,
        signal: Signal,
        stop_plan: StopPlan | None,
        features: dict,
        tp_split: TPSplitPolicy | None = None,
    ) -> TargetPlan | None:
        """Net-of-costs take-profit plan (SPEC-009 S5); None on VOLATILE/warmup/expectancy-fail.

        ADDITIVE: a None plan leaves exit_rules.targets empty (stop-only trade) — it does
        NOT reject the trade here. Turning the net-expectancy screen into a live reject
        gate is a separate future story; today it only governs whether a TP is placed.
        ``tp_split`` (M0.5) requests the M0.1 multi-tranche ladder.
        compute_target_plan is itself failure-safe (returns None, never raises).
        """
        if stop_plan is None:
            return None
        plan = compute_target_plan(
            stop_plan=stop_plan,
            entry_px=signal.price,
            side=signal.side.value,
            features=features,
            config=self.config.hyperliquid.target_planner_config(),
            tp_split=tp_split,
        )
        # M1: prefer the strategy's target hints when they pass the same floors
        # the planner enforces; a None plan stays None (hints never create one).
        return apply_targets_hint(plan, signal.targets, signal.price, signal.side.value)

    def _stop_config_for_signal(self, signal: "UnifiedSignal") -> dict:
        """Build the stop-engine config dict from the YAML block + the risk dict's floors.

        ``hyperliquid.exits.stop_engine`` (YAML) owns the ATR/structure knobs; the risk
        dict owns the cost floor (``_COST_FLOOR_KEYS``) and the interval overlay
        (``stop_params_by_interval``). Both are injected here because the stop engine
        reads them off ONE flat config dict — omitting them left the live path on the
        engine's fail-open defaults (cost floor disabled) while research applied 3.0x.

        ``setdefault`` throughout: an operator's explicit YAML value still wins, matching
        ``build_hl_runtime_defaults``' "YAML overrides last" merge order.
        """
        stop_config = dict(self.config.hyperliquid.stop_engine_config())
        for key in _COST_FLOOR_KEYS:
            if key in self._risk_config:
                stop_config.setdefault(key, self._risk_config[key])
        bar_interval = self._bar_interval(signal.setup_id)
        if bar_interval != "1m":
            stop_config["bar_interval"] = bar_interval
            stop_config.setdefault(
                "stop_params_by_interval",
                self._risk_config.get("stop_params_by_interval", {}),
            )
        return stop_config

    def _compute_stop_plan(
        self, symbol: str, signal: "UnifiedSignal", features: dict
    ) -> StopPlan | None:
        """Protective StopPlan before sizing (SPEC-009 S3); None on warmup/error.

        Reads hl:regime:current:{symbol} for the regime-adaptive multiplier.
        compute_stop_plan is itself failure-safe (returns None, never raises), so a
        missing/stale regime key or warmup ATR yields None and the caller falls back
        to the legacy ATR-proxy sizer. A signal's stop_px hint (M1) replaces the
        planner stop only when it passes validation (correct side + min_atr_pct
        floor); a None plan stays None — a hint never creates a plan.
        """
        stop_config = self._stop_config_for_signal(signal)
        plan = compute_stop_plan(
            entry_px=signal.price,
            side=signal.side.value,
            features=features,
            regime_json=self._read_regime(symbol),
            config=stop_config,
        )
        return apply_stop_hint(
            plan, signal.stop_px, signal.price, signal.side.value, stop_config
        )

    def _read_regime(self, symbol: str) -> dict | None:
        """Parse hl:regime:current:{symbol}; None when absent or unparseable."""
        raw = self.redis_ops.string_get(regime_current(symbol))
        if not raw:
            return None
        try:
            return json.loads(raw)
        except (json.JSONDecodeError, TypeError):
            return None

    def _size_signal(
        self,
        signal: Signal,
        stop_plan: StopPlan | None,
        atr: float | None,
        strategy_weight: float = 1.0,
    ) -> float:
        """Size from the real stop distance; legacy ATR proxy only as fallback.

        Primary (SPEC-009 S4): compute_size_from_stop on StopPlan.stop_distance.
        Fallback (brief AC #7): legacy compute_size when the StopPlan is absent or
        its stop_distance is non-positive (warmup), logged at WARNING.

        M3.4: the base size is then multiplied by ``strategy_weight`` (the
        allocator's capital weight for this setup) and re-clamped to the HL
        max_leverage notional cap so a weight > 1.0 can never breach the hard
        cap. A weight of 1.0 (the floor default) leaves the base size unchanged.
        """
        if stop_plan is not None and stop_plan.stop_distance > 0:
            base_size = compute_size_from_stop(
                signal,
                self._capital_usd,
                stop_plan.stop_distance,
                self._sizing_config(stop_plan, signal.setup_id),
            )
        else:
            logger.warning(
                "[hl_risk] No StopPlan for symbol=%s (warmup/regime missing) — "
                "falling back to legacy ATR-proxy sizing",
                signal.symbol,
            )
            base_size = compute_size(signal, self._capital_usd, atr, self._risk_config)
        return self._apply_strategy_weight(base_size, signal.price, strategy_weight)

    def _apply_strategy_weight(
        self, base_size: float, entry_px: float, strategy_weight: float
    ) -> float:
        """Scale ``base_size`` by ``strategy_weight``, then clamp so weighting never breaches the cap.

        clamp-after fork (brief §Design fork): the multiply happens at the agent
        layer; the hard cap is re-applied here as an explicit safety net so a
        weight > 1.0 can never breach the HL leverage cap, and compute_size_from_stop
        stays pure. The ceiling is the notional cap (capital * max_leverage /
        entry_px) — the SAME bound compute_size_from_stop enforces internally, read
        from the same HL sizing config so the two clamps agree (Phase 0 §3).

        Invariant: weighting only ever *attenuates* the breach risk it could add.
        The ceiling is ``max(base_size, cap_size)`` so a weight of 1.0 is always a
        no-op (returns ``base_size`` exactly, the pre-M3 rollback guarantee) — even
        when ``base_size`` itself already exceeds the cap (which only the real sizer
        prevents; tests that inject an over-cap base rely on the downstream risk
        gates, not this net, to reject it).
        """
        sized = base_size * strategy_weight
        if entry_px <= 0:
            return sized
        cap_size = (self._capital_usd * self._max_leverage()) / entry_px
        return min(sized, max(base_size, cap_size))

    def _max_leverage(self) -> float:
        """HL per-trade notional cap as a MULTIPLE of capital (Phase 0, default 3.0).

        Single source for both compute_size_from_stop's internal cap (via
        _sizing_config) and the _apply_strategy_weight clamp, so they agree. Read
        from the HL-isolated hyperliquid.exits.sizing config (NOT shared risk.*).
        """
        cfg = self.config.hyperliquid.sizing_config()
        try:
            lev = float(cfg.get("max_leverage", _DEFAULT_HL_MAX_LEVERAGE))
        except (TypeError, ValueError):
            return _DEFAULT_HL_MAX_LEVERAGE
        return lev if lev > 0 else _DEFAULT_HL_MAX_LEVERAGE

    def _sizing_config(self, stop_plan: StopPlan, setup_id: str) -> dict:
        """HL sizing sub-dict (HL-isolated risk%/leverage cap) + VOLATILE reduce flag.

        Phase 0 keystone: the live sizing knobs are the HL-isolated
        ``risk_per_trade_pct`` (1%) and ``max_leverage`` (3x notional cap) from
        config/defaults.yaml hyperliquid.exits.sizing — NOT the shared
        ``config.risk.*`` (which the loader validator caps at <=1x leverage and
        which Polymarket also reads). setdefault keeps the documented HL defaults
        when the YAML block omits a key. reduce_size carries
        StopPlan.reduce_size_signal so compute_size_from_stop halves risk in the
        VOLATILE regime (SPEC-009 S4.2).

        SPEC-009 S4.3 "the learner": when the live rolling-Kelly estimate for
        ``setup_id`` is available (``kelly_estimation_enabled`` AND enough
        history), populate fractional_kelly_enabled + the three kelly_* inputs
        so hl_sizing's existing cap formula picks them up. Every other case
        (feature off, no db, under-sampled setup) leaves this dict byte-identical
        to the pre-existing output — a strict opt-in addition.
        """
        cfg = self.config.hyperliquid.sizing_config()
        cfg.setdefault("risk_per_trade_pct", _DEFAULT_HL_RISK_PER_TRADE_PCT)
        cfg.setdefault("max_leverage", _DEFAULT_HL_MAX_LEVERAGE)
        cfg["reduce_size"] = stop_plan.reduce_size_signal

        kelly_stats = self._kelly_stats_for(setup_id)
        if kelly_stats is not None:
            cfg["fractional_kelly_enabled"] = True
            cfg["kelly_win_rate"] = kelly_stats.win_rate
            cfg["kelly_avg_win_r"] = kelly_stats.avg_win_r
            cfg["kelly_avg_loss_r"] = kelly_stats.avg_loss_r
        return cfg

    def _kelly_stats_for(self, setup_id: str) -> KellyStats | None:
        """Live rolling-Kelly estimate for ``setup_id``, throttled and fail-safe.

        Inert (returns None, no DB access) unless a ``db`` was constructed AND
        ``kelly_estimation_enabled`` is True in hyperliquid.exits.sizing — the
        default is off, so this is a strict opt-in. Throttled per setup_id via
        ``_kelly_cache`` (kelly_refresh_interval_sec) so the SQLite read never
        runs on every 1s risk cycle. A DB or estimation error logs a warning and
        yields None (falls back to today's fixed-fractional sizing) — never
        raises, never blocks the cycle.
        """
        if self._db is None:
            return None
        sizing_cfg = self.config.hyperliquid.sizing_config()
        if not sizing_cfg.get("kelly_estimation_enabled", False):
            return None

        now = time.time()
        refresh_interval = float(sizing_cfg.get("kelly_refresh_interval_sec", 60.0))
        cached = self._kelly_cache.get(setup_id)
        if cached is not None and (now - cached[0]) < refresh_interval:
            return cached[1]

        min_trades = int(sizing_cfg.get("kelly_min_trades", 100))
        try:
            series = journal_repo.get_recent_realized_r(self._db, setup_id, min_trades)
            stats = estimate_kelly_stats(series, min_trades)
        except Exception:
            logger.warning(
                "[hl_risk] Kelly estimate failed setup=%s — fixed-fractional fallback",
                setup_id,
                exc_info=True,
            )
            stats = None

        if stats is not None and (cached is None or cached[1] is None):
            logger.info(
                "[hl_risk] Kelly stats populated setup=%s win_rate=%.3f "
                "avg_win_r=%.3f avg_loss_r=%.3f count=%d",
                setup_id,
                stats.win_rate,
                stats.avg_win_r,
                stats.avg_loss_r,
                stats.count,
            )
        self._kelly_cache[setup_id] = (now, stats)
        return stats

    def _write_feedback(self, symbol: str, reason: str, confidence: float) -> None:
        """Write one-way Risk → TA rejection feedback (Story 213 / AGT-03).

        Writes the hl:risk:feedback:{symbol} hash {reason, confidence, ts_ms} and
        sets a FEEDBACK_TTL_SEC (300s) TTL. Fail-safe: any error here is swallowed
        so a feedback-write failure can never block or alter the reject path.
        """
        try:
            key = hl_risk_feedback(symbol)
            self.redis_ops.hash_set(
                key,
                {
                    "reason": reason,
                    "confidence": str(confidence),
                    "ts_ms": str(int(time.time() * 1000)),
                },
            )
            self.redis_ops.set_ttl(key, FEEDBACK_TTL_SEC)
        except Exception:
            logger.error(
                "[hl_risk] feedback write failed symbol=%s reason=%s",
                symbol,
                reason,
                exc_info=True,
            )

    def _compute_open_mtm(self, positions: dict, mark_px: float) -> float:
        """Return total unrealized PnL across all open positions at mark_px."""
        total = 0.0
        for pdata in positions.values():
            if not isinstance(pdata, dict):
                continue
            side = pdata.get("side", "")
            size = float(pdata.get("size", 0.0) or 0.0)
            entry_px = float(pdata.get("entry_px", mark_px) or mark_px)
            if side == Side.LONG.value:
                total += (mark_px - entry_px) * size
            elif side == Side.SHORT.value:
                total += (entry_px - mark_px) * size
        return total

    def _cleanup(self) -> None:
        self._heartbeat.stop()
