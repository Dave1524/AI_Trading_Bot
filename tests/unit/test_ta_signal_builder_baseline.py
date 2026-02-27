"""Unit tests for baseline TA signal invalidations (PR C)."""

import pytest
from agents.ta_signal_builder import build_ta_signal


def _mock_config(time_in_trade_sec: int = 120):
    """Minimal config for baseline signal building."""
    class C:
        default_time_horizon_sec = 300
        default_order_intent = "MAKER_LIMIT"
        default_baseline_time_in_trade_exit_sec = time_in_trade_sec
    return C()


def test_baseline_signal_has_nonzero_time_in_trade_exit():
    """Baseline signal invalidations.time_in_trade_exit_sec > 0."""
    signal = build_ta_signal(
        market_id="m1",
        indicators={"_tags": []},
        market_odds=0.55,
        probability=0.60,
        confidence=0.65,
        cost_output=None,
        fill_prob=0.85,
        config=_mock_config(120),
    )
    assert signal.invalidations.time_in_trade_exit_sec > 0
    assert signal.invalidations.time_in_trade_exit_sec == 120


def test_baseline_signal_invalidation_flags_set():
    """Baseline signal has at least one invalidation condition set."""
    # YES direction → price_below set
    signal_yes = build_ta_signal(
        market_id="m1",
        indicators={"_tags": []},
        market_odds=0.55,
        probability=0.60,
        confidence=0.65,
        cost_output=None,
        fill_prob=0.85,
        config=_mock_config(),
    )
    assert signal_yes.direction == "YES"
    assert signal_yes.invalidations.price_below is not None
    assert signal_yes.invalidations.price_below == pytest.approx(0.53)  # 0.55 - 0.02
    assert signal_yes.invalidations.price_above is None

    # NO direction → price_above set
    signal_no = build_ta_signal(
        market_id="m1",
        indicators={"_tags": []},
        market_odds=0.55,
        probability=0.45,
        confidence=0.65,
        cost_output=None,
        fill_prob=0.85,
        config=_mock_config(),
    )
    assert signal_no.direction == "NO"
    assert signal_no.invalidations.price_above is not None
    assert signal_no.invalidations.price_above == pytest.approx(0.57)  # 0.55 + 0.02
    assert signal_no.invalidations.price_below is None


def test_baseline_signal_invalidation_bounds_clamped():
    """Invalidation levels are clamped to [0, 1]."""
    # YES at low odds: price_below clamped to 0
    signal = build_ta_signal(
        market_id="m1",
        indicators={"_tags": []},
        market_odds=0.01,
        probability=0.55,
        confidence=0.65,
        cost_output=None,
        fill_prob=0.85,
        config=_mock_config(),
    )
    assert signal.invalidations.price_below == pytest.approx(0.0)

    # NO at high odds: price_above clamped to 1
    signal2 = build_ta_signal(
        market_id="m1",
        indicators={"_tags": []},
        market_odds=0.99,
        probability=0.45,
        confidence=0.65,
        cost_output=None,
        fill_prob=0.85,
        config=_mock_config(),
    )
    assert signal2.invalidations.price_above == pytest.approx(1.0)
