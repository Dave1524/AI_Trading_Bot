"""Unit tests for settlement -> value attribution math (Story 227).

Sharpe definition is the repo's: ddof=0, rf=0, no annualization, computed over
the per-trade pnl_pct return series (mirrors src/backtest/reports.py:34, but
re-implemented here to respect the HL/Polymarket track boundary).
"""

import math
from unittest.mock import MagicMock

from redis_layer.keys import (
    system_metrics_llm_calls,
    system_metrics_llm_returns,
    system_metrics_llm_value_per_dollar,
)
from experiments.value_attribution import (
    attribute_settlement,
    compute_value_per_dollar,
    rolling_sharpe,
)
from experiments.llm_call_log import record_llm_call


def _expected_sharpe(returns: list[float]) -> float:
    n = len(returns)
    mean = sum(returns) / n
    var = sum((r - mean) ** 2 for r in returns) / n  # ddof=0
    std = math.sqrt(var)
    return 0.0 if std == 0.0 else mean / std * math.sqrt(n)


class TestRollingSharpe:
    def test_matches_hand_computed(self):
        returns = [0.02, -0.01, 0.03, 0.005, -0.02]
        assert rolling_sharpe(returns) == _expected_sharpe(returns)

    def test_zero_std_is_zero(self):
        assert rolling_sharpe([0.01, 0.01, 0.01]) == 0.0

    def test_empty_is_zero(self):
        assert rolling_sharpe([]) == 0.0


class TestComputeValuePerDollar:
    def test_sharpe_over_total_cost(self):
        returns = [0.02, -0.01, 0.03]
        costs = [0.001, 0.001, 0.002]
        expected = _expected_sharpe(returns) / sum(costs)
        assert compute_value_per_dollar(returns, costs) == expected

    def test_zero_cost_guard_does_not_divide_by_zero(self):
        returns = [0.02, -0.01, 0.03]
        # With zero total cost, the 1e-9 guard keeps it finite (large but not inf).
        value = compute_value_per_dollar(returns, [0.0, 0.0, 0.0])
        assert math.isfinite(value)


class TestAttributeSettlement:
    def test_writes_raw_sample_and_vpd_snapshot(self, redis_ops):
        decision_id = "narrative:m1:1717000000000"
        record_llm_call(
            redis_ops,
            feature="narrative",
            cost_usd=0.001,
            decision_id=decision_id,
            arm="on",
            ts=1717000000.0,
        )

        attribute_settlement(
            redis_ops,
            decision_ids=[decision_id],
            pnl_pct=0.02,
            cost_usd=0.001,
            ts=1717000001.0,
        )

        # Raw-returns store: member='{decision_id}|{pnl_pct}|{cost_usd}|{arm}', score=ts
        raw = redis_ops.sorted_set_rev_range_by_rank(
            system_metrics_llm_returns("narrative"), 0, -1, withscores=True
        )
        assert len(raw) == 1
        member, score = raw[0]
        parts = member.split("|")
        assert parts[0] == decision_id
        assert float(parts[1]) == 0.02
        assert float(parts[2]) == 0.001
        assert parts[3] == "on"
        assert score == 1717000001.0

        # Value-per-dollar snapshot: member='{decision_id}|{vpd}', score=ts
        vpd = redis_ops.sorted_set_rev_range_by_rank(
            system_metrics_llm_value_per_dollar("narrative"), 0, -1, withscores=True
        )
        assert len(vpd) == 1
        vmember, vscore = vpd[0]
        vparts = vmember.split("|")
        assert vparts[0] == decision_id
        assert math.isfinite(float(vparts[1]))
        assert vscore == 1717000001.0

    def test_arm_defaults_to_control_when_call_record_absent(self, redis_ops):
        attribute_settlement(
            redis_ops,
            decision_ids=["narrative:mX:0"],
            pnl_pct=0.01,
            cost_usd=0.001,
            ts=10.0,
        )
        raw = redis_ops.sorted_set_rev_range_by_rank(
            system_metrics_llm_returns("narrative"), 0, -1, withscores=True
        )
        assert len(raw) == 1
        member, _ = raw[0]
        assert member.split("|")[3] == "control"

    def test_two_settlements_recompute_over_both_samples(self, redis_ops):
        ids = ["narrative:m1:1000", "narrative:m2:2000"]
        for did, arm in zip(ids, ("on", "off")):
            record_llm_call(
                redis_ops,
                feature="narrative",
                cost_usd=0.001,
                decision_id=did,
                arm=arm,
                ts=1.0,
            )

        attribute_settlement(
            redis_ops, decision_ids=[ids[0]], pnl_pct=0.02, cost_usd=0.001, ts=10.0
        )
        attribute_settlement(
            redis_ops, decision_ids=[ids[1]], pnl_pct=-0.01, cost_usd=0.002, ts=20.0
        )

        # Two raw samples persisted.
        raw = redis_ops.sorted_set_rev_range_by_rank(
            system_metrics_llm_returns("narrative"), 0, -1, withscores=True
        )
        assert len(raw) == 2

        # The latest vpd snapshot reflects BOTH returns recomputed together.
        vpd = redis_ops.sorted_set_rev_range_by_rank(
            system_metrics_llm_value_per_dollar("narrative"), 0, -1, withscores=True
        )
        # newest first (score=20 ahead of score=10)
        latest_member, latest_score = vpd[0]
        assert latest_score == 20.0
        recomputed = float(latest_member.split("|")[1])
        expected = compute_value_per_dollar([0.02, -0.01], [0.001, 0.002])
        assert math.isclose(recomputed, expected, rel_tol=1e-6, abs_tol=1e-9)

    def test_redis_failure_is_swallowed(self):
        broken = MagicMock()
        broken.sorted_set_add.side_effect = RuntimeError("redis down")
        broken.stream_range.return_value = []
        # Must not raise — attribution is best-effort on the settlement path.
        attribute_settlement(
            broken,
            decision_ids=["narrative:m1:0"],
            pnl_pct=0.02,
            cost_usd=0.001,
            ts=1.0,
        )

    def test_empty_decision_ids_is_noop(self, redis_ops):
        attribute_settlement(redis_ops, decision_ids=[], pnl_pct=0.02, ts=1.0)
        raw = redis_ops.sorted_set_rev_range_by_rank(
            system_metrics_llm_returns("narrative"), 0, -1, withscores=True
        )
        assert raw == []


class TestNarrativeDecisionIdCorrelation:
    """The byte-equal correlation guard (Story 227 Step 3): the executor-derived id
    (narrative_decision_id helper) MUST equal the agent-minted id
    (analyze_sentiment) for the same signal.timestamp — else every report join is
    silently empty."""

    def _config(self):
        from config.schema import NarrativeAgentConfig

        return NarrativeAgentConfig(
            loop_interval_sec=30,
            max_analysis_latency_ms=5000,
            default_fusion_weight=0.0,
            sentiment_max_tokens=150,
            sentiment_temperature=0.3,
            signal_ttl_sec=90,
            enabled=True,
        )

    def test_helper_returns_none_for_none_signal(self):
        from executor.market_context_reader import narrative_decision_id

        assert narrative_decision_id("m1", None) is None

    def test_helper_derives_id_from_signal_timestamp(self):
        from contracts.narrative_signal import NarrativeSignal, BIAS_YES
        from executor.market_context_reader import narrative_decision_id

        sig = NarrativeSignal(
            market_id="m1",
            bias=BIAS_YES,
            confidence=0.7,
            timestamp=1717000000.123,
            source="llm",
            from_fallback=False,
            summary="",
        )
        assert narrative_decision_id("m1", sig) == f"narrative:m1:{int(1717000000.123 * 1000)}"

    def test_minted_id_is_byte_equal_to_derived_id(self):
        from unittest.mock import MagicMock

        from narrative.sentiment import analyze_sentiment
        from executor.market_context_reader import narrative_decision_id

        wrapper = MagicMock()
        wrapper.complete.return_value = ("BIAS:YES CONFIDENCE:0.72", 0.0001, False)

        sig = analyze_sentiment("m1", {}, wrapper, self._config())
        minted = wrapper.complete.call_args.kwargs["decision_id"]
        derived = narrative_decision_id("m1", sig)
        assert minted == derived
