"""HLExecutorAgent — consumes risk-approved signals, paper execution, trade log, PnL/positions."""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from agents.base import BaseAgent
from agents.concerns import (
    HeartbeatPublisher,
    RedisHealthGuard,
    SafeStateManager,
    SyncCycleLoop,
)
from agents.staleness_gate import is_data_fresh
from config.schema import GlobalConfig
from domain.types import Side
from execution.paper_sim import Order, PaperSim
from exits.trade_journal import TradeJournal
from monitoring.metrics import MetricsEmitter
from pre_trade.context import PreTradeContext
from redis_layer.client import RedisClient
from redis_layer.keys import (
    hl_executor_paused,
    hl_executor_positions,
    hl_executor_realized_pnl,
    hl_executor_session_baseline,
    hl_features,
    hl_risk_approved,
    hl_trade_log,
    regime_current,
)
from redis_layer.stream_utils import exclusive_stream_start
from risk.hl_circuit_breakers import HLCircuitBreaker
from risk.hl_kill_switch import HLKillSwitch
from storage import hl_fills_repo, journal_repo
from storage.database import DatabaseManager
from strategy.base import Signal
from venues.hyperliquid.config import HLConfig

logger = logging.getLogger("polyscalper.agents.hl_executor")


@dataclass
class _OpenPosition:
    symbol: str
    side: Side
    size: float
    entry_px: float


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
    """Executes risk-approved HL signals in paper mode."""

    def __init__(
        self,
        config: GlobalConfig,
        hl_config: HLConfig,
        redis_client: RedisClient,
        risk_config: dict,
        capital_usd: float = 10_000.0,
        db: DatabaseManager | None = None,
    ) -> None:
        super().__init__("hl_executor", config, redis_client)
        self._hl_config = hl_config
        self._risk_config = risk_config
        self._capital_usd = capital_usd
        self._db = db
        self._paper_sim = PaperSim()
        self._kill_switch: HLKillSwitch | None = None
        self._circuit_breaker: HLCircuitBreaker | None = None
        self._metrics: MetricsEmitter | None = None
        self._last_ids: dict[str, str] = {}
        self._open_positions: dict[str, _OpenPosition] = {}
        self._open_trade_ids: dict[str, str] = {}
        self._journal = TradeJournal(risk_pct=float(risk_config.get("risk_pct", 0.01)))
        self._realized_pnl_usd: float = 0.0
        # Story 221 — session-drawdown auto-pause state.
        self._session_drawdown_pause_pct = float(
            risk_config.get("session_drawdown_pause_pct", 0.02)
        )
        self._session_baseline_equity: float | None = None
        self._session_date_utc: str | None = None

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
            self._metrics = MetricsEmitter(self.redis_ops)
            for symbol in self._hl_config.symbols:
                self._last_ids[symbol] = "0-0"
                # Cold start: do not XRANGE the full hl:risk_approved backlog (up to maxlen=1000).
                # Replaying stale approvals causes paper rejects → consecutive_rejects → kill switch.
                try:
                    newest = self.redis_ops.stream_rev_range(hl_risk_approved(symbol), count=1)
                    if newest:
                        entry_id = newest[0][0]
                        if isinstance(entry_id, bytes):
                            entry_id = entry_id.decode()
                        self._last_ids[symbol] = entry_id
                        logger.info(
                            "[hl_executor] Seeded risk_approved cursor %s → %s (skip backlog)",
                            symbol,
                            entry_id,
                        )
                except Exception as e:
                    logger.warning(
                        "[hl_executor] Could not seed risk_approved cursor for %s: %s",
                        symbol,
                        e,
                    )
            logger.info("[hl_executor] Initialized symbols=%s", self._hl_config.symbols)
        except Exception as e:
            self._safe_state.enter(f"init_failure: {e}")
            raise
        self._heartbeat.start()

    def run_cycle(self) -> None:
        assert self._kill_switch is not None
        assert self._circuit_breaker is not None
        assert self._metrics is not None

        if self._kill_switch.is_active():
            return
        if not is_data_fresh(self.redis_ops):
            logger.warning("[hl_executor] Data stale — skipping cycle")
            return

        for symbol in self._hl_config.symbols:
            self._consume_and_execute(symbol)

        self._publish_state()
        self._sample_open_trades()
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

        for entry_id, fields in entries:
            eid = entry_id.decode() if isinstance(entry_id, bytes) else entry_id
            self._last_ids[symbol] = eid

            f = {
                (k.decode() if isinstance(k, bytes) else k): (
                    v.decode() if isinstance(v, bytes) else v
                )
                for k, v in fields.items()
            }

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
                paper_result = self._paper_sim.fill(
                    order, l2, oracle_px=oracle_px, mid_px=mid_px
                )

                if paper_result.filled_size > 0.0 and paper_result.avg_px is not None:
                    fill_px = float(paper_result.avg_px)
                    self._apply_fill(signal, fill_px, paper_result, pre_ctx, pre_trade_score)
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

    def _apply_fill(
        self,
        signal: Signal,
        fill_px: float,
        paper_result: object,
        pre_ctx: PreTradeContext | None,
        pre_trade_score: float | None,
    ) -> None:
        sym = signal.symbol
        old = self._open_positions.get(sym)
        if old:
            self._close_journal_entry(sym, exit_px=fill_px)
            if old.side == Side.LONG:
                self._realized_pnl_usd += (fill_px - old.entry_px) * old.size
            else:
                self._realized_pnl_usd += (old.entry_px - fill_px) * old.size

        filled_sz = float(getattr(paper_result, "filled_size", signal.size))
        self._open_positions[sym] = _OpenPosition(
            symbol=sym,
            side=signal.side,
            size=filled_sz,
            entry_px=fill_px,
        )

        # Story 221: capture the session-start equity baseline on the first fill
        # of the UTC day (AFTER the position dict reflects this fill so the
        # baseline includes the just-applied fill).
        self._record_session_baseline_if_first_fill()

        trade_id = f"hl_{sym}_{time.time_ns()}"
        self._open_journal_entry(trade_id, signal, fill_px)
        slippage_bps = float(getattr(paper_result, "slippage_bps", 0.0) or 0.0)
        self._write_trade_log(
            trade_id,
            signal,
            paper_result,
            slippage_bps,
            pre_trade_context=pre_ctx,
            pre_trade_score=pre_trade_score,
        )

    def _write_trade_log(
        self,
        trade_id: str,
        signal: Signal,
        paper_result: object,
        slippage_bps: float,
        pre_trade_context: PreTradeContext | None = None,
        pre_trade_score: float | None = None,
    ) -> None:
        try:
            filled_ts = str(time.time())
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

    # --- Story 01: MAE/MFE + R-multiple journal ---

    def _open_journal_entry(self, trade_id: str, signal: Signal, fill_px: float) -> None:
        """Start MAE/MFE tracking for a freshly opened position. Fail-safe."""
        try:
            self._journal.open(
                trade_id,
                signal.symbol,
                signal.side,
                entry_px=fill_px,
                entry_ts_ms=int(time.time() * 1000),
                capital_usd=self._capital_usd,
                setup_id=signal.setup_id,
            )
            self._open_trade_ids[signal.symbol] = trade_id
        except Exception:
            logger.error(
                "[hl_executor] Failed to open journal entry %s", trade_id, exc_info=True
            )

    def _close_journal_entry(self, symbol: str, exit_px: float) -> None:
        """Finalize MAE/MFE for the reversed position and persist it. Fail-safe."""
        trade_id = self._open_trade_ids.pop(symbol, None)
        if trade_id is None:
            return
        try:
            closed = self._journal.close(
                trade_id,
                exit_px=exit_px,
                exit_ts_ms=int(time.time() * 1000),
                exit_reason="reversal_signal",
                regime=self._read_regime(symbol),
            )
            if self._db is not None:
                journal_repo.insert_journal_entry(self._db, closed)
                self._db.commit()
        except Exception:
            logger.error(
                "[hl_executor] Failed to close journal entry for %s", symbol, exc_info=True
            )

    def _sample_open_trades(self) -> None:
        """Update MAE/MFE for every open trade once per cycle using the latest mark."""
        for symbol, trade_id in list(self._open_trade_ids.items()):
            self._journal.sample(trade_id, self._read_mark_px(symbol))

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
        payload: dict[str, dict] = {}
        for sym, pos in self._open_positions.items():
            payload[sym] = {
                "side": pos.side.value,
                "size": pos.size,
                "entry_px": pos.entry_px,
            }
        try:
            self.redis_ops.string_set(
                hl_executor_positions(), json.dumps(payload)
            )
            self.redis_ops.string_set(
                hl_executor_realized_pnl(), str(self._realized_pnl_usd)
            )
        except Exception:
            logger.warning("[hl_executor] Failed to publish state", exc_info=True)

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
        """Current session equity (USD) = realized + unrealized PnL."""
        return self._realized_pnl_usd + self._session_unrealized_pnl()

    def _seconds_to_midnight_utc(self) -> int:
        """Seconds remaining until the next 00:00 UTC (TTL for the pause/baseline keys)."""
        now = datetime.now(timezone.utc)
        tomorrow = (now + timedelta(days=1)).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        return max(1, int((tomorrow - now).total_seconds()))

    def _record_session_baseline_if_first_fill(self) -> None:
        """On the first fill of the UTC day, capture + persist the equity baseline.

        Idempotent within a day: once the baseline exists for `today`, later fills do
        not reset it. A new UTC day re-baselines on its first fill.
        """
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        if self._session_date_utc == today and self._session_baseline_equity is not None:
            return
        baseline = self._session_equity()
        self._session_baseline_equity = baseline
        self._session_date_utc = today
        try:
            self.redis_ops.string_set(
                hl_executor_session_baseline(),
                f"{today}|{baseline}",
                ttl=self._seconds_to_midnight_utc(),
            )
        except Exception:
            logger.warning(
                "[hl_executor] Failed to persist session baseline", exc_info=True
            )

    def _load_persisted_baseline_if_same_day(self) -> None:
        """Adopt a persisted baseline only if it belongs to the current UTC day.

        A stale-day value (process restarted after midnight) is ignored so the
        next fill re-baselines the new session.
        """
        try:
            raw = self.redis_ops.string_get(hl_executor_session_baseline())
        except Exception:
            return
        if not raw or "|" not in raw:
            return
        date_str, _, val = raw.partition("|")
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        if date_str != today:
            return
        try:
            self._session_baseline_equity = float(val)
            self._session_date_utc = date_str
        except (TypeError, ValueError):
            return

    def _session_drawdown_guard(self) -> None:
        """Pause trading when session equity drops >= threshold below the baseline.

        Sets hl:executor:paused = "1" (TTL → next 00:00 UTC) so HLRiskAgent vetoes new
        entries. Never clears the flag explicitly — it auto-expires at midnight UTC.
        Fully fail-safe: any error is logged and swallowed so a guard failure can never
        crash the executor cycle or block exits.
        """
        try:
            if self._session_baseline_equity is None:
                self._load_persisted_baseline_if_same_day()
            if self._session_baseline_equity is None:
                return  # no fills yet today → nothing to guard
            drawdown = self._session_baseline_equity - self._session_equity()
            if drawdown >= self._session_drawdown_pause_pct * self._capital_usd:
                self.redis_ops.string_set(
                    hl_executor_paused(), "1", ttl=self._seconds_to_midnight_utc()
                )
                logger.warning(
                    "[hl_executor] Session drawdown %.2f >= %.2f (%.2f%% of %.2f) — "
                    "trading paused until 00:00 UTC",
                    drawdown,
                    self._session_drawdown_pause_pct * self._capital_usd,
                    self._session_drawdown_pause_pct * 100.0,
                    self._capital_usd,
                )
        except Exception:
            logger.error("[hl_executor] Session drawdown guard failed", exc_info=True)

    def _cleanup(self) -> None:
        self._heartbeat.stop()
