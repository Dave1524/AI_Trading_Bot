"""Storage persistence layer — SQLite alongside Redis."""

from .database import DatabaseManager
from .trade_repo import (
    insert_trade,
    get_trades_since,
    get_win_rate,
    get_performance_by_hour,
    get_performance_by_regime,
    get_performance_by_setup,
    get_trade_count,
    get_trades_by_market,
    get_trades_by_setup_summary,
    get_trades_by_setup,
    get_trades_by_exit_reason,
    get_trades_filtered,
)
from .pattern_repo import (
    insert_pattern,
    find_similar_patterns,
    get_setup_success_rates,
)
from .strategist_repo import (
    insert_strategist_decision,
    get_recent_decisions,
    insert_parameter_snapshot,
    get_parameter_history,
    insert_regime_history,
    get_recent_regimes,
)
from .migration import migrate_redis_trades_to_sqlite

__all__ = [
    "DatabaseManager",
    "insert_trade",
    "get_trades_since",
    "get_win_rate",
    "get_performance_by_hour",
    "get_performance_by_regime",
    "get_performance_by_setup",
    "get_trade_count",
    "get_trades_by_market",
    "get_trades_by_setup_summary",
    "get_trades_by_setup",
    "get_trades_by_exit_reason",
    "get_trades_filtered",
    "insert_pattern",
    "find_similar_patterns",
    "get_setup_success_rates",
    "insert_strategist_decision",
    "get_recent_decisions",
    "insert_parameter_snapshot",
    "get_parameter_history",
    "insert_regime_history",
    "get_recent_regimes",
    "migrate_redis_trades_to_sqlite",
]
