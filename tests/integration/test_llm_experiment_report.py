"""End-to-end integration test for the LLM experiment report (Story 227).

Proves the whole data flow: per-call arm records on the ``system:metrics:llm_calls``
stream join the per-decision raw-return samples on
``system:metrics:llm_returns:{feature}`` via a byte-equal ``decision_id`` derived
from ``narrative:{market_id}:{ts_ms}``, the report windows by time, partitions by
arm over the RAW return series, and produces a directional recommendation.

Marked ``integration`` (NOT ``slow``) so it runs under ``make test``. Runs entirely
on the fakeredis-backed ``redis_ops`` fixture from tests/conftest.py — no network.
"""

import math
import os
import sys

import pytest

from experiments.llm_call_log import record_llm_call
from experiments.value_attribution import attribute_settlement
from experiments.report import build_experiment_report, render_report

# Repo root on sys.path so we can import the CLI script (mirrors
# tests/integration/test_agent_logging_setup.py's scripts.* import pattern).
_REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

# The CLI's window parser is exercised here so the report's window comes through
# the same path the operator command uses.
from scripts.llm_experiment_report import _parse_window


@pytest.mark.integration
def test_report_end_to_end_known_good_on_vs_bad_off(redis_ops):
    """Seed a KNOWN-good ON arm and a KNOWN-bad OFF arm, plus one stale ON call.

    Asserts the join populated both arms, the stale sample is windowed out, the
    per-arm partition is directional (ON Sharpe > OFF Sharpe over raw returns),
    and the recommendation names ON as the winner.
    """
    now = 1_700_000_000.0
    feature = "narrative"
    recent_ts = now - 3600.0  # 1h ago — comfortably inside a 7d window

    # --- KNOWN-good ON arm: 50 decisions, positive returns -------------------
    for i in range(50):
        ts_ms = int(recent_ts * 1000) + i  # unique per decision
        decision_id = f"{feature}:on_market_{i}:{ts_ms}"
        # record the call FIRST so attribute_settlement can recover the arm.
        record_llm_call(
            redis_ops,
            feature=feature,
            cost_usd=0.001,
            decision_id=decision_id,
            arm="on",
            ts=recent_ts,
        )
        attribute_settlement(
            redis_ops,
            decision_ids=[decision_id],
            pnl_pct=0.04 + i * 0.0005,  # all positive
            cost_usd=0.001,
            realized_pnl_usd=(0.04 + i * 0.0005) * 100.0,
            ts=recent_ts,
        )

    # --- KNOWN-bad OFF arm: 50 decisions, negative returns -------------------
    for i in range(50):
        ts_ms = int(recent_ts * 1000) + 100_000 + i  # disjoint id space
        decision_id = f"{feature}:off_market_{i}:{ts_ms}"
        record_llm_call(
            redis_ops,
            feature=feature,
            cost_usd=0.002,
            decision_id=decision_id,
            arm="off",
            ts=recent_ts,
        )
        attribute_settlement(
            redis_ops,
            decision_ids=[decision_id],
            pnl_pct=-0.04 - i * 0.0005,  # all negative
            cost_usd=0.002,
            realized_pnl_usd=(-0.04 - i * 0.0005) * 100.0,
            ts=recent_ts,
        )

    # --- ONE stale ON call+sample at now - 30d (outside a 7d window) ---------
    stale_ts = now - 30 * 24 * 3600.0
    stale_ms = int(stale_ts * 1000)
    stale_id = f"{feature}:stale_market:{stale_ms}"
    record_llm_call(
        redis_ops,
        feature=feature,
        cost_usd=0.001,
        decision_id=stale_id,
        arm="on",
        ts=stale_ts,
    )
    attribute_settlement(
        redis_ops,
        decision_ids=[stale_id],
        pnl_pct=0.99,  # huge — would skew Sharpe if it leaked through
        cost_usd=0.001,
        ts=stale_ts,
    )

    # --- build the report through the CLI's window parser --------------------
    window_sec = _parse_window("7d")
    assert window_sec == 7 * 24 * 3600

    report = build_experiment_report(
        redis_ops, feature=feature, window_sec=window_sec, now=now
    )

    # join populated BOTH arms (guards the silently-empty-join failure mode)
    assert report.n_on > 0
    assert report.n_off > 0
    # the stale decision is excluded -> windowing works
    assert report.n_on + report.n_off == 100
    # per-arm partition over the RAW returns is directional
    assert report.sharpe_on > report.sharpe_off
    # recommendation names ON as the winner
    rec = report.recommendation.lower()
    assert "narrative on wins" in rec
    # all reported statistics are finite
    assert math.isfinite(report.sharpe_on)
    assert math.isfinite(report.sharpe_off)
    assert math.isfinite(report.p_value)

    # the rendered CLI output is a non-empty, feature-labelled string
    rendered = render_report(report)
    assert isinstance(rendered, str)
    assert "narrative" in rendered.lower()
