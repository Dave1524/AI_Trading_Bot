"""SPEC-004: Trader/Executor — signal fusion, consumption rule, slippage, trade log, CLOB adapter."""

from executor.fusion import fuse_signal, FusedSignal
from executor.consumption_rule import passes_consumption_rule
from executor.slippage_check import slippage_reject
from executor.trade_log_writer import build_trade_log, write_trade_log_to_redis
from executor.clob_adapter import (
    ClobAdapter,
    PlaceResult,
    PaperClobAdapter,
    MockClobAdapter,
)
from executor.paper_position_tracker import (
    PaperPosition,
    PaperPositionTracker,
    settle_paper_trade,
)

__all__ = [
    "fuse_signal",
    "FusedSignal",
    "passes_consumption_rule",
    "slippage_reject",
    "build_trade_log",
    "write_trade_log_to_redis",
    "ClobAdapter",
    "PlaceResult",
    "PaperClobAdapter",
    "MockClobAdapter",
    "PaperPosition",
    "PaperPositionTracker",
    "settle_paper_trade",
]
