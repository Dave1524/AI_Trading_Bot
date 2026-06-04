"""Paper position tracking — entry storage and settlement logic."""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Optional

from contracts import ExitReasonCode, TradeOutcome
from redis_layer.keys import paper_position
from redis_layer.operations import RedisOperations

logger = logging.getLogger(__name__)


@dataclass
class PaperPosition:
    trade_id: str
    market_id: str
    direction: str          # "YES" | "NO"
    size: float
    entry_odds: float       # mid-price at entry
    entry_time: float       # epoch seconds
    time_horizon_sec: int
    time_in_trade_exit_sec: int
    price_below: Optional[float]
    price_above: Optional[float]
    expected_cost_bps: float
    setup_id: str
    order_intent: str
    gas_usd: float
    # PR J: decision context captured at entry
    hypothesis_ids: Optional[str] = None       # JSON array string, e.g. '["odds_lag"]'
    narrative_bias: Optional[float] = None
    learner_weights_snapshot: Optional[str] = None  # JSON object string
    calibration_bucket: Optional[int] = None
    # Story 227: LLM decision_ids that influenced this trade (JSON array string,
    # e.g. '["narrative:m1:1717..."]'). Survives to settlement for value attribution.
    decision_ids: Optional[str] = None

    def to_redis_hash(self) -> dict[str, str]:
        h = {
            "trade_id": self.trade_id,
            "market_id": self.market_id,
            "direction": self.direction,
            "size": str(self.size),
            "entry_odds": str(self.entry_odds),
            "entry_time": str(self.entry_time),
            "time_horizon_sec": str(self.time_horizon_sec),
            "time_in_trade_exit_sec": str(self.time_in_trade_exit_sec),
            "price_below": str(self.price_below) if self.price_below is not None else "",
            "price_above": str(self.price_above) if self.price_above is not None else "",
            "expected_cost_bps": str(self.expected_cost_bps),
            "setup_id": self.setup_id,
            "order_intent": self.order_intent,
            "gas_usd": str(self.gas_usd),
        }
        if self.hypothesis_ids is not None:
            h["hypothesis_ids"] = self.hypothesis_ids
        if self.narrative_bias is not None:
            h["narrative_bias"] = str(self.narrative_bias)
        if self.learner_weights_snapshot is not None:
            h["learner_weights_snapshot"] = self.learner_weights_snapshot
        if self.calibration_bucket is not None:
            h["calibration_bucket"] = str(self.calibration_bucket)
        if self.decision_ids is not None:
            h["decision_ids"] = self.decision_ids
        return h

    @classmethod
    def from_redis_hash(cls, data: dict[str, str]) -> "PaperPosition":
        kwargs: dict = dict(
            trade_id=data["trade_id"],
            market_id=data["market_id"],
            direction=data["direction"],
            size=float(data["size"]),
            entry_odds=float(data["entry_odds"]),
            entry_time=float(data["entry_time"]),
            time_horizon_sec=int(data["time_horizon_sec"]),
            time_in_trade_exit_sec=int(data["time_in_trade_exit_sec"]),
            price_below=float(data["price_below"]) if data.get("price_below") else None,
            price_above=float(data["price_above"]) if data.get("price_above") else None,
            expected_cost_bps=float(data["expected_cost_bps"]),
            setup_id=data["setup_id"],
            order_intent=data["order_intent"],
            gas_usd=float(data["gas_usd"]),
        )
        # Backward-compat: older positions may lack context fields
        if "hypothesis_ids" in data:
            kwargs["hypothesis_ids"] = data["hypothesis_ids"]
        if data.get("narrative_bias"):
            kwargs["narrative_bias"] = float(data["narrative_bias"])
        if "learner_weights_snapshot" in data:
            kwargs["learner_weights_snapshot"] = data["learner_weights_snapshot"]
        if "calibration_bucket" in data:
            kwargs["calibration_bucket"] = int(data["calibration_bucket"])
        if "decision_ids" in data:
            kwargs["decision_ids"] = data["decision_ids"]
        return cls(**kwargs)


def settle_paper_trade(
    entry_odds: float,
    direction: str,
    current_mid: float,
    entry_time: float,
    now_ts: float,
    price_below: Optional[float],
    price_above: Optional[float],
    time_in_trade_exit_sec: int,
    time_horizon_sec: int,
    expected_cost_bps: float = 0.0,
    gas_usd: float = 0.0,
    position_size: float = 1.0,
) -> Optional[tuple[TradeOutcome, float, ExitReasonCode]]:
    """Pure settlement function — no Redis, fully deterministic and testable.

    Returns (outcome, net_pnl, exit_code) when the position should be closed,
    or None when the position should be held (within hold window).

    Exit priority:
        1. Invalidation breach (price_below / price_above) — structural stop
        2. Time horizon reached — close at current odds
        3. Time-in-trade stop — early out for losing trades (time >= time_in_trade_exit_sec AND pnl <= 0)
        4. Within hold window — return None (do not close)
        5. Default — close at current odds (only when past hold window)
    """
    # Gross P&L from odds movement
    if direction == "YES":
        gross_pnl = (current_mid - entry_odds) / entry_odds
    else:  # NO
        gross_pnl = (entry_odds - current_mid) / max(1.0 - entry_odds, 0.01)

    # Net P&L — deduct expected trading costs and gas
    cost_pct = expected_cost_bps / 10_000
    gas_pct = gas_usd / position_size if position_size > 0 else 0.0
    pnl_pct = gross_pnl - cost_pct - gas_pct

    time_in_trade = now_ts - entry_time

    def _outcome_by_pnl() -> tuple[TradeOutcome, ExitReasonCode]:
        if pnl_pct >= 0:
            return TradeOutcome.WIN, ExitReasonCode.FILLED_TP
        return TradeOutcome.LOSS, ExitReasonCode.FILLED_SL

    # 1. Invalidation (price breach) — fires before all time-based checks
    if price_below is not None and current_mid < price_below:
        return TradeOutcome.LOSS, pnl_pct, ExitReasonCode.INVALIDATION
    if price_above is not None and current_mid > price_above:
        return TradeOutcome.LOSS, pnl_pct, ExitReasonCode.INVALIDATION

    # 2. Full horizon reached
    if time_in_trade >= time_horizon_sec:
        outcome, code = _outcome_by_pnl()
        return outcome, pnl_pct, code

    # 3. Early time-stop on losing trades
    if time_in_trade >= time_in_trade_exit_sec and pnl_pct <= 0:
        return TradeOutcome.LOSS, pnl_pct, ExitReasonCode.TIME_STOP

    # 4. Hold window: within time_in_trade_exit_sec and time_horizon_sec, no invalidation
    #    — do not close; caller keeps position open
    if time_in_trade < time_horizon_sec and (time_in_trade < time_in_trade_exit_sec or pnl_pct > 0):
        return None

    # 5. Default — past hold window (e.g. at horizon with profit, or edge cases)
    outcome, code = _outcome_by_pnl()
    return outcome, pnl_pct, code


class PaperPositionTracker:
    """Redis-backed store for open paper positions."""

    def __init__(self, redis_ops: RedisOperations) -> None:
        self._redis = redis_ops

    def store(self, position: PaperPosition) -> None:
        key = paper_position(position.market_id)
        self._redis.hash_set(key, position.to_redis_hash())
        self._redis.set_ttl(key, position.time_horizon_sec * 2)

    def load(self, market_id: str) -> Optional[PaperPosition]:
        data = self._redis.hash_get(paper_position(market_id))
        if not data:
            return None
        try:
            return PaperPosition.from_redis_hash(data)
        except (KeyError, ValueError):
            return None

    def clear(self, market_id: str) -> None:
        self._redis.delete(paper_position(market_id))

    def has_open(self, market_id: str) -> bool:
        return self._redis.exists(paper_position(market_id))

    def clear_stale_positions(self, now: float, max_age_sec: int) -> int:
        """PR E: Remove paper:position:* and executor:last_trade:* older than max_age_sec.

        Paper positions: check entry_time from hash; delete if age > max_age_sec.
        Executor last-trade keys: no timestamp stored — delete all (clean slate on restart).
        Returns total number of keys deleted.
        """
        deleted = 0
        # 1. Scan paper:position:* — delete if entry_time is too old
        try:
            keys = self._redis.keys_scan("paper:position:*", count=200)
            for key in keys:
                try:
                    data = self._redis.hash_get(key)
                    if not data or "entry_time" not in data:
                        continue
                    entry_time = float(data["entry_time"])
                    age = now - entry_time
                    if age > max_age_sec:
                        self._redis.delete(key)
                        deleted += 1
                except (KeyError, ValueError, TypeError):
                    pass  # Skip malformed entries
        except Exception as e:
            logger.warning("[PaperPositionTracker] clear_stale_positions scan failed: %s", e)

        # 2. Scan executor:last_trade:* — delete all (no timestamp; clean slate on restart)
        try:
            keys = self._redis.keys_scan("executor:last_trade:*", count=200)
            for key in keys:
                self._redis.delete(key)
                deleted += 1
        except Exception as e:
            logger.warning("[PaperPositionTracker] clear_stale last_trade keys failed: %s", e)

        if deleted > 0:
            logger.info("[PaperPositionTracker] Startup cleanup removed %d stale keys", deleted)
        return deleted
