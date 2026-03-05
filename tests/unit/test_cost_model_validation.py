"""Unit tests for slippage calibration warnings (PR-M)."""

import time

from contracts import OrderIntent, TradeLog, TradeOutcome
from edge_model.slippage_validation import validate_slippage_assumptions


def _trade(realized_cost_bps: float) -> TradeLog:
    ts = time.time()
    return TradeLog(
        market_id="m1",
        direction="YES",
        size=10.0,
        outcome=TradeOutcome.WIN,
        pnl_pct=0.01,
        timestamp_placed=ts,
        expected_cost_bps=10.0,
        realized_cost_bps=realized_cost_bps,
        order_intent=OrderIntent.MAKER_LIMIT,
        filled=True,
        timestamp_fill=ts + 1,
    )


def test_warning_when_deviation_exceeds_tolerance(default_config, caplog):
    caplog.clear()
    report = validate_slippage_assumptions([_trade(25.0)], default_config)
    assert report.warning_flag is True
    assert report.deviation_pct > default_config.learning.cost_model_slippage_tolerance_pct
    assert "slippage_calibration_warning" in caplog.text


def test_no_warning_when_deviation_within_tolerance(default_config, caplog):
    caplog.clear()
    report = validate_slippage_assumptions([_trade(11.0)], default_config)
    assert report.warning_flag is False
    assert "slippage_calibration_warning" not in caplog.text


def test_empty_trade_logs_returns_no_warning(default_config):
    report = validate_slippage_assumptions([], default_config)
    assert report.sample_count == 0
    assert report.warning_flag is False


def test_report_is_paper_mode(default_config):
    report = validate_slippage_assumptions([_trade(10.0)], default_config)
    assert report.paper_mode is True
