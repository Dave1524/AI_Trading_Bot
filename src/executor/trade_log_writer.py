"""Build TradeLog and write to Redis (trade:log:{trade_id})."""

from contracts import TradeLog, OrderIntent, TradeOutcome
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
) -> TradeLog:
    """Build a TradeLog instance with all SPEC-000 §5.1 fields."""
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
    )


def write_trade_log_to_redis(redis_ops: RedisOperations, trade_id: str, log: TradeLog) -> None:
    """Write TradeLog to Redis at trade:log:{trade_id}."""
    key = trade_log_key(trade_id)
    redis_ops.hash_set(key, log.to_redis_hash())
