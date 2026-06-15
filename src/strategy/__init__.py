"""HL strategy package: baseline trading strategies + shared regime filter.

Public API:
  Signal            — trading signal (trade-intent) dataclass
  BaseStrategy      — abstract base class for all strategies
  publish_signal()  — publish Signal to Redis Stream hl:signals:{symbol}
  RegimeFilter      — shared market-regime gate (trend / range / volatility lockout)
  TrendContinuationStrategy
  MeanReversionStrategy
  BreakoutStrategy

M1 contract spine (the plugin seam):
  StrategyMeta      — a strategy's data-only declaration (regimes/venues/symbols,
                      capital_pct ceiling, family tag, management-profile key)
  register / get / get_meta / list_registered / build_enabled / effective_capital_pct
                    — the strategy registry
  Condition / ConditionOp / consecutive_in_direction / evaluate_all
                    — the declarative price-action condition vocabulary

NOTE: importing this package does NOT register any plugin. Plugin discovery is an
explicit ``import strategy.plugins`` (registration as an import side effect) — see
``strategy/plugins/__init__.py``. Keeping the two separate means importing the
contract never has the side effect of mutating the registry.
"""

from strategy.base import BaseStrategy, Signal, publish_signal
from strategy.breakout import BreakoutStrategy
from strategy.conditions import (
    Condition,
    ConditionOp,
    consecutive_in_direction,
    evaluate_all,
)
from strategy.mean_reversion import MeanReversionStrategy
from strategy.meta import ALL_SYMBOLS, StrategyMeta
from strategy.regimes import RegimeFilter
from strategy.registry import (
    StrategyNotRegisteredError,
    build_enabled,
    effective_capital_pct,
    get,
    get_meta,
    list_registered,
    register,
)
from strategy.trend import TrendContinuationStrategy

__all__ = [
    "Signal",
    "BaseStrategy",
    "publish_signal",
    "RegimeFilter",
    "TrendContinuationStrategy",
    "MeanReversionStrategy",
    "BreakoutStrategy",
    # M1 contract spine
    "StrategyMeta",
    "ALL_SYMBOLS",
    "register",
    "get",
    "get_meta",
    "list_registered",
    "build_enabled",
    "effective_capital_pct",
    "StrategyNotRegisteredError",
    "Condition",
    "ConditionOp",
    "consecutive_in_direction",
    "evaluate_all",
]
