"""Unit tests for the experiment report builder + stats (Story 227).

p-value is a hand-rolled Welch t-stat + math.erf normal-approx (scipy is NOT a
dependency). build_experiment_report joins the windowed llm_calls arm map to the
per-feature raw-returns store and partitions by arm.
"""

from experiments.llm_call_log import record_llm_call
from experiments.value_attribution import attribute_settlement
from experiments.report import (
    ExperimentReport,
    build_experiment_report,
    render_report,
    welch_p_value,
)


class TestWelchPValue:
    def test_clearly_different_samples_small_p(self):
        a = [0.05, 0.06, 0.055, 0.052, 0.058, 0.061]
        b = [-0.05, -0.06, -0.055, -0.052, -0.058, -0.061]
        p = welch_p_value(a, b)
        assert 0.0 <= p < 0.05

    def test_identical_samples_p_near_one(self):
        a = [0.01, 0.02, 0.03, 0.015]
        b = [0.01, 0.02, 0.03, 0.015]
        p = welch_p_value(a, b)
        assert p > 0.99

    def test_too_few_samples_returns_one(self):
        assert welch_p_value([0.01], [0.02, 0.03]) == 1.0
        assert welch_p_value([], [0.02, 0.03]) == 1.0
        assert welch_p_value([0.01, 0.02], [0.03]) == 1.0


class TestBuildExperimentReport:
    def _seed(self, redis_ops, now: float):
        """Seed 4 ON (positive) and 4 OFF (negative) settled decisions in-window."""
        ts = now - 100.0
        for i in range(4):
            did = f"narrative:on{i}:0"
            record_llm_call(
                redis_ops, feature="narrative", cost_usd=0.001,
                decision_id=did, arm="on", ts=ts,
            )
            attribute_settlement(
                redis_ops, decision_ids=[did], pnl_pct=0.05 + i * 0.001,
                cost_usd=0.001, ts=ts,
            )
        for i in range(4):
            did = f"narrative:off{i}:0"
            record_llm_call(
                redis_ops, feature="narrative", cost_usd=0.002,
                decision_id=did, arm="off", ts=ts,
            )
            attribute_settlement(
                redis_ops, decision_ids=[did], pnl_pct=-0.05 - i * 0.001,
                cost_usd=0.002, ts=ts,
            )

    def test_partitions_both_arms_and_produces_sane_numbers(self, redis_ops):
        now = 1_000_000.0
        self._seed(redis_ops, now)

        report = build_experiment_report(
            redis_ops, feature="narrative", window_sec=7 * 24 * 3600, now=now
        )

        assert isinstance(report, ExperimentReport)
        assert report.feature == "narrative"
        assert report.n_on == 4
        assert report.n_off == 4
        # ON arm is positive returns, OFF arm negative -> ON Sharpe higher.
        assert report.sharpe_on > report.sharpe_off
        assert report.cost_on_usd > 0.0
        assert report.cost_off_usd > 0.0
        assert 0.0 <= report.p_value <= 1.0
        assert "narrative" in report.recommendation.lower()
        # rendered output is a non-empty multi-line string
        rendered = render_report(report)
        assert isinstance(rendered, str)
        assert "narrative" in rendered.lower()

    def test_out_of_window_calls_are_dropped(self, redis_ops):
        now = 1_000_000.0
        self._seed(redis_ops, now)
        # A stale ON decision well outside a 7d window.
        stale_id = "narrative:stale:0"
        stale_ts = now - 30 * 24 * 3600
        record_llm_call(
            redis_ops, feature="narrative", cost_usd=0.001,
            decision_id=stale_id, arm="on", ts=stale_ts,
        )
        attribute_settlement(
            redis_ops, decision_ids=[stale_id], pnl_pct=0.99,
            cost_usd=0.001, ts=stale_ts,
        )

        report = build_experiment_report(
            redis_ops, feature="narrative", window_sec=7 * 24 * 3600, now=now
        )
        # stale sample excluded by the time window
        assert report.n_on == 4

    def test_insufficient_data_recommendation(self, redis_ops):
        now = 1_000_000.0
        did = "narrative:lonely:0"
        record_llm_call(
            redis_ops, feature="narrative", cost_usd=0.001,
            decision_id=did, arm="on", ts=now - 10,
        )
        attribute_settlement(
            redis_ops, decision_ids=[did], pnl_pct=0.05, cost_usd=0.001, ts=now - 10,
        )
        report = build_experiment_report(
            redis_ops, feature="narrative", window_sec=7 * 24 * 3600, now=now
        )
        assert report.n_on == 1
        assert report.n_off == 0
        assert "insufficient" in report.recommendation.lower()
