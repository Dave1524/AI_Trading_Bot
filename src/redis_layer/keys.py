"""Redis key templates and registry for PolyScalper AI.

All agents MUST use these functions to construct keys — never build keys manually.
"""


def market_odds(market_id: str) -> str:
    return f"market:{market_id}:odds"


def market_liquidity(market_id: str) -> str:
    return f"market:{market_id}:liquidity"


def price_feed(symbol: str, interval: str) -> str:
    return f"price:{symbol}:{interval}"


def signal_ta(market_id: str) -> str:
    return f"signal:ta:{market_id}"


def signal_narrative(market_id: str) -> str:
    return f"signal:narrative:{market_id}"


def risk_portfolio() -> str:
    return "risk:portfolio"


def trade_log(trade_id: str) -> str:
    return f"trade:log:{trade_id}"


def learner_weights_current() -> str:
    return "learner:weights:current"


def learner_weights_history() -> str:
    return "learner:weights:history"


def learner_baseline() -> str:
    return "learner:baseline"


def learner_health() -> str:
    return "learner:health"


def system_health(agent_name: str) -> str:
    return f"system:health:{agent_name}"


def system_data_stale() -> str:
    """Key for data staleness flag: '0' = fresh, '1' = stale (trading halted)."""
    return "system:data_stale"


# Registry: pattern -> Redis type (for documentation and validation)
KEY_REGISTRY: dict[str, str] = {
    "system:data_stale": "string",
    "market:{id}:odds": "hash",
    "market:{id}:liquidity": "string",
    "price:{symbol}:{interval}": "sorted_set",
    "signal:ta:{market_id}": "hash",
    "signal:narrative:{market_id}": "hash",
    "risk:portfolio": "hash",
    "trade:log:{trade_id}": "hash",
    "learner:weights:current": "hash",
    "learner:weights:history": "list",
    "learner:baseline": "hash",
    "learner:health": "hash",
    "system:health:{agent}": "string",
}
