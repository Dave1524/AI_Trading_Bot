"""WI1 regime-gate falsification screen — research-only (RESEARCH-001 §9).

Covers the pure pieces the screen is built from: the variance-ratio statistic, the
PSR/DSR edge-gate metrics, the direction-agnostic triple-barrier ground truth, the
as-of HTF feature join, gate routing, and the per-gate scoring. No network: every test
feeds synthetic candles / return series. Named ``test_hl_*`` so ``make test-hl`` collects it.
"""

from __future__ import annotations

import math

import pytest

from domain.events import Candle
from domain.types import Side, Timeframe
from research.deflated_sharpe import (
    deflated_sharpe_ratio,
    expected_max_sharpe,
    probabilistic_sharpe_ratio,
    return_moments,
    sharpe_lower_bound,
    sharpe_ratio,
)
from research.regime_gate_screen import (
    NEUTRAL,
    RANGE,
    TREND,
    Decision,
    ScreenParams,
    adx_gate,
    as_of,
    build_adx_series,
    build_decisions,
    horizon_scaled_atr,
    routed_net_r,
    score_gate,
    vr_gate,
)
from research.variance_ratio import (
    VR_NEUTRAL,
    VR_RANGE,
    VR_TREND,
    variance_ratio,
    vr_regime,
)


def _candle(ts_ms: int, *, o: float, h: float, l: float, c: float) -> Candle:
    return Candle(
        exchange_ts=ts_ms, market="BTC", timeframe=Timeframe.M1,
        open=o, high=h, low=l, close=c, volume=1.0, trades=1,
    )


def _decision(**overrides) -> Decision:
    base = dict(
        ts_ms=0, momentum_long=True, above_mean=True,
        adx_1m=30.0, adx_15m=15.0, adx_1h=15.0, vr=1.0,
        truth_trend=False, net_r_long=0.0, net_r_short=0.0,
    )
    base.update(overrides)
    return Decision(**base)


# ---------------------------------------------------------------------------
# variance_ratio
# ---------------------------------------------------------------------------

def _compound(start: float, returns: list[float]) -> list[float]:
    prices = [start]
    for r in returns:
        prices.append(prices[-1] * math.exp(r))
    return prices


def test_hl_variance_ratio_rejects_small_lag() -> None:
    with pytest.raises(ValueError):
        variance_ratio([1.0, 2.0, 3.0], q=1)


def test_hl_variance_ratio_none_when_too_short() -> None:
    assert variance_ratio([100.0, 101.0, 102.0], q=4) is None


def test_hl_variance_ratio_mean_reverting_below_one() -> None:
    # Returns alternate sign → q-period moves cancel → VR < 1 (mean reversion).
    returns = [0.01 if i % 2 == 0 else -0.01 for i in range(60)]
    vr = variance_ratio(_compound(100.0, returns), q=2)
    assert vr is not None and vr < 1.0


def test_hl_variance_ratio_trending_above_one() -> None:
    # Same-sign runs → positive lag-1 autocorrelation → VR(2) ≈ 1 + ρ1 > 1 (trend).
    returns = ([0.01] * 5 + [-0.01] * 5) * 6
    vr = variance_ratio(_compound(100.0, returns), q=2)
    assert vr is not None and vr > 1.0


def test_hl_vr_regime_band() -> None:
    assert vr_regime(1.5, band=0.1) == VR_TREND
    assert vr_regime(0.5, band=0.1) == VR_RANGE
    assert vr_regime(1.0, band=0.1) == VR_NEUTRAL
    assert vr_regime(None) == VR_NEUTRAL


# ---------------------------------------------------------------------------
# deflated_sharpe
# ---------------------------------------------------------------------------

def test_hl_return_moments_degenerate() -> None:
    assert return_moments([1.0]) is None
    assert return_moments([2.0, 2.0, 2.0]) is None  # zero dispersion


def test_hl_sharpe_ratio_matches_manual() -> None:
    returns = [0.01, -0.005, 0.02, 0.0, 0.015]
    moments = return_moments(returns)
    assert moments is not None
    mean, std, _, _ = moments
    assert sharpe_ratio(returns) == pytest.approx(mean / std)


def test_hl_psr_half_at_benchmark_equal_observed() -> None:
    # Normal moments, benchmark == observed SR → z = 0 → PSR = 0.5.
    assert probabilistic_sharpe_ratio(0.3, n=200, skew=0.0, kurt=3.0, benchmark=0.3) == pytest.approx(0.5)


def test_hl_psr_monotonic_in_sharpe() -> None:
    lo = probabilistic_sharpe_ratio(0.1, n=200, skew=0.0, kurt=3.0)
    hi = probabilistic_sharpe_ratio(0.3, n=200, skew=0.0, kurt=3.0)
    assert hi > lo


def test_hl_expected_max_sharpe_grows_with_trials() -> None:
    assert expected_max_sharpe(0.04, n_trials=1) == 0.0
    e2 = expected_max_sharpe(0.04, n_trials=2)
    e10 = expected_max_sharpe(0.04, n_trials=10)
    assert 0.0 < e2 < e10


def test_hl_dsr_below_psr_when_trials_vary() -> None:
    # Deflation raises the benchmark above 0 → DSR < PSR(benchmark=0).
    trials = [0.05, 0.12, 0.30, 0.18]
    psr0 = probabilistic_sharpe_ratio(0.30, n=300, skew=0.0, kurt=3.0)
    dsr = deflated_sharpe_ratio(0.30, n=300, skew=0.0, kurt=3.0, trial_sharpes=trials)
    assert dsr < psr0


def test_hl_sharpe_lower_bound_below_point_estimate() -> None:
    lb = sharpe_lower_bound(0.2, n=200, skew=0.0, kurt=3.0, confidence=0.95)
    assert lb < 0.2
    # SE factor for skew=0, kurt=3: sqrt(1 + ((3-1)/4)·sr²) = sqrt(1 + 0.5·sr²).
    se_factor = math.sqrt(1.0 + 0.5 * 0.2 ** 2)
    assert lb == pytest.approx(0.2 - 1.6448536 * se_factor / math.sqrt(199), abs=1e-4)


# ---------------------------------------------------------------------------
# as_of / build_adx_series / directional_move
# ---------------------------------------------------------------------------

def test_hl_as_of_picks_latest_not_future() -> None:
    series = [(1000, 10.0), (2000, 20.0), (3000, 30.0)]
    assert as_of(series, 500) is None        # before first close
    assert as_of(series, 2000) == 20.0       # inclusive of close-ts
    assert as_of(series, 2500) == 20.0       # latest <= ts, never the future 3000
    assert as_of(series, 9000) == 30.0


def test_hl_build_adx_series_keys_to_close_time() -> None:
    # Strong up-down sawtooth so ADX warms; assert keys are open_ts + interval_ms.
    interval = 900_000
    bars: list[Candle] = []
    px = 100.0
    for k in range(80):
        step = 5.0 if k % 2 == 0 else -4.0
        nxt = px + step
        bars.append(_candle(k * interval, o=px, h=max(px, nxt) + 1, l=min(px, nxt) - 1, c=nxt))
        px = nxt
    series = build_adx_series(bars, interval)
    assert series, "ADX should warm up over 80 bars"
    first_ts = series[0][0]
    assert (first_ts - interval) % interval == 0  # keyed to a bar's close = open + interval
    assert all(b is not None for _, b in series)


def test_hl_horizon_scaled_atr_grows_with_root_horizon() -> None:
    # Barriers must scale ~√H so the target is a realistic multi-bar move, not a 1m blip.
    assert horizon_scaled_atr(2.0, 1) == pytest.approx(2.0)
    assert horizon_scaled_atr(2.0, 100) == pytest.approx(20.0)
    assert horizon_scaled_atr(2.0, 64) == pytest.approx(16.0)


# ---------------------------------------------------------------------------
# gates + routing
# ---------------------------------------------------------------------------

def test_hl_adx_gate_threshold_and_band() -> None:
    straight = adx_gate("adx_15m")
    banded = adx_gate("adx_15m", neutral_min=20.0)
    assert straight(_decision(adx_15m=30.0)) == TREND
    assert straight(_decision(adx_15m=22.0)) == RANGE    # dead zone collapses to RANGE
    assert banded(_decision(adx_15m=22.0)) == NEUTRAL    # dead zone is an explicit no-trade band
    assert banded(_decision(adx_15m=15.0)) == RANGE
    assert straight(_decision(adx_15m=None)) == NEUTRAL  # warmup guard


def test_hl_vr_gate_reads_decision_vr() -> None:
    gate = vr_gate(0.10)
    assert gate(_decision(vr=1.5)) == TREND
    assert gate(_decision(vr=0.5)) == RANGE
    assert gate(_decision(vr=None)) == NEUTRAL


def test_hl_routed_net_r_picks_direction_by_regime() -> None:
    d = _decision(momentum_long=True, above_mean=True, net_r_long=0.7, net_r_short=-0.3)
    assert routed_net_r(d, TREND) == 0.7    # trend-follow: momentum_long → LONG
    assert routed_net_r(d, RANGE) == -0.3   # fade: above_mean → SHORT
    assert routed_net_r(d, NEUTRAL) is None # no trade


# ---------------------------------------------------------------------------
# scoring + the deadlock crux
# ---------------------------------------------------------------------------

def test_hl_score_gate_precision_recall() -> None:
    # 2 true-trend bars (adx_15m high), 2 true-range bars (adx_15m low).
    decisions = [
        _decision(adx_15m=40.0, truth_trend=True),
        _decision(adx_15m=35.0, truth_trend=True),
        _decision(adx_15m=10.0, truth_trend=False),
        _decision(adx_15m=12.0, truth_trend=False),
    ]
    s = score_gate("adx_15m", adx_gate("adx_15m"), decisions)
    assert s.n_trend_calls == 2 and s.n_range_calls == 2
    assert s.trend_precision == 1.0 and s.trend_recall == 1.0
    assert s.range_precision == 1.0 and s.range_recall == 1.0


def test_hl_deadlock_crux_adx1m_pins_trend_in_a_range() -> None:
    # The HL-PR-06 deadlock at the gate level: a true RANGE (no legs) where 1m ADX runs hot
    # (>25 → TREND) but 15m ADX is calm (<25 → RANGE). The baseline mislabels; HTF corrects.
    decisions = [
        _decision(adx_1m=40.0, adx_15m=12.0, truth_trend=False, net_r_long=-0.4, net_r_short=-0.4)
        for _ in range(50)
    ]
    baseline = score_gate("adx_1m", adx_gate("adx_1m"), decisions)
    corrected = score_gate("adx_15m", adx_gate("adx_15m"), decisions)
    # Baseline calls TREND on every range bar → zero range recall (the bug).
    assert baseline.n_trend_calls == 50 and baseline.range_recall == 0.0
    # HTF gate calls RANGE on every range bar → full range recall.
    assert corrected.n_range_calls == 50 and corrected.range_recall == 1.0


def test_hl_build_decisions_smoke() -> None:
    # End-to-end wiring on a synthetic 1m sawtooth: decisions carry features + forward R.
    bars = [
        _candle(i * 60_000, o=100 + (i % 2), h=101 + (i % 2), l=99 + (i % 2), c=100 + ((i + 1) % 2))
        for i in range(400)
    ]
    params = ScreenParams(horizon=30, step=30, vr_q=10, vr_window=60)
    decisions = build_decisions(bars, [], [], params)
    assert decisions, "should produce decisions once features warm up"
    assert all(d.adx_15m is None for d in decisions)  # empty HTF series → as-of None
    assert any(d.vr is not None for d in decisions)    # VR warms once the window fills


def test_hl_build_decisions_truth_from_target_hit() -> None:
    # A clean monotonic uptrend → the long triple-barrier hits its target → truth_trend True.
    up = [_candle(i * 60_000, o=100 + i, h=100.5 + i, l=99.5 + i, c=100 + i) for i in range(120)]
    params = ScreenParams(horizon=40, step=40, stop_atr=1.0, target_atr=2.0, vr_q=10, vr_window=60)
    decisions = build_decisions(up, [], [], params)
    assert decisions and any(d.truth_trend for d in decisions)
    # A boxed series (no net travel) → neither side hits target → truth_trend False.
    flat = [_candle(i * 60_000, o=100, h=100.4, l=99.6, c=100) for i in range(120)]
    boxed = build_decisions(flat, [], [], params)
    assert boxed and not any(d.truth_trend for d in boxed)
