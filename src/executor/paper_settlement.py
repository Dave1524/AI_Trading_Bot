"""Per-cycle paper settlement orchestration — extracted from `_settle_open_positions`."""

from __future__ import annotations

import json
import logging
from typing import Callable, Optional

from contracts import ExitReasonCode, OrderIntent, TradeLog, TradeOutcome
from executor.paper_position_tracker import (
    PaperPosition,
    PaperPositionTracker,
    settle_paper_trade,
)
from executor.trade_log_writer import (
    build_trade_log,
    write_trade_log_to_redis,
    write_trade_log_to_sqlite,
)
from experiments.value_attribution import attribute_settlement
from redis_layer.keys import ta_calibration, trade_pending
from redis_layer.operations import RedisOperations

logger = logging.getLogger(__name__)

MidReader = Callable[[str], Optional[float]]
SlugReader = Callable[[str], Optional[str]]


class PaperSettlementService:
    """Settles open paper positions for one cycle.

    Mirrors today's inline body of `_settle_open_positions` with each concern as a
    named step. Returns the settled count from `settle_cycle()` so the caller can
    accumulate `_settled_this_cycle` without re-implementing per-position logic.
    """

    def __init__(
        self,
        *,
        redis_ops: RedisOperations,
        position_tracker: PaperPositionTracker,
        market_mid_reader: MidReader,
        market_slug_reader: SlugReader,
        ta_calibration_enabled: bool,
        ta_calibration_window: int,
        storage_db=None,
    ) -> None:
        self._redis_ops = redis_ops
        self._position_tracker = position_tracker
        self._market_mid_reader = market_mid_reader
        self._market_slug_reader = market_slug_reader
        self._ta_calibration_enabled = ta_calibration_enabled
        self._ta_calibration_window = max(1, int(ta_calibration_window))
        self._storage_db = storage_db

    def settle_cycle(self, now_ts: float, active_market_ids: list[str]) -> int:
        """Iterate active markets and settle any positions ready to close. Returns count."""
        settled = 0
        for market_id in active_market_ids:
            if self._try_settle_market(market_id, now_ts):
                settled += 1
        return settled

    def _try_settle_market(self, market_id: str, now_ts: float) -> bool:
        position = self._position_tracker.load(market_id)
        if position is None:
            return False
        current_mid = self._market_mid_reader(market_id)
        if current_mid is None:
            logger.warning(
                "[PaperSettlement] Cannot settle %s — market odds unavailable; "
                "will retry next cycle",
                market_id,
            )
            return False
        outcome_tuple = self._evaluate(position, current_mid, now_ts)
        if outcome_tuple is None:
            return False
        return self._close_position(market_id, position, current_mid, outcome_tuple, now_ts)

    def _evaluate(
        self, position: PaperPosition, current_mid: float, now_ts: float
    ) -> Optional[tuple[TradeOutcome, float, ExitReasonCode]]:
        return settle_paper_trade(
            entry_odds=position.entry_odds,
            direction=position.direction,
            current_mid=current_mid,
            entry_time=position.entry_time,
            now_ts=now_ts,
            price_below=position.price_below,
            price_above=position.price_above,
            time_in_trade_exit_sec=position.time_in_trade_exit_sec,
            time_horizon_sec=position.time_horizon_sec,
            expected_cost_bps=position.expected_cost_bps,
            gas_usd=position.gas_usd,
            position_size=position.size,
        )

    def _close_position(
        self,
        market_id: str,
        position: PaperPosition,
        current_mid: float,
        outcome_tuple: tuple[TradeOutcome, float, ExitReasonCode],
        now_ts: float,
    ) -> bool:
        outcome, net_pnl, exit_code = outcome_tuple
        self._warn_if_stale_odds(market_id, current_mid, position.entry_odds)
        log = self._build_log(market_id, position, outcome, net_pnl, exit_code, now_ts)
        if not self._write_redis_log(position.trade_id, log, market_id):
            return False
        self._attribute_llm_value(market_id, position, net_pnl, now_ts)
        self._delete_pending(market_id)
        self._update_calibration(market_id, position, outcome)
        self._write_hypothesis_outcome(market_id, position, outcome, net_pnl, now_ts)
        self._position_tracker.clear(market_id)
        logger.info(
            "[PaperSettlement] Paper settled %s outcome=%s pnl=%.4f exit=%s",
            market_id,
            outcome.value,
            net_pnl,
            exit_code.value,
        )
        self._write_sqlite_trade_log(position, log, market_id)
        return True

    def _warn_if_stale_odds(self, market_id: str, current_mid: float, entry_odds: float) -> None:
        if current_mid != entry_odds:
            return
        logger.warning(
            "[PaperSettlement] Stale odds detected for %s: settlement mid %.4f == entry %.4f "
            "(market price did not update during hold period)",
            market_id,
            current_mid,
            entry_odds,
        )

    def _build_log(
        self,
        market_id: str,
        position: PaperPosition,
        outcome: TradeOutcome,
        net_pnl: float,
        exit_code: ExitReasonCode,
        now_ts: float,
    ) -> TradeLog:
        market_slug = self._market_slug_reader(market_id)
        return build_trade_log(
            market_id=market_id,
            direction=position.direction,
            size=position.size,
            outcome=outcome,
            pnl_pct=net_pnl,
            timestamp_placed=position.entry_time,
            expected_cost_bps=position.expected_cost_bps,
            realized_cost_bps=position.expected_cost_bps,
            order_intent=OrderIntent(position.order_intent),
            filled=True,
            timestamp_fill=now_ts,
            setup_id=position.setup_id,
            exit_reason_code=exit_code,
            gas_usd=position.gas_usd,
            llm_usd=0.0,
            market_slug=market_slug,
        )

    def _write_redis_log(self, trade_id: str, log: TradeLog, market_id: str) -> bool:
        try:
            write_trade_log_to_redis(self._redis_ops, trade_id, log)
            return True
        except Exception as e:
            logger.error(
                "[PaperSettlement] Failed to write trade log (Redis) for %s: %s "
                "— retaining position",
                market_id,
                e,
            )
            return False

    def _delete_pending(self, market_id: str) -> None:
        try:
            self._redis_ops.delete(trade_pending(market_id))
        except Exception as e:
            logger.warning(
                "[PaperSettlement] Failed to delete trade:pending for %s: %s", market_id, e
            )

    def _update_calibration(
        self, market_id: str, position: PaperPosition, outcome: TradeOutcome
    ) -> None:
        cal_bucket = getattr(position, "calibration_bucket", None)
        if cal_bucket is None or not self._ta_calibration_enabled:
            return
        try:
            self._increment_calibration_bucket(market_id, int(cal_bucket), outcome)
        except Exception as e:
            logger.warning(
                "[PaperSettlement] Calibration bucket update failed for %s: %s", market_id, e
            )

    def _increment_calibration_bucket(
        self, market_id: str, cal_bucket: int, outcome: TradeOutcome
    ) -> None:
        cal_key = ta_calibration(market_id)
        total_field = f"bucket_{cal_bucket}_total"
        wins_field = f"bucket_{cal_bucket}_wins"
        old_total = int(self._redis_ops.hash_get_field(cal_key, total_field) or "0")
        old_wins = int(self._redis_ops.hash_get_field(cal_key, wins_field) or "0")
        new_total = old_total + 1
        new_wins = old_wins + (1 if outcome == TradeOutcome.WIN else 0)
        window = self._ta_calibration_window
        if new_total > window:
            ratio = window / new_total
            new_wins = round(new_wins * ratio)
            new_total = window
        self._redis_ops.hash_set(
            cal_key, {total_field: str(new_total), wins_field: str(new_wins)}
        )

    def _attribute_llm_value(
        self,
        market_id: str,
        position: PaperPosition,
        net_pnl: float,
        now_ts: float,
    ) -> None:
        """Story 227: attribute this trade's realized return to its LLM decision_id(s).

        Runs AFTER the Redis log write (idempotent: the close re-runs next cycle if
        that write fails) and is failure-isolated like ``_write_hypothesis_outcome`` —
        attribution must never abort settlement. ``net_pnl`` is the per-trade
        ``pnl_pct`` (the Sharpe return); ``net_pnl * size`` is forwarded only for
        optional USD framing and never enters the Sharpe math. Skipped when the
        position carries no decision_ids.
        """
        decision_ids = self._parse_decision_ids(position)
        if not decision_ids:
            return
        try:
            attribute_settlement(
                self._redis_ops,
                decision_ids=decision_ids,
                pnl_pct=net_pnl,
                realized_pnl_usd=net_pnl * position.size,
                ts=now_ts,
            )
        except Exception as e:
            logger.warning(
                "[PaperSettlement] LLM value attribution failed for %s: %s", market_id, e
            )

    @staticmethod
    def _parse_decision_ids(position: PaperPosition) -> list[str]:
        """Decode the position's decision_ids JSON array; empty list on missing/bad data."""
        raw = getattr(position, "decision_ids", None)
        if not raw:
            return []
        try:
            ids = json.loads(raw)
            return ids if isinstance(ids, list) else []
        except (json.JSONDecodeError, TypeError):
            return []

    def _write_hypothesis_outcome(
        self,
        market_id: str,
        position: PaperPosition,
        outcome: TradeOutcome,
        net_pnl: float,
        now_ts: float,
    ) -> None:
        if self._storage_db is None:
            return
        try:
            self._insert_hypothesis_outcome(market_id, position, outcome, net_pnl, now_ts)
        except Exception as e:
            logger.warning(
                "[PaperSettlement] hypothesis_outcomes write failed: %s", e
            )

    def _insert_hypothesis_outcome(
        self,
        market_id: str,
        position: PaperPosition,
        outcome: TradeOutcome,
        net_pnl: float,
        now_ts: float,
    ) -> None:
        hyp_ids = getattr(position, "hypothesis_ids", None) or "[]"
        pnl_usdc = net_pnl * position.size
        self._storage_db.execute(
            """INSERT INTO hypothesis_outcomes
               (ts, cycle_id, hypothesis_ids, market_id, outcome, pnl_usdc)
               VALUES (?,?,?,?,?,?)""",
            (
                int(now_ts * 1000),
                position.trade_id,
                hyp_ids,
                market_id,
                outcome.value,
                pnl_usdc,
            ),
        )
        self._storage_db.commit()

    def _write_sqlite_trade_log(
        self, position: PaperPosition, log: TradeLog, market_id: str
    ) -> None:
        if self._storage_db is None:
            return
        try:
            write_trade_log_to_sqlite(
                self._storage_db,
                position.trade_id,
                log,
                simulated=True,
                hypothesis_ids=getattr(position, "hypothesis_ids", None),
                narrative_bias=getattr(position, "narrative_bias", None),
                learner_weights_snapshot=getattr(position, "learner_weights_snapshot", None),
            )
        except Exception as e:
            logger.error(
                "[PaperSettlement] Failed to write trade log (SQLite) for %s: %s",
                market_id,
                e,
            )
