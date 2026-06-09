"""HL-PR-10: Order Management System for Hyperliquid paper trading.

Gate chain (fail-safe — never raises):
  1. kill_switch.is_active()
  2. risk_limits.check_daily_loss(realized_pnl_usd, capital_usd)
  3. risk_limits.check_position_size(size_usd, capital_usd)
  4. risk_limits.check_exposure(open_positions_sizes, size_usd, capital_usd)
  5. circuit_breaker.is_tripped()
  6. paper_sim.fill(order, l2_snapshot, oracle_px, mid_px)
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field

from domain.types import Side
from execution.paper_sim import Order, PaperSim
from monitoring.alerts import AlertManager
from redis_layer.keys import hl_trade_log
from redis_layer.operations import RedisOperations
from risk.hl_circuit_breakers import HLCircuitBreaker
from risk.hl_kill_switch import HLKillSwitch
from risk.hl_limits import HLRiskLimits
from storage import hl_fills_repo
from storage.database import DatabaseManager
from strategy.base import Signal

from pre_trade.context import PreTradeContext
from pre_trade.framework_gate import PreTradeContextValidator

logger = logging.getLogger(__name__)


@dataclass
class Position:
    symbol: str
    side: Side
    size: float
    entry_px: float
    entry_ts: float


@dataclass
class FillResult:
    filled: bool
    fill_px: float | None
    size: float
    reject_reason: str | None


class OrderManagementSystem:
    """Paper OMS: applies risk gates then delegates to PaperSim."""

    def __init__(
        self,
        paper_sim: PaperSim,
        risk_limits: HLRiskLimits,
        kill_switch: HLKillSwitch,
        circuit_breaker: HLCircuitBreaker,
        redis_ops: RedisOperations,
        capital_usd: float = 10_000.0,
        alert_manager: AlertManager | None = None,
        db: DatabaseManager | None = None,
        pre_trade_validator: PreTradeContextValidator | None = None,
    ) -> None:
        self._paper_sim = paper_sim
        self._risk = risk_limits
        self._ks = kill_switch
        self._cb = circuit_breaker
        self._ops = redis_ops
        self._capital_usd = capital_usd
        self._alert_manager = alert_manager
        self._db = db
        # SPEC-009 S8.2 Gate 0 (Snag #36): blocking pre-trade validator. Optional;
        # default None = no Gate 0 (preserves the existing gate chain).
        self._pre_trade_validator = pre_trade_validator
        self.open_positions: dict[str, Position] = {}
        self.realized_pnl_usd: float = 0.0

    def submit(
        self,
        signal: Signal,
        l2_snapshot: dict | None = None,
        oracle_px: float | None = None,
        mid_px: float | None = None,
        pre_trade_context: PreTradeContext | None = None,
        pre_trade_score: float | None = None,
    ) -> FillResult:
        """Submit a signal through the gate chain and attempt a paper fill."""
        try:
            # Gate 0: blocking pre-trade validation (SPEC-009 S8.2, Snag #36). Active
            # only when a validator is injected AND a context is provided; default off.
            if self._pre_trade_validator is not None and pre_trade_context is not None:
                passed, _score, reason = self._pre_trade_validator.validate(pre_trade_context)
                if not passed:
                    self._cb.record_reject()
                    return FillResult(
                        filled=False, fill_px=None, size=0.0,
                        reject_reason=reason or "pre_trade_incomplete",
                    )

            # Gate 1: kill switch
            if self._ks.is_active():
                if self._alert_manager is not None:
                    self._alert_manager.alert_kill_switch("kill_switch")
                return FillResult(filled=False, fill_px=None, size=0.0, reject_reason="kill_switch")

            # Gate 2: daily loss
            dl = self._risk.check_daily_loss(self.realized_pnl_usd, self._capital_usd)
            if not dl.approved:
                self._cb.record_reject()
                return FillResult(filled=False, fill_px=None, size=0.0, reject_reason=dl.reason)

            # Gate 3: position size
            ref_px = oracle_px or mid_px or 1.0
            size_usd = signal.size * ref_px
            ps = self._risk.check_position_size(size_usd, self._capital_usd)
            if not ps.approved:
                self._cb.record_reject()
                return FillResult(filled=False, fill_px=None, size=0.0, reject_reason=ps.reason)

            # Gate 4: exposure
            open_sizes = [p.size * ref_px for p in self.open_positions.values()]
            exp = self._risk.check_exposure(open_sizes, size_usd, self._capital_usd)
            if not exp.approved:
                self._cb.record_reject()
                return FillResult(filled=False, fill_px=None, size=0.0, reject_reason=exp.reason)

            # Gate 5: circuit breaker
            if self._cb.is_tripped():
                if self._alert_manager is not None:
                    self._alert_manager.alert_circuit_breaker("circuit_breaker")
                return FillResult(filled=False, fill_px=None, size=0.0, reject_reason="circuit_breaker")

            # Gate 6: market data required
            if l2_snapshot is None:
                self._cb.record_reject()
                return FillResult(filled=False, fill_px=None, size=0.0, reject_reason="no_market_data")

            # Attempt paper fill
            order = Order(market=signal.symbol, side=signal.side, size=signal.size)
            paper_result = self._paper_sim.fill(
                order,
                l2_snapshot,
                oracle_px=oracle_px or 0.0,
                mid_px=mid_px or 0.0,
            )

            if paper_result.filled_size > 0.0 and paper_result.avg_px is not None:
                # Update position (replace strategy: positions are replaced, not stacked)
                self.open_positions[signal.symbol] = Position(
                    symbol=signal.symbol,
                    side=signal.side,
                    size=paper_result.filled_size,
                    entry_px=float(paper_result.avg_px),
                    entry_ts=time.time(),
                )
                slippage_bps = float(paper_result.slippage_bps) if paper_result.slippage_bps is not None else 0.0

                # Write trade log to Redis
                trade_id = f"hl_{signal.symbol}_{int(time.time() * 1000)}"
                self._write_trade_log(
                    trade_id,
                    signal,
                    paper_result,
                    slippage_bps,
                    pre_trade_context=pre_trade_context,
                    pre_trade_score=pre_trade_score,
                )

                self._cb.record_successful_order()
                self._cb.record_slippage_breach(slippage_bps > 50.0)

                return FillResult(
                    filled=paper_result.filled,
                    fill_px=float(paper_result.avg_px),
                    size=paper_result.filled_size,
                    reject_reason=None,
                )
            else:
                reject_reason = paper_result.reject_reason or "unfilled"
                self._cb.record_reject()
                return FillResult(filled=False, fill_px=None, size=0.0, reject_reason=reject_reason)

        except Exception:
            logger.error("OMS.submit: unexpected error; failing safe", exc_info=True)
            return FillResult(filled=False, fill_px=None, size=0.0, reject_reason="oms_error")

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

            self._ops.hash_set(hl_trade_log(trade_id), fill_dict)
            if self._db is not None:
                hl_fills_repo.insert_hl_fill(self._db, fill_dict)
                self._db.commit()
        except Exception:
            logger.error("OMS: failed to write trade log for %s", trade_id, exc_info=True)
