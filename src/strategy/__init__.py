"""HL strategy package: baseline trading strategies + shared regime filter.

Public API:
  Signal            — trading signal dataclass
  BaseStrategy      — abstract base class for all strategies
  publish_signal()  — publish Signal to Redis Stream hl:signals:{symbol}
  RegimeFilter      — shared market-regime gate (trend / range / volatility lockout)
  TrendContinuationStrategy
  MeanReversionStrategy
  BreakoutStrategy
"""

from strategy.base import BaseStrategy, Signal, publish_signal
from strategy.regimes import RegimeFilter
from strategy.trend import TrendContinuationStrategy
from strategy.mean_reversion import MeanReversionStrategy
from strategy.breakout import BreakoutStrategy

__all__ = [
    "Signal",
    "BaseStrategy",
    "publish_signal",
    "RegimeFilter",
    "TrendContinuationStrategy",
    "MeanReversionStrategy",
    "BreakoutStrategy",
]
