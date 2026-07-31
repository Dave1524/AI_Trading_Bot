"""HLExecutorAgent — consumes risk-approved signals, paper execution, trade log, PnL/positions.

SPEC-009 Story 06: after every entry fill the executor places a protective
stop (and optional take-profit) trigger, verifies the stop is live within
``stop_verify_timeout_sec``, and FLATTENS (reduce-only) if it cannot be
confirmed — no stop, no naked position. A per-cycle stop watcher
(``_manage_active_trades``) detects stop/target/time exits, moves the stop to
breakeven at 1R, and escalates an anomalous burst of stop-hits to the kill
switch. Protective flattens are recorded via ``circuit_breaker.record_flatten``
(NOT ``record_reject``) so they never trip the breaker (SPEC-009 S9.3).
"""

from __future__ import annotations

import dataclasses
import json
import logging
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING

from agents.base import BaseAgent
from agents.concerns import (
    HeartbeatPublisher,
    RedisHealthGuard,
    SafeStateManager,
    SyncCycleLoop,
)
from agents.staleness_gate import is_data_fresh
from config.app_timezone import current_trading_day, trading_day_bounds
from config.schema import GlobalConfig
from domain.manual_intent import ManualIntent, ManualIntentAction, parse_manual_intent
from domain.types import Side
from execution.lifecycle import LifecycleManager, TradeLifecycle
from execution.paper_sim import Order, PaperSim, check_maker_fill
from exits.chandelier import chandelier_level
from exits.ratchet import is_runner_phase, next_ratchet_stop_px
from exits.shadow_exit import ShadowBookkeeper, ShadowOutcome
from exits.stop_styles import STOP_STYLE_RATCHET
from exits.target_planner import (
    FIXED_IMPACT_BPS_PER_LEG,
    HONEST_SLIPPAGE_BPS_PER_LEG,
    TAKER_FEE_BPS_PER_LEG,
)
from exits.time_stop import horizon_seconds, resolve_time_stop_bars
from exits.trade_journal import ClosedTrade, TradeJournal
from features.funding import accrue_funding_usd
from market_data.candles import KNOWN_BAR_INTERVALS
from monitoring.metrics import MetricsEmitter
from pre_trade.context import PreTradeContext
from redis_layer.client import RedisClient
from redis_layer.keys import (
    hl_executor_paused,
    hl_executor_positions,
    hl_executor_realized_pnl,
    hl_executor_reset_request,
    hl_executor_session_baseline,
    hl_executor_shadow_exits,
    hl_features,
    hl_manual_intent,
    hl_manual_intent_ack,
    hl_risk_approved,
    hl_trade_log,
    regime_current,
)
from redis_layer.stream_utils import exclusive_stream_start
from risk.hl_circuit_breakers import HLCircuitBreaker
from risk.hl_kill_switch import HLKillSwitch
from risk.hl_limits import HLRiskLimits
from risk.hl_manual_intent_gate import validate_manual_intent
from risk.hl_stop_hit_monitor import HLStopHitMonitor
from storage import hl_fills_repo, journal_repo
from storage.database import DatabaseManager
from strategy import registry as strategy_registry
from strategy.base import Signal
from venues.hyperliquid.adapters import (
    count_resumed_skip,
    is_stream_entry_stale,
    load_durable_cursor,
    save_durable_cursor,
)
from venues.hyperliquid.config import HLConfig

if TYPE_CHECKING:
    from venues.hyperliquid.exchange_client import HLExchangeClient

logger = logging.getLogger("polyscalper.agents.hl_executor")

# Non-policy close reasons — both arms close at the same fill price for these.
# Policy exits (stop/target/trail/time/ratchet) may diverge between arms.
_NON_POLICY_EXITS = frozenset({"reversal_signal", "manual_close", "flatten"})

_ORDER_INTENT_TAKER = "TAKER_IOC"
_ORDER_INTENT_MAKER = "MAKER_POST_ONLY"


@dataclass
class _PendingMaker:
    """A resting post-only maker entry waiting for fill or expiry."""
    signal: object          # Signal (avoid circular import in type hint)
    pre_ctx: object | None
    pre_trade_score: float | None
    features: dict
    limit_px: float
    placed_at: float


@dataclass
class _OpenPosition:
    symbol: str
    side: Side
    size: float
    entry_px: float
    # SPEC-009 Story 06 — protective stop/target + lifecycle (all defaulted so the
    # legacy 4-arg construction used by other tests keeps working).
    stop_loss_px: float = 0.0
    target_px: float = 0.0
    stop_order_id: str | None = None
    tp_order_id: str | None = None
    lifecycle: TradeLifecycle = TradeLifecycle.FILLED
    filled_ts: float = 0.0
    stop_verified_ts: float | None = None
    atr_at_entry: float = 0.0
    r_distance: float = 0.0
    trade_id: str = ""
    # Most favorable mark reached since entry (LONG: highest, SHORT: lowest); seeds at
    # entry_px and drives the Chandelier trail once TRAILING (SPEC-009 S3.3).
    peak_mark_px: float = 0.0
    # Market regime label at fill (captured once, published for the terminal). Read at
    # close today for the journal — Slice A captures it at entry too.
    regime_at_entry: str = ""
    # M0.1 multi-tranche scale-out. tp_targets_px/tp_fractions are the priced ladder
    # (fractions of initial_size; an empty ladder = legacy single-TP behavior).
    # target_px above always mirrors the NEXT pending rung for legacy readers.
    # closed_size/closed_notional accumulate every partial exit (tranche or manual)
    # so the final close can journal at the volume-weighted average exit price.
    initial_size: float = 0.0
    tp_targets_px: list[float] = field(default_factory=list)
    tp_fractions: list[float] = field(default_factory=list)
    tranches_filled: int = 0
    closed_size: float = 0.0
    closed_notional: float = 0.0
    setup_id: str = ""
    # The strategy's clock, resolved from the registry at fill (via setup_id) and
    # journaled with the position — so a time_stop exit is explicable after the
    # fact and a registry edit mid-hold cannot retroactively change a live horizon.
    bar_interval: str = "1m"
    # B2 — running funding P&L (positive = credit collected), accrued per
    # management cycle exactly as the harness accrues per bar, so a mid-hold
    # rate sign-flip lands in the number instead of a terminal spot guess.
    # funding_last_accrual_ts advances ONLY when a rate was known, so a feed
    # gap is covered at the next known rate rather than silently dropped.
    funding_usd: float = 0.0
    funding_last_accrual_ts: float = 0.0
    # M0.3 stop style: "" = legacy MFE-breakeven + Chandelier trail; "ratchet" =
    # stop moves only on tranche fills (entry after TP1, TP(k-1) after TPk).
    stop_style: str = ""
    # REC 2 (2026-06-15): set once the runner-only Chandelier trail has advanced the
    # ratchet runner's stop. Distinguishes a runner-trail exit ("runner_trail_stop")
    # from a priced-rung ratchet exit for A/B attribution. Survives restart.
    runner_trailing: bool = False


def _synthetic_l2_from_features(features: dict) -> tuple[dict, float, float]:
    """Build minimal L2 book so PaperSim can fill using mark/oracle from features."""
    mid = float(features.get("mark_px") or features.get("oracle_px") or 0.0)
    oracle = float(features.get("oracle_px") or mid)
    if mid <= 0:
        return {}, oracle, mid
    depth = 1e9
    l2 = {"asks": [[mid, depth]], "bids": [[mid, depth]]}
    return l2, oracle, mid


class HLExecutorAgent(BaseAgent):
    """Executes risk-approved HL signals in paper mode with protective exits."""

    def __init__(
        self,
        config: GlobalConfig,
        hl_config: HLConfig,
        redis_client: RedisClient,
        risk_config: dict,
        capital_usd: float = 10_000.0,
        db: DatabaseManager | None = None,
        exchange_client: "HLExchangeClient | None" = None,
    ) -> None:
        super().__init__("hl_executor", config, redis_client)
        self._hl_config = hl_config
        self._risk_config = risk_config
        self._capital_usd = capital_usd
        self._db = db
        self._paper_sim = PaperSim()
        # None = pure-PaperSim paper path; a client (or mock) routes protective
        # orders through place_order (SPEC-009 S8.1 [VERIFY] #5).
        self._exchange_client = exchange_client
        self._lifecycle = LifecycleManager()
        self._kill_switch: HLKillSwitch | None = None
        self._circuit_breaker: HLCircuitBreaker | None = None
        self._stop_hit_monitor: HLStopHitMonitor | None = None
        self._metrics: MetricsEmitter | None = None
        self._last_ids: dict[str, str] = {}
        # WI-1: symbols whose risk_approved cursor was resumed from a DURABLE offset;
        # the resume-time staleness filter is armed for their first post-restart drain
        # only (steady-state approvals flow through untouched).
        self._approved_resume_pending: set[str] = set()
        # Phase 3 Slice C — manual-intent write path. The executor is the single
        # consumer of hl:manual_intent (validated inline via HLRiskLimits; the
        # risk agent sleeps during a halt and could not process a close).
        self._intent_last_ids: dict[str, str] = {}
        self._intent_limits = HLRiskLimits(risk_config)
        self._manual_stop_widen_allowed = bool(
            risk_config.get("manual_stop_widen_allowed", False)
        )
        self._open_positions: dict[str, _OpenPosition] = {}
        self._open_trade_ids: dict[str, str] = {}
        self._risk_pct = float(risk_config.get("risk_pct", 0.01))
        self._journal = TradeJournal(risk_pct=self._risk_pct)
        self._realized_pnl_usd: float = 0.0
        # Cumulative trade fees (USD) counted at trade close, alongside realized
        # PnL. The session drawdown guard reads NET equity — on 2026-07-02 the
        # gross-only guard let ~$81 of fees bleed past the 2% pause threshold.
        self._session_fees_usd: float = 0.0
        # A1: honest slippage is a real cost too — the drawdown guard must see it,
        # else it undercounts cost by the slippage (the same class of gap the
        # gross-only fee guard had on 2026-07-02).
        self._session_slippage_usd: float = 0.0
        self._pause_warned_day: str | None = None
        # SPEC-009 S8/S9 protective-exit timings.
        self._stop_verify_timeout_sec = float(
            risk_config.get("stop_verify_timeout_sec", 5.0)
        )
        self._breakeven_at_r = float(risk_config.get("breakeven_at_r", 1.0))
        tp_cfg = config.hyperliquid.target_planner_config()
        # Bars of the position's own clock (exits/time_stop.py owns the conversion);
        # legacy wall-clock keys refuse loudly here — i.e. at startup, not mid-trade.
        self._time_stop_bars = resolve_time_stop_bars(
            tp_cfg, context="hyperliquid.exits.target_planner"
        )
        # SPEC-009 S3.3 Chandelier trail: hang the stop k_trail*ATR off the favorable
        # extreme once TRAILING, reading ATR from the same key the stop engine uses.
        self._k_trail = float(tp_cfg.get("k_trail", 3.0))
        self._trail_atr_key = str(
            config.hyperliquid.stop_engine_config().get("atr_key", "atr_1m")
        )
        # REC 2 (2026-06-15): runner-only Chandelier trail. Once a ratchet ladder's
        # priced rungs are all filled, trail the surviving runner off its favorable
        # extreme each cycle (same k_trail) instead of surrendering MFE to time_stop.
        # Priced-rung ratchet behavior is untouched. Disable to A/B against the old
        # "runner rides to time_stop" behavior.
        self._runner_trail_enabled = bool(risk_config.get("runner_trail_enabled", True))
        # Anti-churn whipsaw guards (mean-reversion churn fix). A same-side re-fire on
        # an open position is always suppressed (no new information). min_hold_sec
        # blocks an OPPOSITE-side reversal while the position is younger than the
        # window. entry_cooldown_sec (0 = disabled) blocks any re-entry for a symbol
        # within the window after its last exit. None of these gate protective
        # stop/target/flatten exits — those close via _close_position, not this path.
        self._min_hold_sec = float(risk_config.get("min_hold_sec", 0.0) or 0.0)
        self._entry_cooldown_sec = float(risk_config.get("entry_cooldown_sec", 0.0) or 0.0)
        self._last_exit_ts: dict[str, float] = {}
        # Post-stop same-side cooldown (2026-07-02 drawdown root cause): a genuine
        # stop-out is the market rejecting that fade — re-fading the same side
        # seconds later (12-32s holds observed) compounds the loss. 7-day live
        # replay: blocked re-entries were net-negative at every window from 5 to
        # 60 min (15 min kept-R +3.34 -> +11.41). Profit-protective stops
        # (ratchet/breakeven/runner-trail) never arm it. 0 = disabled.
        self._stop_cooldown_sec = float(risk_config.get("stop_cooldown_sec", 900.0) or 0.0)
        self._last_stop_exit_ts: dict[tuple[str, str], float] = {}
        # Shadow A/B exit experiment (hl-shadow-exit-ab-test.md). Passive bookkeeping
        # only — never places orders or mutates live PnL.
        self._shadow: ShadowBookkeeper | None = (
            ShadowBookkeeper(
                breakeven_at_r=self._breakeven_at_r,
                k_trail=self._k_trail,
                # NOT derived from self._time_stop_bars — the control arm keeps the
                # wall-clock horizon the live arm dropped, otherwise there is nothing
                # to measure the removal against. Deliberately the ONE site not on
                # exits/time_stop.py: re-expressing a frozen historical control in
                # bars would change what the A/B measured (de0bf3e).
                time_stop_sec=float(risk_config.get("shadow_time_stop_sec", 3600.0) or 0.0),
            )
            if bool(risk_config.get("shadow_exits_enabled", True))
            else None
        )
        # Story 221 — session-drawdown auto-pause state.
        self._session_drawdown_pause_pct = float(
            risk_config.get("session_drawdown_pause_pct", 0.02)
        )
        self._session_baseline_equity: float | None = None
        # Keyed by the Amsterdam trading-day date string (ADR-006) so baseline
        # and pause TTL reset at Amsterdam midnight, not UTC midnight.
        self._session_trading_day: str | None = None
        # Maker execution spike (fix-hl-maker-execution-spike.md).
        # Pending maker orders (keyed by symbol) waiting for fill or expiry.
        # Default order_intent is TAKER_IOC — maker path is behind config flag.
        self._order_intent = str(risk_config.get("order_intent", _ORDER_INTENT_TAKER))
        self._maker_fill_max_wait_sec = float(risk_config.get("maker_fill_max_wait_sec", 30.0))
        self._maker_fee_entry_bps = float(risk_config.get("maker_fee_entry_bps", 1.5))
        self._pending_makers: dict[str, _PendingMaker] = {}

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
            self._circuit_breaker = HLCircuitBreaker(self.redis_ops, self._risk_config)
            self._stop_hit_monitor = HLStopHitMonitor(self.redis_ops, self._risk_config)
            self._metrics = MetricsEmitter(self.redis_ops)
            for symbol in self._hl_config.symbols:
                self._last_ids[symbol] = "0-0"
                # WI-1: prefer the DURABLE cursor — resume strictly AFTER the last
                # PROCESSED approval so a restart does not silently lose approvals
                # emitted while down. A resume-time staleness filter in
                # _consume_and_execute ACK-skips stale backlog entries (counted),
                # which is what makes durable resume safe (replaying stale approvals
                # would cause paper rejects → consecutive_rejects → kill switch).
                durable = load_durable_cursor(self.redis_ops, "executor", symbol)
                if durable is not None:
                    self._last_ids[symbol] = durable
                    self._approved_resume_pending.add(symbol)
                    logger.info(
                        "[hl_executor] Resumed risk_approved cursor %s → %s (durable)",
                        symbol,
                        durable,
                    )
                else:
                    # Genuine first run: skip retained backlog (seed to latest).
                    try:
                        newest = self.redis_ops.stream_rev_range(
                            hl_risk_approved(symbol), count=1
                        )
                        if newest:
                            entry_id = newest[0][0]
                            if isinstance(entry_id, bytes):
                                entry_id = entry_id.decode()
                            self._last_ids[symbol] = entry_id
                            save_durable_cursor(self.redis_ops, "executor", symbol, entry_id)
                            logger.info(
                                "[hl_executor] Seeded risk_approved cursor %s → %s "
                                "(skip backlog, first run)",
                                symbol,
                                entry_id,
                            )
                    except Exception as e:
                        logger.warning(
                            "[hl_executor] Could not seed risk_approved cursor for %s: %s",
                            symbol,
                            e,
                        )
                # Same backlog-skip for manual intents: a pre-restart intent must
                # never replay against a fresh book.
                self._intent_last_ids[symbol] = self._seed_intent_cursor(symbol)
            self._rehydrate_positions()
            self._rehydrate_shadows()
            logger.info("[hl_executor] Initialized symbols=%s", self._hl_config.symbols)
        except Exception as e:
            self._safe_state.enter(f"init_failure: {e}")
            raise
        self._heartbeat.start()

    # --- M0.3 restart survival: rebuild the book from hl:executor:positions ---

    def _rehydrate_positions(self) -> None:
        """Rebuild the in-memory position book from the published payload (M0.3).

        SPEC-009 S9.1 restart-recovery row: paper positions are virtual, so the
        published ``hl:executor:positions`` payload IS the position — including
        the tranche ladder and ratchet state. Fail-safe at every level: a
        malformed entry is skipped, an unreadable key leaves the book empty.
        Opt-out knob: ``rehydrate_positions`` (risk config, default True).
        """
        if not bool(self._risk_config.get("rehydrate_positions", True)):
            return
        for sym, data in self._read_published_positions().items():
            if sym not in self._hl_config.symbols or not isinstance(data, dict):
                continue
            pos = self._position_from_payload(sym, data)
            if pos is None:
                continue
            # Journal reopens BEFORE the stop restore: a failed restore flattens
            # immediately, and that close can only journal the trade (with its
            # seeded pre-restart MAE/MFE) if the entry is already open.
            self._reopen_journal_entry(pos, data)
            if not self._restore_protective_stop(pos):
                continue
            self._open_positions[sym] = pos
            logger.info(
                "[hl_executor] Rehydrated %s %s size=%s stop=%.2f tranches=%d/%d trade_id=%s",
                sym, pos.side.value, pos.size, pos.stop_loss_px,
                pos.tranches_filled, len(pos.tp_targets_px), pos.trade_id,
            )

    def _read_published_positions(self) -> dict:
        try:
            raw = self.redis_ops.string_get(hl_executor_positions())
            payload = json.loads(raw) if raw else {}
        except Exception:
            logger.warning("[hl_executor] positions rehydrate read failed", exc_info=True)
            return {}
        return payload if isinstance(payload, dict) else {}

    def _position_from_payload(self, sym: str, data: dict) -> _OpenPosition | None:
        """Map one published position back to an _OpenPosition; None = skip (fail-safe)."""
        try:
            side = Side(str(data.get("side", "")))
            size = float(data.get("size", 0) or 0)
            entry_px = float(data.get("entry_px", 0) or 0)
            lifecycle = TradeLifecycle(str(data.get("lifecycle", TradeLifecycle.ACTIVE.value)))
            if size <= 0 or entry_px <= 0 or self._lifecycle.is_terminal(lifecycle):
                return None
            opened_ms = int(float(data.get("opened_at_ms", 0) or 0))
            return _OpenPosition(
                symbol=sym,
                side=side,
                size=size,
                entry_px=entry_px,
                stop_loss_px=float(data.get("stop_px", 0) or 0),
                target_px=float(data.get("target_px", 0) or 0),
                lifecycle=lifecycle,
                filled_ts=opened_ms / 1000.0 if opened_ms > 0 else time.time(),
                stop_verified_ts=time.time(),
                atr_at_entry=float(data.get("atr_at_entry", 0) or 0),
                r_distance=float(data.get("r_distance", 0) or 0),
                trade_id=str(data.get("trade_id", "")),
                peak_mark_px=float(data.get("peak_mark_px", 0) or entry_px),
                regime_at_entry=str(data.get("regime_at_entry", "")),
                initial_size=float(data.get("initial_size", 0) or size),
                tp_targets_px=[float(t) for t in data.get("tp_targets_px") or []],
                tp_fractions=[float(f) for f in data.get("tp_fractions") or []],
                tranches_filled=int(data.get("tranches_filled", 0) or 0),
                closed_size=float(data.get("closed_size", 0) or 0),
                closed_notional=float(data.get("closed_notional", 0) or 0),
                setup_id=str(data.get("setup_id", "")),
                bar_interval=self._valid_bar_interval(data.get("bar_interval")),
                funding_usd=float(data.get("funding_usd", 0) or 0),
                funding_last_accrual_ts=float(data.get("funding_last_accrual_ts", 0) or 0),
                stop_style=str(data.get("stop_style", "")),
                runner_trailing=bool(data.get("runner_trailing", False)),
            )
        except (TypeError, ValueError):
            logger.warning("[hl_executor] Skipping malformed rehydrate entry for %s", sym)
            return None

    def _restore_protective_stop(self, pos: _OpenPosition) -> bool:
        """Re-arm the stop on a rehydrated position; no stop, no position (S9.1).

        Paper mode is synchronous/virtual — a synthetic id suffices (stop checks
        are mark-vs-px per tick). A live client must re-place the real trigger;
        on failure the position is flattened immediately.
        """
        if pos.stop_loss_px <= 0:
            self._open_positions[pos.symbol] = pos
            self._flatten_position(pos.symbol, "rehydrate_no_stop")
            return False
        if self._exchange_client is None:
            pos.stop_order_id = f"paper_stop_{pos.symbol}_{pos.trade_id}_rehydrated"
            return True
        stop_id = self._place_live_trigger(pos, pos.stop_loss_px, "sl")
        if not stop_id:
            self._open_positions[pos.symbol] = pos
            self._flatten_position(pos.symbol, "rehydrate_stop_place_error")
            return False
        pos.stop_order_id = stop_id
        return True

    def _reopen_journal_entry(self, pos: _OpenPosition, payload: dict) -> None:
        """Resume MAE/MFE tracking for a rehydrated trade, seeded with the
        pre-restart excursions published in the position payload so the final
        journaled mae_R/mfe_R cover the whole trade, not just the post-restart
        leg. A legacy/malformed seed degrades to zeros (the old
        sampling-restarts-now behavior) — never to a lost journal entry."""
        if not pos.trade_id:
            return
        mae_px, mfe_px, sample_count = self._excursion_seed(payload)
        try:
            self._journal.open(
                pos.trade_id,
                pos.symbol,
                pos.side,
                entry_px=pos.entry_px,
                entry_ts_ms=int(pos.filled_ts * 1000),
                capital_usd=self._capital_usd,
                r_unit=self._journal_r_unit(pos),
                setup_id=pos.setup_id,
                mae_px=mae_px,
                mfe_px=mfe_px,
                sample_count=sample_count,
            )
            self._open_trade_ids[pos.symbol] = pos.trade_id
        except Exception:
            logger.error(
                "[hl_executor] Failed to reopen journal for %s", pos.trade_id, exc_info=True
            )

    @staticmethod
    def _excursion_seed(payload: dict) -> tuple[float, float, int]:
        """Pre-restart MAE/MFE excursion seed from the published payload; zeros
        when the fields are absent (pre-upgrade payload) or malformed (fail-safe)."""
        try:
            return (
                float(payload.get("mae_px", 0) or 0),
                float(payload.get("mfe_px", 0) or 0),
                int(payload.get("sample_count", 0) or 0),
            )
        except (TypeError, ValueError):
            return 0.0, 0.0, 0

    def run_cycle(self) -> None:
        assert self._kill_switch is not None
        assert self._circuit_breaker is not None
        assert self._metrics is not None

        if not is_data_fresh(self.redis_ops):
            logger.warning("[hl_executor] Data stale — skipping cycle")
            return

        # Kill switch halts NEW entries, but the stop watcher MUST keep protecting
        # already-open positions (SPEC-009 S8.3, S9) — never leave a stop unmanaged.
        if not self._kill_switch.is_active():
            for symbol in self._hl_config.symbols:
                self._consume_and_execute(symbol)

        # Manual intents run REGARDLESS of the kill switch — close-during-halt is
        # the single most important manual action. The gate enforces
        # risk-reducing-only (close / partial / tighten) while halted.
        self._consume_manual_intents()
        self._manage_active_trades()
        self._manage_shadow_exits()
        # Sample BEFORE publishing so the payload carries this cycle's excursions —
        # the M0.3 rehydrate seeds the reopened journal from the published state,
        # and publishing first would lose the final pre-restart sample.
        self._sample_open_trades()
        self._publish_state()
        self._session_drawdown_guard()

    def _consume_and_execute(self, symbol: str) -> None:
        assert self._circuit_breaker is not None
        assert self._metrics is not None
        assert self._kill_switch is not None

        last_id = self._last_ids.get(symbol, "0-0")
        start = exclusive_stream_start(last_id)
        entries = self.redis_ops.stream_range(
            hl_risk_approved(symbol), start=start, end="+"
        )
        if not entries:
            return

        staleness_ms = int(self.config.risk.stale_data_threshold_sec * 1000)
        now_ms = int(time.time() * 1000)
        # Staleness filter armed only for the first post-resume drain per symbol.
        apply_staleness = symbol in self._approved_resume_pending
        self._approved_resume_pending.discard(symbol)
        for entry_id, fields in entries:
            eid = entry_id.decode() if isinstance(entry_id, bytes) else entry_id
            # WI-1: advance + persist the durable cursor for EVERY entry (executed
            # or ACK-skipped) so a restart resumes strictly after it (off-by-one safe).
            self._last_ids[symbol] = eid
            save_durable_cursor(self.redis_ops, "executor", symbol, eid)

            f = {
                (k.decode() if isinstance(k, bytes) else k): (
                    v.decode() if isinstance(v, bytes) else v
                )
                for k, v in fields.items()
            }

            # WI-1: resume-time staleness filter — a backlog approval older than the
            # freshness window is ACK-skipped (counted), NEVER executed. Replaying a
            # stale approval would only produce a paper reject (consecutive_rejects →
            # kill switch). An intentional skip: no record_reject, cursor already advanced.
            if apply_staleness and is_stream_entry_stale(
                int(f.get("exchange_ts", 0) or 0), staleness_ms=staleness_ms, now_ms=now_ms
            ):
                count_resumed_skip(self.redis_ops)
                logger.info(
                    "[hl_executor] ACK-skipped stale resume approval %s %s ts=%s",
                    symbol,
                    eid,
                    f.get("exchange_ts"),
                )
                continue

            if self._circuit_breaker.is_tripped():
                self._metrics.increment("rejects_total")
                self._kill_switch.activate("circuit_breaker_tripped")
                continue

            raw_features = self.redis_ops.string_get(hl_features(symbol))
            if not raw_features:
                self._circuit_breaker.record_reject()
                self._metrics.increment("rejects_total")
                if self._circuit_breaker.is_tripped():
                    self._kill_switch.activate("circuit_breaker_tripped")
                continue

            features = json.loads(raw_features)
            try:
                signal = Signal(
                    symbol=f.get("symbol", symbol),
                    side=Side(f.get("side", "LONG")),
                    size=float(f.get("size", 0)),
                    confidence=float(f.get("confidence", 0)),
                    setup_id=f.get("setup_id", ""),
                    exchange_ts=int(f.get("exchange_ts", 0)),
                )
                ref_px = float(f.get("price", 0)) or float(
                    features.get("mark_px") or features.get("oracle_px") or 1.0
                )
                signal.price = ref_px

                # Anti-churn guard: drop same-side re-fires and too-soon reversals
                # BEFORE any fill. An intentional skip — never record_reject (that
                # would trip the breaker); the cursor already advanced above.
                churn_reason = self._churn_skip_reason(signal)
                if churn_reason is not None:
                    self._metrics.increment("churn_suppressed_total")
                    logger.debug(
                        "[hl_executor] Churn-suppressed %s %s (%s) — no fill, no reject",
                        symbol,
                        signal.side.value,
                        churn_reason,
                    )
                    continue

                pre_score_raw = f.get("pre_trade_score", "")
                pre_trade_score = (
                    float(pre_score_raw) if pre_score_raw not in (None, "") else None
                )
                pre_ctx: PreTradeContext | None = None
                pctx_json = f.get("pre_trade_context", "")
                if pctx_json:
                    try:
                        pre_ctx = PreTradeContext.from_json(pctx_json)
                    except (json.JSONDecodeError, TypeError, ValueError):
                        pre_ctx = None

                l2, oracle_px, mid_px = _synthetic_l2_from_features(features)
                if mid_px <= 0 or not l2:
                    self._circuit_breaker.record_reject()
                    self._metrics.increment("rejects_total")
                    if self._circuit_breaker.is_tripped():
                        self._kill_switch.activate("circuit_breaker_tripped")
                    continue

                order = Order(market=signal.symbol, side=signal.side, size=signal.size)

                if self._order_intent == _ORDER_INTENT_MAKER:
                    self._enqueue_maker_entry(signal, order, l2, pre_ctx, pre_trade_score, features)
                    continue

                paper_result = self._paper_sim.fill(
                    order, l2, oracle_px=oracle_px, mid_px=mid_px
                )

                if paper_result.filled_size > 0.0 and paper_result.avg_px is not None:
                    fill_px = float(paper_result.avg_px)
                    self._apply_fill(signal, fill_px, paper_result, pre_ctx, pre_trade_score, features)
                    slippage_bps = (
                        float(paper_result.slippage_bps)
                        if paper_result.slippage_bps is not None
                        else 0.0
                    )
                    self._circuit_breaker.record_successful_order()
                    self._circuit_breaker.record_slippage_breach(slippage_bps > 50.0)
                    self._metrics.increment("fills_total")
                else:
                    self._circuit_breaker.record_reject()
                    self._metrics.increment("rejects_total")
                    if self._circuit_breaker.is_tripped():
                        self._kill_switch.activate("circuit_breaker_tripped")

            except Exception:
                logger.error(
                    "[hl_executor] Error executing approved entry %s %s",
                    eid,
                    symbol,
                    exc_info=True,
                )
                self._circuit_breaker.record_reject()
                self._metrics.increment("rejects_total")
                if self._circuit_breaker.is_tripped():
                    self._kill_switch.activate("circuit_breaker_tripped")

    def _churn_skip_reason(self, signal: Signal) -> str | None:
        """Return why this approved signal should be skipped as churn, else None.

        Anti-whipsaw guard keyed off state the executor already owns. It NEVER gates
        protective exits — stop/target/flatten close via _close_position, not here.
          - same_side: a re-fire matching the open position carries no new
            information and a same-size add is a no-op — skip it.
          - min_hold: an opposite-side reversal before the position has been held
            min_hold_sec is whipsaw — keep the position, let stop/target exit it.
          - entry_cooldown: re-entry within entry_cooldown_sec of this symbol's
            last exit (only when the cooldown is enabled, i.e. > 0).
          - stop_cooldown: same symbol+side re-entry within stop_cooldown_sec of
            a GENUINE stop-out (rung-0 stop_hit only — profit-protective
            ratchet/breakeven/runner-trail exits never arm it).
        """
        pos = self._open_positions.get(signal.symbol)
        if pos is not None:
            if pos.side == signal.side:
                return "same_side"
            if self._min_hold_sec > 0 and (time.time() - pos.filled_ts) < self._min_hold_sec:
                return "min_hold"
        if self._entry_cooldown_sec > 0:
            last_exit = self._last_exit_ts.get(signal.symbol)
            if last_exit is not None and (time.time() - last_exit) < self._entry_cooldown_sec:
                return "entry_cooldown"
        if self._stop_cooldown_sec > 0:
            last_stop = self._last_stop_exit_ts.get((signal.symbol, signal.side.value))
            if last_stop is not None and (time.time() - last_stop) < self._stop_cooldown_sec:
                return "stop_cooldown"
        return None

    # --- Maker execution spike (TAKER_IOC default; MAKER_POST_ONLY behind flag) ---

    def _enqueue_maker_entry(
        self,
        signal: Signal,
        order: Order,
        l2: dict,
        pre_ctx: object | None,
        pre_trade_score: float | None,
        features: dict,
    ) -> None:
        """Queue a resting post-only maker limit at near-touch. Called when order_intent=MAKER."""
        assert self._metrics is not None
        bids = l2.get("bids", [])
        asks = l2.get("asks", [])
        try:
            if order.side == Side.LONG:
                limit_px = float(bids[0][0]) if bids else 0.0
            else:
                limit_px = float(asks[0][0]) if asks else 0.0
        except (IndexError, TypeError, ValueError):
            limit_px = 0.0
        if limit_px <= 0:
            self._metrics.increment("maker_misses_total")
            return
        self._pending_makers[signal.symbol] = _PendingMaker(
            signal=signal,
            pre_ctx=pre_ctx,
            pre_trade_score=pre_trade_score,
            features=features,
            limit_px=limit_px,
            placed_at=time.time(),
        )
        logger.info(
            "[hl_executor] Maker limit queued symbol=%s side=%s limit_px=%.4f",
            signal.symbol,
            signal.side.value,
            limit_px,
        )

    def _check_pending_makers(self, symbol: str, mark_px: float) -> None:
        """Attempt to fill or expire a pending maker order for this symbol."""
        assert self._metrics is not None
        pending = self._pending_makers.get(symbol)
        if pending is None:
            return
        signal = pending.signal
        order = Order(market=symbol, side=signal.side, size=signal.size)
        result = check_maker_fill(
            order=order,
            limit_px=pending.limit_px,
            mark_px=mark_px,
            placed_at=pending.placed_at,
            max_wait_sec=self._maker_fill_max_wait_sec,
            now=time.time(),
        )
        if result.filled and result.avg_px is not None:
            del self._pending_makers[symbol]
            self._apply_fill(
                signal, result.avg_px, result, pending.pre_ctx, pending.pre_trade_score, pending.features
            )
            self._metrics.increment("maker_fills_total")
            self._metrics.increment("fills_total")
            logger.info(
                "[hl_executor] Maker fill symbol=%s limit_px=%.4f fee_bps=%.2f",
                symbol,
                pending.limit_px,
                self._maker_fee_entry_bps,
            )
        elif result.reject_reason == "maker_expired":
            del self._pending_makers[symbol]
            self._metrics.increment("maker_misses_total")
            self._metrics.increment("rejects_total")
            logger.info("[hl_executor] Maker limit expired symbol=%s", symbol)

    # --- Entry fill → protect-or-flatten (SPEC-009 S1, S8, S9) ---

    def _apply_fill(
        self,
        signal: Signal,
        fill_px: float,
        paper_result: object,
        pre_ctx: PreTradeContext | None,
        pre_trade_score: float | None,
        features: dict,
    ) -> None:
        sym = signal.symbol
        self._close_existing_for_reversal(sym, fill_px)

        filled_sz = float(getattr(paper_result, "filled_size", signal.size))
        pos = self._build_open_position(sym, signal, fill_px, filled_sz, pre_ctx, features)

        # Story 221: capture the session-start equity baseline on the first fill of
        # the UTC day (AFTER the position dict reflects this fill).
        self._open_positions[sym] = pos
        # Failure-safe (SPEC-009 S9): once the position is recorded, ANY error before
        # the protective stop is confirmed MUST flatten it — never retain a naked
        # position. _protect_position handles its own stop failures internally; this
        # guard additionally covers an unexpected raise in baseline/journal/trade-log.
        try:
            self._record_session_baseline_if_first_fill()
            trade_id = f"hl_{sym}_{time.time_ns()}"
            pos.trade_id = trade_id
            self._open_journal_entry(trade_id, signal, fill_px)
            # Honest modeled slippage — NOT the sweep's zero (the synthetic paper
            # book is infinite-depth at mid, so its slippage is always 0). A1.
            slippage_bps = self._paper_slippage_bps(features)
            self._write_trade_log(
                trade_id, signal, paper_result, slippage_bps, pos, pre_ctx, pre_trade_score
            )
            # Place + verify the protective stop; flatten (no naked position) on failure.
            self._protect_position(sym)
        except Exception:
            logger.error(
                "[hl_executor] post-fill error for %s — flattening (no naked position)",
                sym,
                exc_info=True,
            )
            self._flatten_position(sym, "apply_fill_error")
        # Open a shadow only when the live position survived _protect_position.
        if sym in self._open_positions:
            self._try_open_shadow(sym)

    def _close_existing_for_reversal(self, sym: str, fill_px: float) -> None:
        """A new entry for an open symbol reverses it: realize PnL + close the old trade.

        Same close core as every other exit (blended VWAP accounting included) —
        only the breaker's flatten counter is skipped: a reversal is a strategy
        decision, not a protective flatten."""
        self._close_position(sym, fill_px, "reversal_signal", "", count_flatten=False)

    def _build_open_position(
        self,
        sym: str,
        signal: Signal,
        fill_px: float,
        filled_sz: float,
        pre_ctx: PreTradeContext | None,
        features: dict,
    ) -> _OpenPosition:
        stop_px = self._resolve_stop_px(signal.side, fill_px, pre_ctx, features)
        tp_targets, tp_fractions = self._resolve_tranche_plan(pre_ctx)
        target_px = tp_targets[0] if tp_targets else self._resolve_target_px(pre_ctx)
        atr = self._safe_float(features.get("atr_1m")) or 0.0
        r_distance = abs(fill_px - stop_px) if stop_px > 0 else 0.0
        return _OpenPosition(
            symbol=sym,
            side=signal.side,
            size=filled_sz,
            entry_px=fill_px,
            stop_loss_px=stop_px,
            target_px=target_px,
            lifecycle=TradeLifecycle.FILLED,
            filled_ts=time.time(),
            atr_at_entry=atr,
            r_distance=r_distance,
            peak_mark_px=fill_px,
            regime_at_entry=self._read_regime(sym) or "",
            initial_size=filled_sz,
            tp_targets_px=tp_targets,
            tp_fractions=tp_fractions,
            setup_id=signal.setup_id,
            bar_interval=self._bar_interval_for_setup(signal.setup_id),
            stop_style=pre_ctx.exit_rules.stop_style if pre_ctx is not None else "",
        )

    @staticmethod
    def _resolve_tranche_plan(pre_ctx: PreTradeContext | None) -> tuple[list[float], list[float]]:
        """The priced TP ladder (targets, fractions-of-initial) — ([], []) = legacy.

        Tranche behavior is entered ONLY when the planner explicitly flagged
        ``tranche_mode`` (M0.1); malformed ladders degrade to legacy fail-safe.
        """
        if pre_ctx is None or not pre_ctx.exit_rules.tranche_mode:
            return [], []
        targets = [float(t) for t in pre_ctx.exit_rules.targets]
        fractions = [float(p) for p in pre_ctx.exit_rules.partials]
        if not targets or len(fractions) != len(targets):
            return [], []
        if any(t <= 0 for t in targets) or any(not 0.0 < f <= 1.0 for f in fractions):
            return [], []
        if sum(fractions) > 1.0 + 1e-9:
            return [], []
        return targets, fractions

    def _resolve_stop_px(
        self, side: Side, fill_px: float, pre_ctx: PreTradeContext | None, features: dict
    ) -> float:
        """Prefer the real stop carried in the context (Story 02/04); ATR proxy otherwise."""
        if pre_ctx is not None and pre_ctx.stop_loss > 0:
            return float(pre_ctx.stop_loss)
        atr = self._safe_float(features.get("atr_1m"))
        if not atr or atr <= 0:
            return 0.0
        dist = float(self._risk_config.get("k_atr", 2.0)) * atr
        return fill_px - dist if side == Side.LONG else fill_px + dist

    def _resolve_target_px(self, pre_ctx: PreTradeContext | None) -> float:
        if pre_ctx is None or not pre_ctx.exit_rules.targets:
            return 0.0
        target = float(pre_ctx.exit_rules.targets[0])
        return target if target > 0 else 0.0

    def _protect_position(self, sym: str) -> None:
        """Place + verify the protective stop, then the TP; FLATTEN on any failure.

        Failure-safe (SPEC-009 S9): no confirmed stop → no held position.
        """
        pos = self._open_positions.get(sym)
        if pos is None:
            return
        if pos.stop_loss_px <= 0:
            self._flatten_position(sym, "stop_unavailable")
            return
        stop_id = self._place_protective_stop(pos)
        if not stop_id:
            self._flatten_position(sym, "stop_place_error")
            return
        pos.stop_order_id = stop_id
        if not self._verify_stop_placed(pos):
            self._flatten_position(sym, "stop_verify_failed")
            return
        pos.stop_verified_ts = time.time()
        self._lifecycle.transition(pos, TradeLifecycle.STOP_VERIFIED)
        self._place_target(pos)
        self._lifecycle.transition(pos, TradeLifecycle.ACTIVE)
        self._update_trade_log_lifecycle(pos)

    def _place_protective_stop(self, pos: _OpenPosition) -> str | None:
        """Place a stop-market reduce-only trigger. Returns an order id, or None on failure."""
        if pos.stop_loss_px <= 0:
            return None
        if self._exchange_client is None:
            return f"paper_stop_{pos.symbol}_{pos.trade_id}"
        return self._place_live_trigger(pos, pos.stop_loss_px, "sl")

    def _place_target(self, pos: _OpenPosition) -> None:
        """Place the next pending take-profit (non-fatal; SPEC-009 S1.9).

        Ladder mode places ONE resting TP at a time — the next rung, sized to its
        tranche — and re-arms here after each fill. (Paper mode evaluates rungs
        per-tick anyway; the sequential order is the live-client shape.)"""
        if pos.target_px <= 0:
            pos.tp_order_id = None
            return
        pos.tp_order_id = self._place_tp_order(pos)
        # TARGET_VERIFIED is an initial-protect milestone (S1.9). A mid-trade
        # re-arm after a tranche fill must NOT regress an ACTIVE/TRAILING trade.
        if pos.tp_order_id and pos.lifecycle == TradeLifecycle.STOP_VERIFIED:
            self._lifecycle.transition(pos, TradeLifecycle.TARGET_VERIFIED)

    def _place_tp_order(self, pos: _OpenPosition) -> str | None:
        if pos.target_px <= 0:
            return None
        if self._exchange_client is None:
            return f"paper_tp_{pos.symbol}_{pos.trade_id}_t{pos.tranches_filled}"
        tp_size = self._next_tranche_size(pos) if pos.tp_targets_px else pos.size
        if tp_size <= 0:
            return None
        return self._place_live_trigger(pos, pos.target_px, "tp", size=tp_size)

    def _place_live_trigger(
        self, pos: _OpenPosition, trigger_px: float, tpsl: str, size: float | None = None
    ) -> str | None:
        """Route a reduce-only trigger order through the live exchange client."""
        close_side = Side.SHORT if pos.side == Side.LONG else Side.LONG
        try:
            ack = self._exchange_client.place_order(
                symbol=pos.symbol,
                side=close_side,
                size=size if size is not None else pos.size,
                price=trigger_px,
                order_type="Market",
                reduce_only=True,
                trigger_px=trigger_px,
                tpsl=tpsl,
                is_market=True,
            )
        except Exception:
            logger.error(
                "[hl_executor] %s order placement error for %s", tpsl, pos.symbol, exc_info=True
            )
            return None
        if ack is None or getattr(ack, "status", None) == "rejected":
            return None
        return getattr(ack, "order_id", None) or f"{tpsl}_{pos.symbol}"

    def _verify_stop_placed(self, pos: _OpenPosition) -> bool:
        """Confirm the stop is live within stop_verify_timeout_sec of the fill (S1.8).

        Paper mode: placement is synchronous, so this is a belt-and-suspenders check
        that the stop order was acked within the window (the non-ack path already
        flattens in _protect_position). [VERIFY] live mode should ALSO re-query open
        orders to catch a silent post-ack cancel (SPEC-009 S9.1).
        """
        if not pos.stop_order_id:
            return False
        return (time.time() - pos.filled_ts) <= self._stop_verify_timeout_sec

    # --- Stop watcher: per-cycle stop/target/time exits + breakeven (SPEC-009 S8.3) ---

    def _manage_active_trades(self) -> None:
        for sym in list(self._open_positions.keys()):
            try:
                self._manage_one(sym)
            except Exception:
                logger.error("[hl_executor] manage failed for %s", sym, exc_info=True)
        # Maker spike: check pending resting orders against current mark price.
        for sym in list(self._pending_makers.keys()):
            try:
                mark = self._read_mark_px(sym)
                if mark is not None:
                    self._check_pending_makers(sym, mark)
            except Exception:
                logger.error("[hl_executor] maker-check failed for %s", sym, exc_info=True)

    def _manage_one(self, sym: str) -> None:
        pos = self._open_positions.get(sym)
        if pos is None or self._lifecycle.is_terminal(pos.lifecycle):
            return
        mark = self._read_mark_px(sym)
        if mark is None:
            return
        self._accrue_position_funding(pos)
        self._update_peak_mark(pos, mark)
        if self._exit_on_stop_or_target(pos, mark):
            return
        if self._time_stop_elapsed(pos):
            self._close_position(sym, mark, "time_stop", "time_stop")
            return
        if pos.stop_style == STOP_STYLE_RATCHET:
            # Priced rungs ratchet manually (no MFE-breakeven, no whole-position
            # Chandelier — M0.3). REC 2: once the ladder is exhausted, the runner
            # trails so it banks spikes instead of riding to time_stop.
            self._maybe_advance_runner_trail(pos)
            return
        self._maybe_move_breakeven(pos, mark)
        self._maybe_advance_trail(pos)

    def _exit_on_stop_or_target(self, pos: _OpenPosition, mark: float) -> bool:
        if pos.stop_loss_px > 0 and self._trigger_crossed(pos, pos.stop_loss_px, "sl", mark):
            self._on_stop_hit(pos, pos.stop_loss_px)
            return True
        if pos.tp_targets_px:
            return self._scale_out_crossed_tranches(pos, mark)
        if pos.target_px > 0 and self._trigger_crossed(pos, pos.target_px, "tp", mark):
            self._close_position(pos.symbol, pos.target_px, "target_hit", "")
            return True
        return False

    # --- M0.1 multi-tranche scale-out -------------------------------------

    def _scale_out_crossed_tranches(self, pos: _OpenPosition, mark: float) -> bool:
        """Fill every crossed rung in order, each AT ITS OWN trigger price (a gap
        through TP1+TP2 banks both tranches at their rungs, not at the gap mark).
        Returns True when the position fully closed (no-runner ladder exhausted)."""
        while pos.tranches_filled < len(pos.tp_targets_px):
            rung_px = pos.tp_targets_px[pos.tranches_filled]
            if not self._trigger_crossed(pos, rung_px, "tp", mark):
                return False
            if self._is_final_full_close_rung(pos):
                self._close_position(pos.symbol, rung_px, "target_hit", "")
                return True
            self._fill_tranche(pos, rung_px)
            if pos.size <= self._dust_threshold(pos):
                self._close_position(pos.symbol, rung_px, "target_hit", "")
                return True
        return False

    def _is_final_full_close_rung(self, pos: _OpenPosition) -> bool:
        """Last priced rung with no runner fraction closes the WHOLE remainder —
        exact close via _close_position, no float-dust position left behind."""
        is_last = pos.tranches_filled == len(pos.tp_targets_px) - 1
        has_runner = sum(pos.tp_fractions) < 1.0 - 1e-9
        return is_last and not has_runner

    def _fill_tranche(self, pos: _OpenPosition, fill_px: float) -> None:
        """Bank one tranche at its rung: realize PnL on the tranche size (fraction
        of INITIAL size, clamped to remaining), ratchet (M0.3) + re-arm the stop in
        ONE replace (new px + reduced size), place the next TP, record."""
        idx = pos.tranches_filled
        fraction = pos.tp_fractions[idx]
        closed = min(pos.initial_size * fraction, pos.size)
        self._realized_pnl_usd += self._signed_pnl(pos, fill_px, closed)
        pos.size -= closed
        pos.closed_size += closed
        pos.closed_notional += closed * fill_px
        pos.tranches_filled = idx + 1
        pos.target_px = self._next_pending_target_px(pos)
        self._maybe_ratchet_stop(pos)
        self._replace_stop(pos)
        self._place_target(pos)
        self._write_partial_exit_fact(
            pos, fill_px, fraction, closed, reason=f"tp{idx + 1}_fill"
        )
        self._update_trade_log_lifecycle(pos)
        if self._metrics is not None:
            self._metrics.increment("tranche_fills_total")

    def _maybe_ratchet_stop(self, pos: _OpenPosition) -> None:
        """M0.3 manual ratchet: stop → entry after TP1, → TP(k−1) after TPk.

        Mutates the stop px only (the caller owns the order replace). Tighten-only:
        an operator stop tighter than the rung is never loosened back to it. The
        rung after TP1 is EXACTLY entry (the 0.1·ATR buffer belongs to the
        MFE-breakeven path, which the ratchet style disables)."""
        if pos.stop_style != STOP_STYLE_RATCHET:
            return
        rung = next_ratchet_stop_px(pos.entry_px, pos.tp_targets_px, pos.tranches_filled, pos.side)
        if rung is None:
            return
        if self._is_more_favorable_stop(pos, rung):
            pos.stop_loss_px = rung

    @staticmethod
    def _next_pending_target_px(pos: _OpenPosition) -> float:
        if pos.tranches_filled < len(pos.tp_targets_px):
            return pos.tp_targets_px[pos.tranches_filled]
        return 0.0

    @staticmethod
    def _next_tranche_size(pos: _OpenPosition) -> float:
        if pos.tranches_filled >= len(pos.tp_fractions):
            return 0.0
        return min(pos.initial_size * pos.tp_fractions[pos.tranches_filled], pos.size)

    @staticmethod
    def _dust_threshold(pos: _OpenPosition) -> float:
        return max(pos.initial_size, 1.0) * 1e-9

    @staticmethod
    def _blended_exit_px(pos: _OpenPosition, final_px: float) -> float:
        """Volume-weighted average exit across all partials + the final close.

        R is linear in price, so journaling the blended px yields the true
        whole-trade realized_R with no journal schema change."""
        total = pos.closed_size + pos.size
        if pos.closed_size <= 0 or total <= 0:
            return final_px
        return (pos.closed_notional + pos.size * final_px) / total

    def _trigger_crossed(self, pos: _OpenPosition, trigger_px: float, tpsl: str, mark: float) -> bool:
        """Reuse PaperSim's trigger logic to decide whether a stop/TP has crossed."""
        close_side = Side.SHORT if pos.side == Side.LONG else Side.LONG
        order = Order(
            market=pos.symbol, side=close_side, size=pos.size,
            trigger_px=trigger_px, tpsl=tpsl, is_market=True,
        )
        res = self._paper_sim.fill(order, {}, oracle_px=mark, mid_px=mark, mark_px_for_trigger=mark)
        return res.trigger_fired

    def _on_stop_hit(self, pos: _OpenPosition, exit_px: float) -> None:
        sym = pos.symbol
        exit_reason = self._stop_exit_reason(pos)
        self._close_position(sym, exit_px, exit_reason, "")
        # Only genuine protective stop-outs feed the anomalous-stop-hit breaker
        # (SPEC-009 S9.3). A run of breakeven/ratchet exits is profit protection,
        # not a regime failure, and must never halt trading.
        if exit_reason != "stop_hit":
            return
        if self._stop_cooldown_sec > 0:
            self._last_stop_exit_ts[(sym, pos.side.value)] = time.time()
        if self._stop_hit_monitor is not None and self._stop_hit_monitor.record_stop_hit(sym):
            # Anomalous stop-hit burst (SPEC-009 S9.3) — halt all trading.
            if self._kill_switch is not None:
                self._kill_switch.activate("anomalous_stop_hits")

    @staticmethod
    def _stop_exit_reason(pos: _OpenPosition) -> str:
        """Attribute a stop-fill exit: a runner-trail stop (REC 2) is the runner's
        Chandelier exit; a TRAILING stop is the breakeven/trail stop; a ratcheted
        stop after >= 1 banked tranche is the manual ratchet (M0.3) — all three are
        profit-protective, only rung-0 hits are genuine stop-outs. The runner-trail
        check comes first so a trailed runner is not miscounted as a priced ratchet."""
        if pos.runner_trailing:
            return "runner_trail_stop"
        if pos.lifecycle == TradeLifecycle.TRAILING:
            return "breakeven_stop"
        if pos.stop_style == STOP_STYLE_RATCHET and pos.tranches_filled >= 1:
            return "ratchet_stop"
        return "stop_hit"

    def _accrue_position_funding(self, pos: _OpenPosition) -> None:
        """Advance the position's running funding P&L to now (B2). Fail-safe.

        Uses the CURRENT snapshot ``funding_rate`` for the span since the last
        accrual, so the rate path is integrated at management-cycle resolution
        instead of guessed once at close. The clock advances only when a rate
        was known: a feed gap is priced at the next known rate, and a hold with
        no rate ever ends at 0.0 (the existing fail-safe posture).
        """
        try:
            rate = self._read_feature_snapshot(pos.symbol).get("funding_rate")
            if rate is None:
                return
            now = time.time()
            last = pos.funding_last_accrual_ts or pos.filled_ts
            elapsed = now - last
            if elapsed <= 0:
                return
            pos.funding_usd += accrue_funding_usd(
                side=pos.side,
                notional_usd=pos.entry_px * pos.size,
                funding_rate=rate,
                elapsed_seconds=elapsed,
            )
            pos.funding_last_accrual_ts = now
        except Exception:
            logger.debug(
                "[hl_executor] funding accrual failed for %s", pos.symbol, exc_info=True
            )

    def _time_stop_elapsed(self, pos: _OpenPosition) -> bool:
        horizon = horizon_seconds(self._time_stop_bars, pos.bar_interval)
        if horizon <= 0 or pos.filled_ts <= 0:
            return False
        return (time.time() - pos.filled_ts) >= horizon

    @staticmethod
    def _bar_interval_for_setup(setup_id: str) -> str:
        """The strategy's clock from the registry; unknown setup -> legacy 1m."""
        try:
            return strategy_registry.get_meta(setup_id).bar_interval
        except Exception:
            return "1m"

    @staticmethod
    def _valid_bar_interval(raw: object) -> str:
        interval = str(raw or "1m")
        return interval if interval in KNOWN_BAR_INTERVALS else "1m"

    def _maybe_move_breakeven(self, pos: _OpenPosition, mark: float) -> None:
        """Move the stop to breakeven once unrealized PnL reaches breakeven_at_r (S5.2)."""
        if pos.r_distance <= 0 or pos.lifecycle == TradeLifecycle.TRAILING:
            return
        if self._unrealized_r(pos, mark) < self._breakeven_at_r:
            return
        # Tighten-only ratchet: a manual stop tighter than breakeven must never be
        # loosened back to it (effective stop = tightest of manual/trail/protective).
        be_px = self._breakeven_stop_px(pos)
        if self._is_more_favorable_stop(pos, be_px):
            pos.stop_loss_px = be_px
            self._replace_stop(pos)
        self._lifecycle.transition(pos, TradeLifecycle.TRAILING)
        self._update_trade_log_lifecycle(pos)

    def _unrealized_r(self, pos: _OpenPosition, mark: float) -> float:
        if pos.side == Side.LONG:
            return (mark - pos.entry_px) / pos.r_distance
        return (pos.entry_px - mark) / pos.r_distance

    def _breakeven_stop_px(self, pos: _OpenPosition) -> float:
        """Entry plus a small buffer (0.1 ATR) so the BE stop never rounds to a loss."""
        buffer = 0.1 * pos.atr_at_entry
        return pos.entry_px + buffer if pos.side == Side.LONG else pos.entry_px - buffer

    def _replace_stop(self, pos: _OpenPosition) -> None:
        if self._exchange_client is not None and pos.stop_order_id:
            try:
                self._exchange_client.cancel_order(pos.symbol, pos.stop_order_id)
            except Exception:
                logger.warning("[hl_executor] cancel stop failed for %s", pos.symbol, exc_info=True)
        pos.stop_order_id = self._place_protective_stop(pos)

    # --- Chandelier trail: advance the stop as the trade runs (SPEC-009 S3.3) ---

    def _update_peak_mark(self, pos: _OpenPosition, mark: float) -> None:
        """Track the most favorable mark since entry (LONG: highest, SHORT: lowest)."""
        if pos.side == Side.LONG:
            pos.peak_mark_px = max(pos.peak_mark_px, mark)
        else:
            pos.peak_mark_px = min(pos.peak_mark_px, mark)

    def _maybe_advance_trail(self, pos: _OpenPosition) -> None:
        """Ratchet the stop to a Chandelier level once TRAILING (SPEC-009 S3.3).

        Recomputes a Chandelier stop each cycle from the favorable extreme and the
        live ATR, advancing the stop ONLY when the new level is more favorable —
        never widening, never crossing back through the breakeven stop. ``TRAILING``
        used to mean "parked at breakeven" (the breakeven move flipped the state and
        nothing trailed). Failure-safe: a missing ATR leaves the stop untouched.
        """
        if pos.lifecycle != TradeLifecycle.TRAILING:
            return
        self._apply_chandelier_trail(pos)

    def _maybe_advance_runner_trail(self, pos: _OpenPosition) -> None:
        """REC 2 runner-only Chandelier: trail the surviving runner of a ratchet
        ladder once every priced rung has filled.

        Without this the runner has no trailing stop at all — it rides the last
        ratcheted rung until the 1-hour ``time_stop``, surrendering most of its MFE
        (the 2026-06-15 banger peaked +24.4R and exited +9.48R on the clock). The
        trail banks spikes without choking the fat tail because it only acts on the
        runner fraction, AFTER the priced ladder is done; priced-rung ratchet
        behavior is untouched. Off by config → legacy ride-to-time_stop.
        """
        if not self._runner_trail_enabled or not self._is_runner_phase(pos):
            return
        self._apply_chandelier_trail(pos)

    def _is_runner_phase(self, pos: _OpenPosition) -> bool:
        """True once a ratchet ladder's priced rungs are all filled and a runner
        fraction is still open (size above dust)."""
        return is_runner_phase(
            pos.tp_targets_px, pos.tranches_filled, pos.size, self._dust_threshold(pos)
        )

    def _apply_chandelier_trail(self, pos: _OpenPosition) -> None:
        """Advance the stop to the live Chandelier level when it tightens the stop.

        Shared by the legacy TRAILING trail and the REC 2 runner trail. Failure-safe:
        a missing ATR leaves the stop untouched. Marks ``runner_trailing`` once a
        ratchet runner's stop has moved, so the exit is attributed to the trail.
        """
        atr = self._read_atr_for_trail(pos.symbol)
        if atr is None:
            return
        level = self._trail_chandelier_level(pos, atr)
        if not self._is_more_favorable_stop(pos, level):
            return
        pos.stop_loss_px = level
        if pos.stop_style == STOP_STYLE_RATCHET:
            pos.runner_trailing = True
        self._replace_stop(pos)
        self._update_trade_log_lifecycle(pos)

    def _trail_chandelier_level(self, pos: _OpenPosition, atr: float) -> float:
        """Chandelier stop hung k_trail*ATR off the favorable extreme since entry."""
        return chandelier_level(pos.peak_mark_px, atr, k=self._k_trail, side=pos.side.value)

    def _is_more_favorable_stop(self, pos: _OpenPosition, level: float) -> bool:
        """True when ``level`` tightens the stop: higher for LONG, lower for SHORT."""
        if pos.side == Side.LONG:
            return level > pos.stop_loss_px
        return level < pos.stop_loss_px

    def _read_atr_for_trail(self, symbol: str) -> float | None:
        """Live ATR for the trail from hl:features (same key the stop engine reads).

        None when unavailable or non-positive — fail-safe: no advance, no crash.
        """
        try:
            raw = self.redis_ops.string_get(hl_features(symbol))
            features = json.loads(raw) if raw else {}
        except Exception:
            return None
        atr = self._safe_float(features.get(self._trail_atr_key))
        return atr if atr and atr > 0 else None

    # --- Manual intents: consume → gate → apply → ack (Phase 3 Slice C) ---

    def _seed_intent_cursor(self, symbol: str) -> str:
        """Newest intent entry id (skip the restart backlog), or '0-0'. Fail-safe."""
        try:
            newest = self.redis_ops.stream_rev_range(hl_manual_intent(symbol), count=1)
            if newest:
                entry_id = newest[0][0]
                return entry_id.decode() if isinstance(entry_id, bytes) else entry_id
        except Exception:
            logger.warning(
                "[hl_executor] Could not seed intent cursor for %s", symbol, exc_info=True
            )
        return "0-0"

    def _consume_manual_intents(self) -> None:
        for symbol in self._hl_config.symbols:
            try:
                self._consume_intents_for(symbol)
            except Exception:
                logger.error(
                    "[hl_executor] manual-intent consume failed for %s", symbol, exc_info=True
                )

    def _consume_intents_for(self, symbol: str) -> None:
        last_id = self._intent_last_ids.get(symbol, "0-0")
        entries = self.redis_ops.stream_range(
            hl_manual_intent(symbol), start=exclusive_stream_start(last_id), end="+"
        )
        for entry_id, fields in entries:
            eid = entry_id.decode() if isinstance(entry_id, bytes) else entry_id
            self._intent_last_ids[symbol] = eid
            f = self._decode_fields(fields)
            intent = parse_manual_intent(f)
            if intent is None:
                self._write_intent_ack(
                    symbol, f.get("intent_id", eid), f.get("action", ""), "rejected", "malformed"
                )
                continue
            self._process_intent(symbol, intent)

    def _process_intent(self, symbol: str, intent: ManualIntent) -> None:
        action = intent.action.value
        try:
            pos = self._open_positions.get(symbol)
            mark = self._read_mark_px(symbol)
            candidate_stop = self._candidate_stop_px(intent, pos)
            decision = validate_manual_intent(
                intent,
                side=pos.side if pos else None,
                current_stop_px=pos.stop_loss_px if pos else 0.0,
                mark_px=mark,
                candidate_stop_px=candidate_stop,
                halted=self._kill_switch.is_active() if self._kill_switch else False,
                widen_allowed=self._manual_stop_widen_allowed,
                limits=self._intent_limits,
                realized_pnl_usd=self._realized_pnl_usd,
                capital_usd=self._capital_usd,
            )
            if not decision.approved:
                self._write_intent_ack(symbol, intent.intent_id, action, "rejected", decision.reason)
                return
            applied = self._apply_intent(symbol, intent, mark, candidate_stop)
            status, reason = ("applied", decision.reason) if applied else ("rejected", "apply_failed")
            self._write_intent_ack(symbol, intent.intent_id, action, status, reason)
        except Exception:
            logger.error(
                "[hl_executor] manual intent %s failed for %s", intent.intent_id, symbol,
                exc_info=True,
            )
            self._write_intent_ack(symbol, intent.intent_id, action, "rejected", "intent_error")

    def _candidate_stop_px(self, intent: ManualIntent, pos: _OpenPosition | None) -> float:
        """The effective stop this intent would set (the gate validates it)."""
        if pos is None:
            return 0.0
        if intent.action is ManualIntentAction.STOP_BREAKEVEN:
            return self._breakeven_stop_px(pos)
        if intent.action is ManualIntentAction.ADJUST_STOP:
            return intent.stop_px
        return 0.0

    def _apply_intent(
        self, symbol: str, intent: ManualIntent, mark: float, candidate_stop: float
    ) -> bool:
        pos = self._open_positions[symbol]
        if intent.action is ManualIntentAction.CLOSE:
            self._close_position(symbol, mark, "manual_close", "")
            return True
        if intent.action is ManualIntentAction.PARTIAL_CLOSE:
            return self.partial_close(symbol, intent.pct)
        if intent.action is ManualIntentAction.ADJUST_TARGET:
            self._adjust_target(pos, intent.target_px)
            self._update_trade_log_lifecycle(pos)
            return True
        self._apply_stop_intent(pos, intent, candidate_stop)
        return True

    def _adjust_target(self, pos: _OpenPosition, target_px: float) -> None:
        """Manual target adjust. Ladder mode edits the NEXT pending rung; with the
        ladder exhausted (runner only) it APPENDS a rung for the whole remainder —
        an explicit operator override of the runner's no-auto-close exemption."""
        if not pos.tp_targets_px:
            pos.target_px = target_px
            return
        if pos.tranches_filled < len(pos.tp_targets_px):
            pos.tp_targets_px[pos.tranches_filled] = target_px
        elif pos.initial_size > 0:
            pos.tp_targets_px.append(target_px)
            pos.tp_fractions.append(pos.size / pos.initial_size)
        pos.target_px = self._next_pending_target_px(pos)
        if self._shadow is not None:
            self._shadow.mark_intervened(pos.symbol)

    def _apply_stop_intent(
        self, pos: _OpenPosition, intent: ManualIntent, candidate_stop: float
    ) -> None:
        """Move the stop to the gated candidate; a manual breakeven enters TRAILING
        (it is the same state the engine's own breakeven move produces)."""
        pos.stop_loss_px = candidate_stop
        self._replace_stop(pos)
        if (
            intent.action is ManualIntentAction.STOP_BREAKEVEN
            and pos.lifecycle != TradeLifecycle.TRAILING
        ):
            self._lifecycle.transition(pos, TradeLifecycle.TRAILING)
        self._update_trade_log_lifecycle(pos)
        if self._shadow is not None:
            self._shadow.mark_intervened(pos.symbol)

    def partial_close(self, symbol: str, pct: float) -> bool:
        """Close ``pct`` of the open position at the current mark (Slice C primitive).

        Realizes PnL on the closed fraction, writes a partial-exit fact to the
        trade log, re-places the protective stop for the reduced size, and keeps
        the remainder under management. PRESERVES the ACTIVE/TRAILING sub-state —
        never ``lifecycle = PARTIAL_EXIT``, which would re-arm the breakeven guard
        and disturb the trail.
        """
        pos = self._open_positions.get(symbol)
        if pos is None or not 0.0 < pct < 1.0:
            return False
        mark = self._read_mark_px(symbol)
        if mark is None:
            return False
        closed_size = pos.size * pct
        self._realized_pnl_usd += self._signed_pnl(pos, mark, closed_size)
        pos.size -= closed_size
        pos.closed_size += closed_size
        pos.closed_notional += closed_size * mark
        self._replace_stop(pos)
        self._write_partial_exit_fact(pos, mark, pct, closed_size)
        if self._shadow is not None:
            self._shadow.mark_intervened(symbol)
        return True

    def _write_partial_exit_fact(
        self,
        pos: _OpenPosition,
        exit_px: float,
        pct: float,
        closed_size: float,
        reason: str = "manual_close",
    ) -> None:
        """Merge a partial-exit fact onto the trade-log hash. Additive — the trade
        stays open (no exit_reason / terminal lifecycle); last partial wins."""
        if not pos.trade_id:
            return
        try:
            self.redis_ops.hash_set(
                hl_trade_log(pos.trade_id),
                {
                    "remaining_size": str(pos.size),
                    "partial_exit_reason": reason,
                    "partial_exit_pct": str(pct),
                    "partial_exit_size": str(closed_size),
                    "partial_exit_px": str(exit_px),
                    "partial_exit_ts": str(int(time.time() * 1000)),
                    "partial_realized_r": self._realized_r_str(pos, exit_px),
                    "tranches_filled": str(pos.tranches_filled),
                },
            )
        except Exception:
            logger.warning(
                "[hl_executor] partial-exit fact write failed for %s", pos.trade_id,
                exc_info=True,
            )

    def _write_intent_ack(
        self, symbol: str, intent_id: str, action: str, status: str, reason: str
    ) -> None:
        """Last-wins ack hash the UI polls for the ToastAck. Fail-safe."""
        try:
            self.redis_ops.hash_set(
                hl_manual_intent_ack(symbol),
                {
                    "intent_id": intent_id,
                    "action": action,
                    "status": status,
                    "reason": reason,
                    "ts_ms": str(int(time.time() * 1000)),
                },
            )
        except Exception:
            logger.warning(
                "[hl_executor] intent ack write failed for %s", symbol, exc_info=True
            )

    @staticmethod
    def _decode_fields(fields: dict) -> dict[str, str]:
        return {
            (k.decode() if isinstance(k, bytes) else k): (
                v.decode() if isinstance(v, bytes) else v
            )
            for k, v in fields.items()
        }

    # --- Position close / flatten (protective; never counted as a reject) ---

    def _close_position(
        self,
        sym: str,
        exit_px: float,
        exit_reason: str,
        flatten_reason: str,
        count_flatten: bool = True,
    ) -> None:
        pos = self._open_positions.get(sym)
        if pos is None:
            return
        trade_id = pos.trade_id
        # Final funding tail (B2): accrue the span since the last management
        # cycle, then read ONE accumulated fact for both the journal and the
        # trade-log accounting — the two consumers can no longer diverge.
        self._accrue_position_funding(pos)
        funding_usd = pos.funding_usd
        # Whole-trade accounting: partial exits (tranches/manual) already realized
        # their PnL at their own prices — the journal + realized_R close at the
        # blended VWAP so a scaled-out trade reports its true blended R.
        vwap_px = self._blended_exit_px(pos, exit_px)
        realized_r = self._realized_r_str(pos, vwap_px)
        n_exits = pos.tranches_filled + 1
        self._realize_pnl(pos, exit_px)
        self._lifecycle.transition(pos, TradeLifecycle.FULL_EXIT)
        self._close_journal_entry(
            sym,
            exit_px=vwap_px,
            exit_reason=exit_reason,
            n_exits=n_exits,
            funding_usd=funding_usd,
        )
        if exit_reason in _NON_POLICY_EXITS:
            self._try_force_close_shadow(sym, exit_px, exit_reason)
        del self._open_positions[sym]
        self._last_exit_ts[sym] = time.time()
        if count_flatten and self._circuit_breaker is not None:
            self._circuit_breaker.record_flatten()
        self._update_trade_log_exit(
            trade_id,
            exit_reason,
            flatten_reason,
            exit_px,
            realized_r,
            vwap_px,
            extra_fields=self._time_stop_exit_fields(pos, exit_reason),
            funding_usd=funding_usd,
        )

    def _time_stop_exit_fields(
        self, pos: _OpenPosition, exit_reason: str
    ) -> dict[str, str]:
        """AC: a time_stop row must explain itself — the bars and clock that closed it."""
        if exit_reason != "time_stop":
            return {}
        return {
            "time_stop_bars": str(self._time_stop_bars),
            "bar_interval": pos.bar_interval,
        }

    def _flatten_position(self, sym: str, reason: str) -> None:
        """Market reduce-only flatten at the current mark. Fail-safe — never raises."""
        try:
            pos = self._open_positions.get(sym)
            mark = self._read_mark_px(sym) or (pos.entry_px if pos else 0.0)
            self._close_position(sym, mark, "flatten", reason)
        except Exception:
            logger.error("[hl_executor] flatten failed for %s", sym, exc_info=True)

    def _realize_pnl(self, pos: _OpenPosition, exit_px: float) -> None:
        self._realized_pnl_usd += self._signed_pnl(pos, exit_px, pos.size)

    @staticmethod
    def _signed_pnl(pos: _OpenPosition, exit_px: float, size: float) -> float:
        """Side-signed PnL (USD) for closing ``size`` at ``exit_px``."""
        if pos.side == Side.LONG:
            return (exit_px - pos.entry_px) * size
        return (pos.entry_px - exit_px) * size

    def _paper_fee_usd(self, size: float, px: float, leg: str) -> float:
        """Config-backed estimated paper fee for one fill leg. The fallback is the
        ONE owner (TAKER_FEE_BPS_PER_LEG) — never a bare literal — so live paper and
        the backtest harness cannot price a fill's fee differently."""
        cfg = self.config.hyperliquid.target_planner_config()
        key = "taker_fee_entry_bps" if leg == "entry" else "taker_fee_exit_bps"
        fee_bps = float(cfg.get(key, TAKER_FEE_BPS_PER_LEG) or 0.0)
        return abs(size * px) * fee_bps / 10_000.0

    @staticmethod
    def _paper_slippage_bps(features: dict) -> float:
        """Honest per-leg slippage (bps). Half the live L2 spread (+ fixed impact)
        when a ``spread_bps`` feature is present, else the shared honest default
        (HONEST_SLIPPAGE_BPS_PER_LEG). Never zero — the old infinite-depth-at-mid
        book charged nothing, which is what made paper look ~2.4× too cheap."""
        spread = features.get("spread_bps") if isinstance(features, dict) else None
        try:
            spread_val = float(spread) if spread is not None else 0.0
        except (TypeError, ValueError):
            spread_val = 0.0
        if spread_val > 0.0:
            return spread_val / 2.0 + FIXED_IMPACT_BPS_PER_LEG
        return HONEST_SLIPPAGE_BPS_PER_LEG

    def _paper_slippage_usd(self, size: float, px: float, features: dict) -> float:
        """Estimated slippage cost (USD) for one fill leg."""
        return abs(size * px) * self._paper_slippage_bps(features) / 10_000.0

    def _paper_close_accounting(
        self, trade_id: str, exit_px: float, funding_usd: float = 0.0
    ) -> dict[str, str]:
        """Build estimated paper accounting fields compatible with live exchange rows.

        ``funding_usd`` is the position's ACCUMULATED per-cycle accrual (B2),
        passed in by the close path — this method no longer recomputes a
        terminal spot guess, so both its callers see one funding number.
        """
        data = self.redis_ops.hash_get(hl_trade_log(trade_id)) or {}
        size = float(data.get("size") or 0.0)
        entry_px = float(data.get("fill_px") or 0.0)
        side_raw = str(data.get("side") or "").upper()
        gross = (exit_px - entry_px) * size
        if side_raw in {"SHORT", "SELL"}:
            gross = (entry_px - exit_px) * size
        entry_fee = float(data.get("fee_usd") or 0.0)
        exit_fee = self._paper_fee_usd(size, exit_px, "exit")
        fee = entry_fee + exit_fee
        # Honest slippage on both legs (A1): entry leg from the bps recorded at open,
        # exit leg re-modeled from the current feature snapshot (fail-safe → default).
        entry_slip_bps = float(data.get("slippage_bps") or 0.0)
        entry_slip = abs(size * entry_px) * entry_slip_bps / 10_000.0
        exit_feats = self._read_feature_snapshot(str(data.get("symbol") or ""))
        exit_slip = self._paper_slippage_usd(size, exit_px, exit_feats)
        slippage = entry_slip + exit_slip
        funding = float(funding_usd)
        net = gross - fee - slippage + funding
        return {
            "gross_pnl_usd": str(gross),
            "fee_usd": str(fee),
            "slippage_usd": str(slippage),
            "builder_fee_usd": "0",
            "funding_usd": str(funding),
            "net_pnl_usd": str(net),
            "pnl_usd": str(net),
            "accounting_source": "estimated",
            "fee_token": "USDC",
            "liquidity_role": "taker",
        }

    def _read_feature_snapshot(self, symbol: str) -> dict:
        """Latest feature snapshot (slippage + funding reads); fail-safe → {}."""
        if not symbol:
            return {}
        try:
            raw = self.redis_ops.string_get(hl_features(symbol))
            return json.loads(raw) if raw else {}
        except Exception:
            return {}

    @staticmethod
    def _safe_float(value: object) -> float | None:
        try:
            return float(value) if value is not None else None  # type: ignore[arg-type]
        except (TypeError, ValueError):
            return None

    def _write_trade_log(
        self,
        trade_id: str,
        signal: Signal,
        paper_result: object,
        slippage_bps: float,
        pos: _OpenPosition,
        pre_trade_context: PreTradeContext | None = None,
        pre_trade_score: float | None = None,
    ) -> None:
        try:
            filled_ts = str(time.time())
            entry_fee_usd = self._paper_fee_usd(float(signal.size), float(paper_result.avg_px), "entry")
            fill_dict = {
                "trade_id": trade_id,
                "symbol": signal.symbol,
                "side": signal.side.value,
                "size": str(signal.size),
                "fill_px": str(paper_result.avg_px),
                "slippage_bps": str(slippage_bps),
                "reject_reason": "",
                "setup_id": signal.setup_id,
                "confidence": str(signal.confidence),
                "exchange_ts": str(signal.exchange_ts),
                "filled_ts": filled_ts,
                "capital_usd": str(self._capital_usd),
                "stop_loss_px": str(pos.stop_loss_px),
                "target_px": str(pos.target_px),
                "stop_order_id": pos.stop_order_id or "",
                "tp_order_id": pos.tp_order_id or "",
                "lifecycle_state": pos.lifecycle.value,
                "stop_verified_ts": str(pos.stop_verified_ts) if pos.stop_verified_ts else "0",
                "flatten_reason": "",
                "gross_pnl_usd": "0",
                "fee_usd": str(entry_fee_usd),
                "builder_fee_usd": "0",
                "funding_usd": "0",
                "net_pnl_usd": str(-entry_fee_usd),
                "pnl_usd": str(-entry_fee_usd),
                "accounting_source": "estimated",
                "fee_token": "USDC",
                "liquidity_role": "taker",
                # Phase 1 (HL structural-R) attribution: how the live stop/target
                # were derived, so the paper soak can split structure vs atr/
                # arithmetic. "" when no context (legacy / warmup fallback).
                "stop_basis": (
                    pre_trade_context.stop_basis if pre_trade_context is not None else ""
                ),
                "target_basis": (
                    pre_trade_context.target_basis if pre_trade_context is not None else ""
                ),
            }
            if pre_trade_context is not None:
                fill_dict["pre_trade_context"] = pre_trade_context.to_json()
            if pre_trade_score is not None:
                fill_dict["pre_trade_score"] = str(pre_trade_score)
            fill_dict["pre_trade_blocked"] = "0"
            fill_dict["pre_trade_block_reason"] = ""

            self.redis_ops.hash_set(hl_trade_log(trade_id), fill_dict)
            if self._db is not None:
                hl_fills_repo.insert_hl_fill(self._db, fill_dict)
                self._db.commit()
        except Exception:
            logger.error(
                "[hl_executor] Failed to write trade log %s", trade_id, exc_info=True
            )

    def _update_trade_log_lifecycle(self, pos: _OpenPosition) -> None:
        """Merge the protective-order ids + lifecycle state onto the trade-log hash.

        Writes the live ``stop_loss_px`` so a breakeven/trailing move is reflected
        in the trade log (and dashboard) — otherwise the log keeps showing the
        entry-time stop and a breakeven exit looks like a far-away stop-out.
        """
        if not pos.trade_id:
            return
        try:
            self.redis_ops.hash_set(
                hl_trade_log(pos.trade_id),
                {
                    "stop_loss_px": str(pos.stop_loss_px),
                    "target_px": str(pos.target_px),
                    "stop_order_id": pos.stop_order_id or "",
                    "tp_order_id": pos.tp_order_id or "",
                    "lifecycle_state": pos.lifecycle.value,
                    "stop_verified_ts": str(pos.stop_verified_ts) if pos.stop_verified_ts else "0",
                },
            )
        except Exception:
            logger.warning(
                "[hl_executor] trade-log lifecycle update failed for %s", pos.trade_id, exc_info=True
            )

    def _realized_r_str(self, pos: _OpenPosition, exit_px: float) -> str:
        """Gross R at close from the real stop distance; ``"0"`` when r_distance is unknown.

        Computed at close because the trade-log hash's ``stop_loss_px`` is the live
        (possibly trailed) stop — realized R cannot be reconstructed from it later.
        """
        if pos.r_distance <= 0:
            return "0"
        return f"{self._unrealized_r(pos, exit_px):.4f}"

    def _update_trade_log_exit(
        self,
        trade_id: str,
        exit_reason: str,
        flatten_reason: str,
        exit_px: float,
        realized_r: str,
        exit_vwap_px: float | None = None,
        extra_fields: dict[str, str] | None = None,
        funding_usd: float = 0.0,
    ) -> None:
        """Merge the terminal lifecycle + exit facts onto the trade-log hash.

        ``exit_ts`` (ms), ``exit_px`` and ``realized_r`` are additive and written at
        close — the event log projects them so a take-profit / stop / flatten shows up
        as an exit row with its R outcome. ``exit_px`` is the FINAL fill price;
        ``exit_vwap_px`` blends every partial exit and is what ``realized_r`` is
        computed from (identical to exit_px for an unscaled trade).
        """
        if not trade_id:
            return
        try:
            accounting = self._paper_close_accounting(
                trade_id,
                exit_vwap_px if exit_vwap_px is not None else exit_px,
                funding_usd=funding_usd,
            )
            # fee_usd is the full trade fee (entry + exit legs), counted once at
            # terminal close — same cadence as realized PnL, so the session
            # drawdown guard sees NET equity.
            self._session_fees_usd += float(accounting.get("fee_usd", 0.0) or 0.0)
            self._session_slippage_usd += float(accounting.get("slippage_usd", 0.0) or 0.0)
            self.redis_ops.hash_set(
                hl_trade_log(trade_id),
                {
                    "lifecycle_state": TradeLifecycle.FULL_EXIT.value,
                    "exit_reason": exit_reason,
                    "flatten_reason": flatten_reason or "",
                    "exit_ts": str(int(time.time() * 1000)),
                    "exit_px": str(exit_px),
                    "realized_r": realized_r,
                    "exit_vwap_px": str(exit_vwap_px if exit_vwap_px is not None else exit_px),
                    **accounting,
                    **(extra_fields or {}),
                },
            )
            if self._db is not None:
                hl_fills_repo.update_hl_fill_accounting(self._db, trade_id, accounting)
                self._db.commit()
        except Exception:
            logger.warning(
                "[hl_executor] trade-log exit update failed for %s", trade_id, exc_info=True
            )

    # --- Story 01: MAE/MFE + R-multiple journal ---

    def _open_journal_entry(self, trade_id: str, signal: Signal, fill_px: float) -> None:
        """Start MAE/MFE tracking for a freshly opened position. Fail-safe."""
        try:
            pos = self._open_positions.get(signal.symbol)
            self._journal.open(
                trade_id,
                signal.symbol,
                signal.side,
                entry_px=fill_px,
                entry_ts_ms=int(time.time() * 1000),
                capital_usd=self._capital_usd,
                r_unit=self._journal_r_unit(pos),
                setup_id=signal.setup_id,
            )
            self._open_trade_ids[signal.symbol] = trade_id
        except Exception:
            logger.error(
                "[hl_executor] Failed to open journal entry %s", trade_id, exc_info=True
            )

    @staticmethod
    def _journal_r_unit(pos: _OpenPosition | None) -> float | None:
        """Actual stop distance for R accounting; None lets the journal fall back
        to its entry_px * risk_pct approximation (no stop known)."""
        if pos is None or pos.r_distance <= 0:
            return None
        return pos.r_distance

    def _close_journal_entry(
        self,
        symbol: str,
        exit_px: float,
        exit_reason: str = "reversal_signal",
        n_exits: int = 1,
        funding_usd: float = 0.0,
    ) -> None:
        """Finalize MAE/MFE for the closed position and persist it. Fail-safe."""
        trade_id = self._open_trade_ids.pop(symbol, None)
        if trade_id is None:
            return
        try:
            closed = self._journal.close(
                trade_id,
                exit_px=exit_px,
                exit_ts_ms=int(time.time() * 1000),
                exit_reason=exit_reason,
                regime=self._read_regime(symbol),
            )
            if n_exits != 1:
                closed = dataclasses.replace(closed, n_exits=n_exits)
            net_fields = self._journal_net_fields(trade_id, closed, funding_usd)
            if net_fields:
                closed = dataclasses.replace(closed, **net_fields)
            if self._db is not None:
                journal_repo.insert_journal_entry(self._db, closed)
                self._db.commit()
        except Exception:
            logger.error(
                "[hl_executor] Failed to close journal entry for %s", symbol, exc_info=True
            )

    def _journal_net_fields(
        self, trade_id: str, closed: ClosedTrade, funding_usd: float = 0.0
    ) -> dict:
        """A2 (Net-Edge Reset story 252): honest net accounting for a LIVE journal
        row, reusing A1's ``_paper_close_accounting`` as the single cost owner.

        The trade-log hash keeps the FULL size and the journal closes at the VWAP
        exit, so a constant per-leg bps makes the owner's whole-trade fee already
        equal Σ per-leg ladder fees (no double charge). Net PnL is normalized into R
        with the journal's own ``r_unit``. Fail-safe: any error returns ``{}`` and
        the row stays gross-only rather than crashing the close. The backtest and
        shadow-trail paths never call this.
        """
        try:
            accounting = self._paper_close_accounting(
                trade_id, closed.exit_px, funding_usd=funding_usd
            )
            data = self.redis_ops.hash_get(hl_trade_log(trade_id)) or {}
            size = float(data.get("size") or 0.0)
            net_pnl = float(accounting.get("net_pnl_usd") or 0.0)
            denom = closed.r_unit * size
            return {
                "fee_usd": float(accounting.get("fee_usd") or 0.0),
                "funding_usd": float(accounting.get("funding_usd") or 0.0),
                "net_pnl_usd": net_pnl,
                "net_realized_R": (net_pnl / denom) if denom > 0 else None,
                "accounting_source": accounting.get("accounting_source") or "estimated",
            }
        except Exception:
            logger.warning(
                "[hl_executor] journal net accounting failed for %s", trade_id, exc_info=True
            )
            return {}

    def _sample_open_trades(self) -> None:
        """Update MAE/MFE for every open trade once per cycle using the latest mark."""
        for symbol, trade_id in list(self._open_trade_ids.items()):
            self._journal.sample(trade_id, self._read_mark_px(symbol))

    # --- Shadow A/B exit bookkeeper (hl-shadow-exit-ab-test.md) ---

    def _try_open_shadow(self, sym: str) -> None:
        """Open a virtual control position for the live entry (fail-safe)."""
        if self._shadow is None:
            return
        pos = self._open_positions.get(sym)
        if pos is None:
            return
        # Control arm uses the plan's first rung as its single TP.
        if pos.tp_targets_px:
            tp_px = pos.tp_targets_px[0]
        elif pos.target_px > 0:
            tp_px = pos.target_px
        else:
            return  # no TP in plan — cannot open a meaningful shadow
        try:
            self._shadow.open(
                symbol=sym,
                trade_id=pos.trade_id,
                side=pos.side,
                entry_px=pos.entry_px,
                entry_ts_ms=int(pos.filled_ts * 1000),
                size=pos.initial_size if pos.initial_size > 0 else pos.size,
                stop_px=pos.stop_loss_px,
                tp_px=tp_px,
                r_distance=pos.r_distance,
                atr_at_entry=pos.atr_at_entry,
                # Same unit as the live journal entry: actual stop distance, so
                # live vs shadow_trail R deltas compare 1:1 (R-scale fix 2026-06-12).
                r_unit=pos.r_distance if pos.r_distance > 0 else pos.entry_px * self._risk_pct,
                risk_pct=self._risk_pct,
                capital_usd=self._capital_usd,
                setup_id=pos.setup_id,
            )
        except Exception:
            logger.error("[hl_executor] Failed to open shadow for %s", sym, exc_info=True)

    def _try_force_close_shadow(self, sym: str, exit_px: float, exit_reason: str) -> None:
        """Force-close the shadow at the non-policy exit price (fail-safe)."""
        if self._shadow is None or not self._shadow.is_open(sym):
            return
        try:
            outcome = self._shadow.force_close(sym, exit_px, int(time.time() * 1000), exit_reason)
            if outcome is not None:
                self._record_shadow_outcome(outcome)
        except Exception:
            logger.error("[hl_executor] shadow force-close failed for %s", sym, exc_info=True)

    def _manage_shadow_exits(self) -> None:
        """Advance every open shadow one price tick; persist completed outcomes."""
        if self._shadow is None:
            return
        for sym in list(self._shadow.open_symbols()):
            try:
                mark = self._read_mark_px(sym)
                if mark is None:
                    continue
                atr = self._read_atr_for_trail(sym)
                outcome = self._shadow.feed(sym, mark, atr if atr is not None else 0.0, time.time())
                if outcome is not None:
                    self._record_shadow_outcome(outcome)
            except Exception:
                logger.error("[hl_executor] shadow tick failed for %s", sym, exc_info=True)

    def _rehydrate_shadows(self) -> None:
        """Rebuild shadow positions from the published Redis state (restart survival)."""
        if self._shadow is None:
            return
        if not bool(self._risk_config.get("rehydrate_positions", True)):
            return
        try:
            raw = self.redis_ops.string_get(hl_executor_shadow_exits())
            payload = json.loads(raw) if raw else {}
        except Exception:
            logger.warning("[hl_executor] shadow rehydrate read failed", exc_info=True)
            return
        if not isinstance(payload, dict):
            return
        for sym, data in payload.items():
            if sym not in self._hl_config.symbols or not isinstance(data, dict):
                continue
            self._shadow.load_state(sym, data)
            logger.info(
                "[hl_executor] Rehydrated shadow %s trade_id=%s trailing=%s",
                sym, data.get("trade_id"), data.get("is_trailing"),
            )

    def _record_shadow_outcome(self, outcome: ShadowOutcome) -> None:
        """Persist a completed shadow outcome to hl_trade_journal (fail-safe)."""
        if self._db is None:
            return
        try:
            closed = ClosedTrade(
                trade_id=outcome.trade_id,
                symbol=outcome.symbol,
                side=outcome.side.value,
                entry_px=outcome.entry_px,
                exit_px=outcome.exit_px,
                entry_ts_ms=outcome.entry_ts_ms,
                exit_ts_ms=outcome.exit_ts_ms,
                time_in_trade_sec=(outcome.exit_ts_ms - outcome.entry_ts_ms) / 1000.0,
                capital_usd=outcome.capital_usd,
                risk_pct=outcome.risk_pct,
                r_unit=outcome.r_unit,
                realized_R=outcome.realized_R,
                mae_R=outcome.mae_R,
                mfe_R=outcome.mfe_R,
                exit_reason=outcome.exit_reason,
                regime=self._read_regime(outcome.symbol),
                setup_id=outcome.setup_id,
                variant="shadow_trail",
                n_exits=1,
                intervened=outcome.intervened,
            )
            journal_repo.insert_journal_entry(self._db, closed)
            self._db.commit()
            logger.debug(
                "[hl_executor] Shadow outcome %s %.2fR (%s) %s",
                outcome.trade_id, outcome.realized_R, outcome.exit_reason, outcome.symbol,
            )
        except Exception:
            logger.error(
                "[hl_executor] Failed to record shadow outcome %s", outcome.trade_id,
                exc_info=True,
            )

    def _read_mark_px(self, symbol: str) -> float | None:
        """Latest mark for a symbol from hl:features; None when unavailable (fail-safe)."""
        try:
            raw = self.redis_ops.string_get(hl_features(symbol))
            features = json.loads(raw) if raw else {}
        except Exception:
            return None
        mark = features.get("mark_px") or features.get("oracle_px")
        return float(mark) if mark else None

    def _read_regime(self, symbol: str) -> str | None:
        """Current regime label from hl:regime:current; None on miss/parse error (fail-safe)."""
        try:
            raw = self.redis_ops.string_get(regime_current(symbol))
            if not raw:
                return None
            return json.loads(raw).get("regime")
        except Exception:
            return None

    def _publish_state(self) -> None:
        payload = {sym: self._position_payload(pos) for sym, pos in self._open_positions.items()}
        try:
            self.redis_ops.string_set(
                hl_executor_positions(), json.dumps(payload)
            )
            self.redis_ops.string_set(
                hl_executor_realized_pnl(), str(self._realized_pnl_usd)
            )
            if self._shadow is not None:
                self.redis_ops.string_set(
                    hl_executor_shadow_exits(), json.dumps(self._shadow.get_all_state())
                )
        except Exception:
            logger.warning("[hl_executor] Failed to publish state", exc_info=True)

    def _position_payload(self, pos: _OpenPosition) -> dict:
        """The full managed per-position record the terminal reads (publish, don't re-derive).

        Additive to the original ``{side, size, entry_px, stop_px}`` the risk heat
        engine consumes — the rest lets the view builder render the ladder / R-hero /
        engine-state chip without recomputing the engine's decisions.
        """
        mae_r, mfe_r = self._excursions_r(pos)
        journal_entry = self._journal.peek(pos.trade_id)
        return {
            "side": pos.side.value,
            "size": pos.size,
            "entry_px": pos.entry_px,
            # stop_px lets the risk agent's heat engine compute real open-R (S10).
            "stop_px": pos.stop_loss_px,
            "target_px": pos.target_px,
            "r_distance": pos.r_distance,
            "lifecycle": pos.lifecycle.value,
            "opened_at_ms": int(pos.filled_ts * 1000),
            "peak_mark_px": pos.peak_mark_px,
            "trade_id": pos.trade_id,
            "atr_at_entry": pos.atr_at_entry,
            "mae_r": mae_r,
            "mfe_r": mfe_r,
            # Raw excursion state (price deltas + sample count) — the M0.3 restart
            # rehydrate seeds the reopened journal from these; mae_r/mfe_r above are
            # derived against r_distance and not losslessly reversible.
            "mae_px": journal_entry.mae_px if journal_entry else 0.0,
            "mfe_px": journal_entry.mfe_px if journal_entry else 0.0,
            "sample_count": journal_entry.sample_count if journal_entry else 0,
            "regime_at_entry": pos.regime_at_entry,
            # Derived display fact (bars x the position's clock) — the dashboard key
            # keeps its name; the owner of the concept is exits/time_stop.py.
            "time_stop_sec": horizon_seconds(self._time_stop_bars, pos.bar_interval),
            "bar_interval": pos.bar_interval,
            # B2 — running funding accrual survives restart so a rehydrated hold
            # keeps its history and covers the downtime gap on its first cycle.
            "funding_usd": pos.funding_usd,
            "funding_last_accrual_ts": pos.funding_last_accrual_ts,
            # M0.1 tranche state (also the M0.3 restart-rehydrate source of truth).
            "initial_size": pos.initial_size,
            "tp_targets_px": list(pos.tp_targets_px),
            "tp_fractions": list(pos.tp_fractions),
            "tranches_filled": pos.tranches_filled,
            "closed_size": pos.closed_size,
            "closed_notional": pos.closed_notional,
            "setup_id": pos.setup_id,
            "runner_fraction": self._runner_fraction(pos),
            "stop_style": pos.stop_style,
            "runner_trailing": pos.runner_trailing,
        }

    @staticmethod
    def _runner_fraction(pos: _OpenPosition) -> float:
        if not pos.tp_fractions:
            return 0.0
        return max(0.0, 1.0 - sum(pos.tp_fractions))

    def _excursions_r(self, pos: _OpenPosition) -> tuple[float, float]:
        """Live MAE/MFE in R, recomputed against the real stop distance (``r_distance``).

        The journal's own R-unit (``entry × risk%``) differs from ``r_distance``
        (``|entry − stop|``); recomputing here makes the whole card speak one R. Falls
        back to the journal's R when ``r_distance`` is unknown, and (0, 0) when the
        journal has no live entry (fail-safe — publish never raises).
        """
        entry = self._journal.peek(pos.trade_id)
        if entry is None:
            return 0.0, 0.0
        if pos.r_distance > 0:
            return entry.mae_px / pos.r_distance, entry.mfe_px / pos.r_distance
        return entry.mae_R, entry.mfe_R

    # --- Story 221: session-drawdown auto-pause ---

    def _session_unrealized_pnl(self) -> float:
        """Sum unrealized PnL (USD) across open positions using per-symbol marks.

        mark = hl:features:{symbol}:latest mark_px → oracle_px → entry_px (term 0).
        Each symbol's feature read is fail-safe: an unreadable symbol contributes 0
        so the guard can never crash on a missing/corrupt feature snapshot.
        """
        total = 0.0
        for sym, pos in self._open_positions.items():
            try:
                raw = self.redis_ops.string_get(hl_features(sym))
                features = json.loads(raw) if raw else {}
                mark = float(
                    features.get("mark_px")
                    or features.get("oracle_px")
                    or pos.entry_px
                )
            except Exception:
                # Fail-safe: treat an unreadable symbol as 0 contribution.
                continue
            if pos.side == Side.LONG:
                total += (mark - pos.entry_px) * pos.size
            else:
                total += (pos.entry_px - mark) * pos.size
        return total

    def _session_equity(self) -> float:
        """Current session equity (USD) = realized + unrealized PnL - fees - slippage."""
        return (
            self._realized_pnl_usd
            + self._session_unrealized_pnl()
            - self._session_fees_usd
            - self._session_slippage_usd
        )

    def _seconds_to_trading_midnight(self) -> int:
        """Seconds until the next Amsterdam trading-day boundary (TTL for pause/baseline keys).

        Using the Amsterdam day ensures the drawdown pause and baseline keys expire
        at the same midnight the operator's EOD report uses (ADR-006), not 02:00
        Amsterdam (UTC midnight). On DST switch days the TTL is ~23h or ~25h.
        """
        today = current_trading_day()
        _, end_ms = trading_day_bounds(today)
        end_sec = end_ms / 1000
        now_sec = datetime.now(timezone.utc).timestamp()
        return max(1, int(end_sec - now_sec))

    def _record_session_baseline_if_first_fill(self) -> None:
        """On the first fill of the Amsterdam trading day, capture + persist the equity baseline.

        Idempotent within a day: once the baseline exists for `today`, later fills do
        not reset it. A new Amsterdam trading day re-baselines on its first fill.
        """
        today = str(current_trading_day())
        if self._session_trading_day == today and self._session_baseline_equity is not None:
            return
        baseline = self._session_equity()
        self._session_baseline_equity = baseline
        self._session_trading_day = today
        try:
            self.redis_ops.string_set(
                hl_executor_session_baseline(),
                f"{today}|{baseline}",
                ttl=self._seconds_to_trading_midnight(),
            )
        except Exception:
            logger.warning(
                "[hl_executor] Failed to persist session baseline", exc_info=True
            )

    def _load_persisted_baseline_if_same_day(self) -> None:
        """Adopt a persisted baseline only if it belongs to the current Amsterdam trading day.

        A stale-day value (process restarted after Amsterdam midnight) is ignored so
        the next fill re-baselines the new session.
        """
        try:
            raw = self.redis_ops.string_get(hl_executor_session_baseline())
        except Exception:
            return
        if not raw or "|" not in raw:
            return
        date_str, _, val = raw.partition("|")
        today = str(current_trading_day())
        if date_str != today:
            return
        try:
            self._session_baseline_equity = float(val)
            self._session_trading_day = date_str
        except (TypeError, ValueError):
            return

    def _reset_session_day_state(self, today: str) -> None:
        """Drop the day-scoped drawdown baseline and clear the pause latch.

        Driven by the cycle clock (day rollover) or an operator reset — NOT gated
        behind a fill. This is what lets a day that ended >2% down auto-resume: the
        stale in-memory baseline is dropped so the next fill re-baselines, and the
        pause flag is cleared. Without it the guard re-armed hl:executor:paused every
        Amsterdam midnight against yesterday's baseline while risk vetoed every entry,
        so no fill could ever re-baseline (the 2026-07-05 self-deadlock).
        """
        self._session_baseline_equity = None
        self._session_trading_day = today
        self._pause_warned_day = None
        try:
            self.redis_ops.delete(hl_executor_paused())
        except Exception:
            logger.warning(
                "[hl_executor] Failed to clear pause flag on session-day reset",
                exc_info=True,
            )

    def _consume_reset_request(self) -> bool:
        """Consume the operator reset-request marker if present (return True if so).

        reset_hl_trading_halt() (CLI + /hl/reset-halt route) drops the marker so a
        running engine drops its in-memory baseline — a Redis-only DEL of the pause
        flag alone re-arms within ~1s from that in-memory baseline. Fail-safe: any
        Redis error is treated as "no reset requested".
        """
        try:
            if self.redis_ops.string_get(hl_executor_reset_request()) is None:
                return False
            self.redis_ops.delete(hl_executor_reset_request())
            return True
        except Exception:
            return False

    def _session_drawdown_guard(self) -> None:
        """Pause trading when session equity drops >= threshold below the baseline.

        Sets hl:executor:paused = "1" (TTL → next Amsterdam trading-day midnight,
        ADR-006) so HLRiskAgent vetoes new entries. Releases at the Amsterdam
        trading-day boundary (or on an operator reset) by dropping the day-scoped
        baseline on the cycle clock — see _reset_session_day_state.
        Fully fail-safe: any error is logged and swallowed so a guard failure can never
        crash the executor cycle or block exits.
        """
        try:
            today = str(current_trading_day())
            day_rolled_over = (
                self._session_trading_day is not None
                and self._session_trading_day != today
            )
            if self._consume_reset_request() or day_rolled_over:
                self._reset_session_day_state(today)
            if self._session_baseline_equity is None:
                self._load_persisted_baseline_if_same_day()
            if self._session_baseline_equity is None:
                return  # no fills yet today → nothing to guard
            drawdown = self._session_baseline_equity - self._session_equity()
            if drawdown >= self._session_drawdown_pause_pct * self._capital_usd:
                self.redis_ops.string_set(
                    hl_executor_paused(), "1", ttl=self._seconds_to_trading_midnight()
                )
                # The guard runs every 1s cycle — warn once per trading day, not
                # once per cycle (the 2026-07-02 pause emitted ~1 line/sec).
                if self._pause_warned_day != today:
                    self._pause_warned_day = today
                    logger.warning(
                        "[hl_executor] Session drawdown %.2f >= %.2f (%.2f%% of %.2f) — "
                        "trading paused until Amsterdam trading-day midnight",
                        drawdown,
                        self._session_drawdown_pause_pct * self._capital_usd,
                        self._session_drawdown_pause_pct * 100.0,
                        self._capital_usd,
                    )
        except Exception:
            logger.error("[hl_executor] Session drawdown guard failed", exc_info=True)

    def _cleanup(self) -> None:
        self._heartbeat.stop()
