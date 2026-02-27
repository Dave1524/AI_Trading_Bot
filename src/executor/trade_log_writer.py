"""Build TradeLog and write to Redis (trade:log:{trade_id}). STRAT-005 FR-08: setup_id, exit_reason_code, gas_usd, llm_usd."""

from contracts import TradeLog, OrderIntent, TradeOutcome, ExitReasonCode
from redis_layer.keys import trade_log as trade_log_key
from redis_layer.operations import RedisOperations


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
    )


def write_trade_log_to_redis(redis_ops: RedisOperations, trade_id: str, log: TradeLog) -> None:
    """Write TradeLog to Redis at trade:log:{trade_id}."""
    key = trade_log_key(trade_id)
    redis_ops.hash_set(key, log.to_redis_hash())


def write_trade_log_to_sqlite(db, trade_id: str, log: TradeLog, **kwargs) -> None:
    """Write TradeLog to SQLite. Failure must not block trading."""
    try:
        from storage.trade_repo import insert_trade
        insert_trade(db, trade_id, log, **kwargs)
    except Exception:
        pass
