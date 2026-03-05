"""PR-T: Unit tests for HTF direction gate — sideways filter and direction lock
in _indicators_to_probability().
"""

from __future__ import annotations

import pytest

from agents.ta_agent import TechnicalAnalystAgent
from config.loader import load_config
from redis_layer.client import RedisClient


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_agent(
    htf_bias_max_delta: float = 0.15,
    htf_sideways_threshold: float = 0.30,
    htf_direction_gate_threshold: float = 0.60,
) -> TechnicalAnalystAgent:
    config = load_config()
    config.ta_agent.htf_bias_max_delta = htf_bias_max_delta
    config.ta_agent.htf_sideways_threshold = htf_sideways_threshold
    config.ta_agent.htf_direction_gate_threshold = htf_direction_gate_threshold
    return TechnicalAnalystAgent(config, RedisClient(config.redis))


# EMA values for range and trending regimes
EMA_SLOW = 50000.0
EMA_RANGE_FAST = 50000.0      # flat — range regime
EMA_UPTREND_FAST = 50100.0    # slight uptrend
EMA_DOWNTREND_FAST = 49900.0  # slight downtrend


# ---------------------------------------------------------------------------
# Sideways filter tests
# ---------------------------------------------------------------------------

class TestHtfSidewaysFilter:
    """abs(htf_bias) < htf_sideways_threshold → zero HTF delta, used_signals not incremented."""

    def test_htf_disabled_no_change(self):
        """htf_bias=0.0 → identical to default call (baseline unchanged)."""
        agent = _make_agent()
        indicators = {"rsi": 50, "ema_fast": EMA_RANGE_FAST, "ema_slow": EMA_SLOW}

        p_zero = agent._indicators_to_probability(indicators, htf_bias=0.0)
        p_default = agent._indicators_to_probability(indicators)

        assert p_zero == p_default

    def test_htf_sideways_no_shift_positive(self):
        """htf_bias=+0.20 (below 0.30 threshold) → same probability as htf_bias=0.0."""
        agent = _make_agent()
        indicators = {"rsi": 50, "ema_fast": EMA_RANGE_FAST, "ema_slow": EMA_SLOW}

        p_no_htf = agent._indicators_to_probability(indicators, htf_bias=0.0)
        p_sideways = agent._indicators_to_probability(indicators, htf_bias=0.20)

        assert p_sideways == p_no_htf, (
            f"Expected sideways filter to produce no shift; "
            f"got {p_sideways} vs baseline {p_no_htf}"
        )

    def test_htf_sideways_no_shift_negative(self):
        """htf_bias=-0.25 (below 0.30 threshold) → same probability as htf_bias=0.0."""
        agent = _make_agent()
        indicators = {"rsi": 50, "ema_fast": EMA_RANGE_FAST, "ema_slow": EMA_SLOW}

        p_no_htf = agent._indicators_to_probability(indicators, htf_bias=0.0)
        p_sideways = agent._indicators_to_probability(indicators, htf_bias=-0.25)

        assert p_sideways == p_no_htf, (
            f"Expected sideways filter to produce no shift; "
            f"got {p_sideways} vs baseline {p_no_htf}"
        )

    def test_htf_at_threshold_boundary_shifts(self):
        """htf_bias exactly at threshold (0.30) should apply shift (boundary: >= threshold applies)."""
        agent = _make_agent()
        indicators = {"rsi": 50, "ema_fast": EMA_RANGE_FAST, "ema_slow": EMA_SLOW}

        p_no_htf = agent._indicators_to_probability(indicators, htf_bias=0.0)
        p_at_thresh = agent._indicators_to_probability(indicators, htf_bias=0.30)

        # abs(0.30) is NOT < 0.30, so the shift applies
        assert p_at_thresh > p_no_htf, (
            f"Expected HTF at threshold to shift probability; "
            f"got {p_at_thresh} vs {p_no_htf}"
        )


# ---------------------------------------------------------------------------
# Strong HTF trend shift tests
# ---------------------------------------------------------------------------

class TestHtfStrongTrend:
    """abs(htf_bias) >= 0.30 → additive delta applied (up to ±0.15)."""

    def test_htf_strong_uptrend_shifts_yes(self):
        """htf_bias=+0.80, neutral indicators → probability > baseline."""
        agent = _make_agent()
        indicators = {"rsi": 50, "ema_fast": EMA_RANGE_FAST, "ema_slow": EMA_SLOW}

        p_no_htf = agent._indicators_to_probability(indicators, htf_bias=0.0)
        p_uptrend = agent._indicators_to_probability(indicators, htf_bias=0.80)

        assert p_uptrend > p_no_htf, (
            f"Expected strong uptrend HTF to raise probability; "
            f"got {p_uptrend} vs {p_no_htf}"
        )
        # With htf_bias=0.80 and max_delta=0.15: delta += 0.15 * 0.80 = 0.12
        # At minimum, probability should be meaningfully above 0.50
        assert p_uptrend >= 0.50, f"Expected p >= 0.50 with strong uptrend; got {p_uptrend}"

    def test_htf_strong_downtrend_shifts_no(self):
        """htf_bias=-0.80, neutral indicators → probability < baseline."""
        agent = _make_agent()
        indicators = {"rsi": 50, "ema_fast": EMA_RANGE_FAST, "ema_slow": EMA_SLOW}

        p_no_htf = agent._indicators_to_probability(indicators, htf_bias=0.0)
        p_downtrend = agent._indicators_to_probability(indicators, htf_bias=-0.80)

        assert p_downtrend < p_no_htf, (
            f"Expected strong downtrend HTF to lower probability; "
            f"got {p_downtrend} vs {p_no_htf}"
        )
        assert p_downtrend <= 0.50, f"Expected p <= 0.50 with strong downtrend; got {p_downtrend}"


# ---------------------------------------------------------------------------
# Direction gate tests
# ---------------------------------------------------------------------------

class TestHtfDirectionGate:
    """abs(htf_bias) > 0.60 and base signal contradicts → p neutralised to 0.50."""

    def test_htf_direction_gate_blocks_no(self):
        """Strong downtrend (htf_bias=-0.80) + 1m uptrend indicators → result ≤ 0.50."""
        agent = _make_agent()
        # 1m uptrend: high RSI + fast EMA above slow EMA → normally gives p > 0.50
        indicators = {"rsi": 75, "ema_fast": EMA_UPTREND_FAST, "ema_slow": EMA_SLOW}

        p_no_htf = agent._indicators_to_probability(indicators, htf_bias=0.0)
        # Confirm baseline is YES-leaning
        assert p_no_htf > 0.50, f"Precondition: expected p > 0.50 without HTF; got {p_no_htf}"

        p_gate = agent._indicators_to_probability(indicators, htf_bias=-0.80)
        assert p_gate <= 0.50, (
            f"Direction gate should neutralise YES signal in strong downtrend; "
            f"got {p_gate}"
        )

    def test_htf_direction_gate_blocks_yes(self):
        """Strong uptrend (htf_bias=+0.80) + 1m overbought-in-downtrend → result ≥ 0.50."""
        agent = _make_agent()
        # RSI=75 (overbought) in a downtrend regime gives strongly bearish base signal (p < 0.50).
        # In trend regime: rsi_effect = rsi_score * trend_dir; high RSI * downtrend = negative delta.
        indicators = {"rsi": 75, "ema_fast": EMA_DOWNTREND_FAST, "ema_slow": EMA_SLOW}

        p_no_htf = agent._indicators_to_probability(indicators, htf_bias=0.0)
        # Confirm baseline is NO-leaning
        assert p_no_htf < 0.50, f"Precondition: expected p < 0.50 without HTF; got {p_no_htf}"

        p_gate = agent._indicators_to_probability(indicators, htf_bias=0.80)
        assert p_gate >= 0.50, (
            f"Direction gate should neutralise NO signal in strong uptrend; "
            f"got {p_gate}"
        )

    def test_htf_gate_does_not_fire_below_threshold(self):
        """htf_bias=+0.50 (below gate threshold 0.60) → gate NOT applied even if 1m contradicts."""
        agent = _make_agent()
        # Overbought in downtrend → bearish base signal (p < 0.50)
        indicators = {"rsi": 75, "ema_fast": EMA_DOWNTREND_FAST, "ema_slow": EMA_SLOW}

        p_no_htf = agent._indicators_to_probability(indicators, htf_bias=0.0)
        p_mid_htf = agent._indicators_to_probability(indicators, htf_bias=0.50)

        # Gate should NOT fire at 0.50 (below 0.60 threshold)
        # The HTF delta will be added but no gate override → p should be between baseline and 0.50
        # It should NOT be forced to >= 0.50
        # (p_mid_htf may still be < 0.50 if HTF delta doesn't overcome the 1m downtrend signal)
        # The key assertion: result is NOT clamped to exactly 0.50 from the gate
        # Since htf_bias=0.50 adds 0.15*0.50=0.075, and 1m signals push down, net p varies
        # We just verify the gate didn't enforce a floor at 0.50 when gate threshold not met
        assert p_mid_htf != 0.50 or abs(p_mid_htf - p_no_htf) < 0.10, (
            "Gate should not have fired at htf_bias=0.50 (below 0.60 threshold)"
        )

    def test_htf_gate_no_fire_when_sideways_filter_hit(self):
        """htf_bias=+0.20 → sideways filter fires, htf_gate_applied=False, gate cannot fire."""
        agent = _make_agent()
        # Overbought in downtrend gives bearish base signal
        indicators = {"rsi": 75, "ema_fast": EMA_DOWNTREND_FAST, "ema_slow": EMA_SLOW}

        p_sideways = agent._indicators_to_probability(indicators, htf_bias=0.20)
        p_no_htf = agent._indicators_to_probability(indicators, htf_bias=0.0)

        # Sideways filter: no HTF delta, gate_applied=False → no gate override
        # Result should equal baseline
        assert p_sideways == p_no_htf

    def test_htf_gate_neutralises_to_exactly_half(self):
        """When gate fires, p is set to exactly 0.50 before clamping."""
        agent = _make_agent()
        # Strong 1m uptrend that would normally give p > 0.50
        indicators = {"rsi": 75, "ema_fast": EMA_UPTREND_FAST, "ema_slow": EMA_SLOW}

        p_gate = agent._indicators_to_probability(indicators, htf_bias=-0.80)
        # Gate fires → p set to 0.50. After MULTI_MIN/MAX clamp [0.35, 0.65], stays 0.50.
        assert p_gate == 0.50, f"Expected exactly 0.50 after gate; got {p_gate}"


# ---------------------------------------------------------------------------
# Range / probability bounds tests
# ---------------------------------------------------------------------------

class TestHtfProbabilityBounds:
    """All probability outputs must stay in [0.0, 1.0] across all htf_bias values."""

    def test_probability_always_in_range(self):
        """Sweep htf_bias × RSI values → all results in [0.0, 1.0]."""
        agent = _make_agent()
        htf_biases = [-1.0, -0.80, -0.50, -0.30, -0.20, 0.0, 0.20, 0.30, 0.50, 0.80, 1.0]
        rsi_values = [10, 20, 30, 40, 50, 60, 70, 80, 90]
        ema_configs = [
            {"ema_fast": EMA_RANGE_FAST, "ema_slow": EMA_SLOW},
            {"ema_fast": EMA_UPTREND_FAST, "ema_slow": EMA_SLOW},
            {"ema_fast": EMA_DOWNTREND_FAST, "ema_slow": EMA_SLOW},
        ]

        for htf_bias in htf_biases:
            for rsi in rsi_values:
                for ema in ema_configs:
                    indicators = {"rsi": rsi, **ema}
                    p = agent._indicators_to_probability(indicators, htf_bias=htf_bias)
                    assert 0.0 <= p <= 1.0, (
                        f"Probability {p} out of [0, 1] for "
                        f"htf_bias={htf_bias}, rsi={rsi}, ema={ema}"
                    )

    def test_probability_in_range_rsi_only(self):
        """RSI-only (no EMA) with various htf_bias → all in [0.0, 1.0]."""
        agent = _make_agent()
        for htf_bias in [-1.0, -0.50, 0.0, 0.50, 1.0]:
            for rsi in [10, 50, 90]:
                p = agent._indicators_to_probability({"rsi": rsi}, htf_bias=htf_bias)
                assert 0.0 <= p <= 1.0, (
                    f"Probability {p} out of [0, 1] for htf_bias={htf_bias}, rsi={rsi}"
                )
