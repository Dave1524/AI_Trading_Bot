"""Build TradeLog and write to Redis (trade:log:{trade_id}). STRAT-005 FR-08: setup_id, exit_reason_code, gas_usd, llm_usd."""

from __future__ import annotations

import logging

from contracts import TradeLog, OrderIntent, TradeOutcome, ExitReasonCode
from redis_layer.keys import trade_log as trade_log_key
from redis_layer.operations import RedisOperations

logger = logging.getLogger(__name__)


def build_trade_log(
    market_id: str,
    direction: str,
    size: float,
    outcome: TradeOutcome,
    pnl_pct: float,
    timestamp_placed: float,
    expected_cost_bps: float,
    realized_cost_bps: float,
    order_intent: OrderIntent,
    filled: bool,
    timestamp_fill: float | None = None,
    setup_id: str = "unknown",
    exit_reason_code: ExitReasonCode = ExitReasonCode.MANUAL,
    gas_usd: float = 0.0,
    llm_usd: float = 0.0,
    market_slug: str | None = None,
) -> TradeLog:
    """Build a TradeLog instance with all SPEC-000 §5.1 and STRAT-005 FR-08 fields."""
    return TradeLog(
        market_id=market_id,
        direction=direction,
        size=size,
        outcome=outcome,
        pnl_pct=pnl_pct,
        timestamp_placed=timestamp_placed,
        expected_cost_bps=expected_cost_bps,
        realized_cost_bps=realized_cost_bps,
        order_intent=order_intent,
        filled=filled,
        timestamp_fill=timestamp_fill,
        setup_id=setup_id,
        exit_reason_code=exit_reason_code,
        gas_usd=gas_usd,
        llm_usd=llm_usd,
        market_slug=market_slug,
    )


def write_trade_log_to_redis(redis_ops: RedisOperations, trade_id: str, log: TradeLog) -> None:
    """Write TradeLog to Redis at trade:log:{trade_id}."""
    key = trade_log_key(trade_id)
    redis_ops.hash_set(key, log.to_redis_hash())


def write_trade_log_to_sqlite(
    db,
    trade_id: str,
    log: TradeLog,
    btc_price_entry: float | None = None,
    btc_price_exit: float | None = None,
    volatility_regime: str | None = None,
    atr_pct: float | None = None,
    simulated: bool = True,
    hypothesis_ids: str | None = None,
    narrative_bias: float | None = None,
    learner_weights_snapshot: str | None = None,
) -> None:
    """Write TradeLog to SQLite. Failure must not block trading."""
    try:
        from storage.trade_repo import insert_trade
        insert_trade(
            db, trade_id, log,
            btc_price_entry=btc_price_entry,
            btc_price_exit=btc_price_exit,
            volatility_regime=volatility_regime,
            atr_pct=atr_pct,
            simulated=simulated,
            hypothesis_ids=hypothesis_ids,
            narrative_bias=narrative_bias,
            learner_weights_snapshot=learner_weights_snapshot,
        )
    except Exception as e:
        logger.error("SQLite trade write failed (non-blocking): %s", e)
