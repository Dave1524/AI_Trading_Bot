"""Cost model slippage assumption validation."""

from dataclasses import dataclass
import logging
from typing import Any

from contracts import TradeLog

logger = logging.getLogger(__name__)


@dataclass
class CalibrationReport:
    assumed_slippage_bps: float
    realized_slippage_mean_bps: float
    deviation_pct: float
    sample_count: int
    warning_flag: bool
    paper_mode: bool = True


def validate_slippage_assumptions(
    trade_logs: list[TradeLog],
    config: Any,
) -> CalibrationReport:
    """Compare assumed slippage proxy vs observed realized cost."""
    tolerance_pct = float(
        getattr(config.learning, "cost_model_slippage_tolerance_pct", 20.0)
    )
    assumed_bps = float(getattr(config.cost_model, "fee_bps_taker", 10.0))

    filled = [t for t in trade_logs if getattr(t, "filled", False)]
    if not filled:
        return CalibrationReport(
            assumed_slippage_bps=assumed_bps,
            realized_slippage_mean_bps=0.0,
            deviation_pct=0.0,
            sample_count=0,
            warning_flag=False,
        )

    realized_mean = sum(float(t.realized_cost_bps) for t in filled) / len(filled)
    deviation_pct = (
        abs(realized_mean - assumed_bps) / assumed_bps * 100.0 if assumed_bps > 0 else 0.0
    )
    warning_flag = deviation_pct > tolerance_pct
    if warning_flag:
        logger.warning(
            "event=slippage_calibration_warning assumed_bps=%.2f realized_mean_bps=%.2f deviation_pct=%.1f tolerance_pct=%.1f paper_mode=true",
            assumed_bps,
            realized_mean,
            deviation_pct,
            tolerance_pct,
        )

    return CalibrationReport(
        assumed_slippage_bps=assumed_bps,
        realized_slippage_mean_bps=realized_mean,
        deviation_pct=deviation_pct,
        sample_count=len(filled),
        warning_flag=warning_flag,
    )
