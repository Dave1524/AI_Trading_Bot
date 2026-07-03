"""DSR-power sample-sufficiency floor — RESEARCH-001 / ADR-007 §3 (research-only).

Proves the cadence-sized Minimum Track Record Length that replaced the LOCKED 3,000-trade
floor: the MinTRL primitive is the analytic inverse of the PSR, the floor shrinks with slower
bars, the stationary block bootstrap is deterministic, and the CPCV path count is honored.
Named ``test_hl_*`` for the ``make test-hl`` ``-k`` gate.
"""

from __future__ import annotations

import math
import random

import pytest

from research.cpcv import num_paths
from research.deflated_sharpe import min_track_record_length, probabilistic_sharpe_ratio
from research.label_row import LabeledRow
from research.sample_sufficiency import (
    ANN_SHARPE_TARGET,
    SufficiencyFloor,
    bar_minutes,
    block_bootstrap_moments,
    min_sufficient_trades,
    trades_per_year,
)


# ---------------------------------------------------------------------------
# 1. min_track_record_length is the exact inverse of PSR (AC3)
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "sr,skew,kurt,benchmark",
    [(0.10, 0.0, 3.0, 0.0), (0.05, -0.3, 5.0, 0.0), (0.20, 0.1, 4.0, 0.05)],
)
def test_hl_mintrl_round_trips_against_psr(sr, skew, kurt, benchmark) -> None:
    n = min_track_record_length(sr, skew, kurt, benchmark=benchmark, confidence=0.95)
    assert n is not None and n > 1.0
    # PSR at exactly n IS the confidence; the ceil'd integer sits at or above it.
    psr = probabilistic_sharpe_ratio(sr, math.ceil(n), skew, kurt, benchmark=benchmark)
    assert psr >= 0.95 - 1e-6


def test_hl_mintrl_none_when_target_below_benchmark() -> None:
    assert min_track_record_length(0.05, 0.0, 3.0, benchmark=0.05) is None
    assert min_track_record_length(0.02, 0.0, 3.0, benchmark=0.10) is None


# ---------------------------------------------------------------------------
# 2. The floor is sized to bar cadence (AC2)
# ---------------------------------------------------------------------------

def test_hl_floor_shrinks_with_slower_cadence() -> None:
    floors = {tf: min_sufficient_trades(tf).min_trades for tf in ("1m", "15m", "1h", "1d")}
    assert floors["1m"] > floors["15m"] > floors["1h"] > floors["1d"]


def test_hl_daily_floor_in_adr_ballpark() -> None:
    # ADR-007: a 1d strategy is DSR-evaluable at ~150–300 well-separated trades, not 3,000.
    floor = min_sufficient_trades("1d", mean_bars_held=3.0).min_trades
    assert 100 <= floor <= 600


# ---------------------------------------------------------------------------
# 3. trades_per_year / bar_minutes (AC2)
# ---------------------------------------------------------------------------

def test_hl_trades_per_year_decreasing_in_bar_length() -> None:
    assert trades_per_year("1m") > trades_per_year("1h") > trades_per_year("1d")


def test_hl_trades_per_year_decreasing_in_holding() -> None:
    assert trades_per_year("1d", mean_bars_held=1.0) > trades_per_year("1d", mean_bars_held=10.0)


def test_hl_bar_minutes_parses_units() -> None:
    assert bar_minutes("1m") == 1.0
    assert bar_minutes("15m") == 15.0
    assert bar_minutes("1h") == 60.0
    assert bar_minutes("4h") == 240.0
    assert bar_minutes("1d") == 1440.0
    with pytest.raises(ValueError):
        bar_minutes("bogus")


# ---------------------------------------------------------------------------
# 4. Stationary block bootstrap moments (AC4)
# ---------------------------------------------------------------------------

def test_hl_block_bootstrap_deterministic_under_seed() -> None:
    series = [random.Random(1).gauss(0.0, 1.0) for _ in range(200)]
    a = block_bootstrap_moments(series, resamples=100, seed=7)
    b = block_bootstrap_moments(series, resamples=100, seed=7)
    assert a == b


def test_hl_block_bootstrap_normal_fallback_for_tiny_sample() -> None:
    assert block_bootstrap_moments([0.1, -0.2, 0.05]) == (0.0, 3.0)


def test_hl_block_bootstrap_near_normal_series() -> None:
    rng = random.Random(3)
    series = [rng.gauss(0.0, 1.0) for _ in range(1000)]
    skew, kurt = block_bootstrap_moments(series, resamples=200, seed=11)
    assert abs(skew) < 0.4
    assert 2.3 < kurt < 3.8


# ---------------------------------------------------------------------------
# 5. CPCV path count + optional deflation (AC5)
# ---------------------------------------------------------------------------

def test_hl_default_uses_cpcv_path_count_without_deflation() -> None:
    floor = min_sufficient_trades("1d", mean_bars_held=3.0)
    assert floor.n_trials == num_paths(16, 8) == 12_870
    assert floor.cpcv_num_paths == 12_870
    assert floor.deflated_benchmark == 0.0  # trial_sharpe_variance defaults to 0 ⇒ no deflation


def test_hl_deflation_raises_the_floor() -> None:
    base = min_sufficient_trades("1d", mean_bars_held=3.0)
    deflated = min_sufficient_trades("1d", mean_bars_held=3.0, trial_sharpe_variance=0.0005)
    assert deflated.deflated_benchmark > 0.0
    # a positive benchmark shrinks (SR* − benchmark) ⇒ strictly more trades, or None if it exceeds SR*
    assert deflated.min_trades is None or deflated.min_trades > base.min_trades


def test_hl_floor_reports_provenance() -> None:
    net_r = [0.5, -0.4, 0.3, -0.2, 0.6, -0.5, 0.1, -0.3, 0.2, -0.1]
    floor = min_sufficient_trades("1d", net_r=net_r, mean_bars_held=2.0)
    assert isinstance(floor, SufficiencyFloor)
    assert floor.bar_interval == "1d"
    assert floor.n_labeled == len(net_r)
    assert floor.per_trade_sharpe_target == pytest.approx(
        ANN_SHARPE_TARGET / math.sqrt(floor.trades_per_year)
    )


# ---------------------------------------------------------------------------
# 6. generate_labels summary reports the DSR-power floor, not 3,000 (AC1/AC6)
# ---------------------------------------------------------------------------

def _row(net_r: float, bars: int) -> LabeledRow:
    return LabeledRow(
        features={}, y=1 if net_r > 0 else 0, t0_ms=0, t1_ms=1, symbol="BTC", side="LONG",
        setup_id="hl_range_reversion", regime="RANGE", entry_px=100.0, stop_px=99.0,
        target_px=102.0, gross_r=net_r + 0.1, net_r=net_r, cost_r=0.1,
        exit_reason="target_hit", bars_held=bars, complete=True, variant="bt_trackA",
    )


def test_hl_summary_reports_dsr_power_floor_not_3000() -> None:
    from research import generate_labels

    args = generate_labels._parse_args(
        ["--symbols", "BTC", "--start", "2026-01-01", "--end", "2026-01-02", "--interval", "1d"]
    )
    rows = [_row(0.5, 2), _row(-0.4, 3), _row(0.3, 2), _row(-0.2, 4), _row(0.6, 2)]
    text = generate_labels._summary(args, "bt_trackA", rows, written=len(rows))
    assert "DSR-power floor" in text
    assert "cadence=1d" in text
    assert "3000" not in text
    assert "locked min" not in text


# ---------------------------------------------------------------------------
# 7. Under-powered cadence renders honestly rather than crashing (AC2 edge)
# ---------------------------------------------------------------------------

def test_hl_under_powered_floor_is_none() -> None:
    # A benchmark that dwarfs the per-trade target ⇒ no finite sample distinguishes the edge.
    floor = min_sufficient_trades("1m", trial_sharpe_variance=0.5)
    assert floor.deflated_benchmark > floor.per_trade_sharpe_target
    assert floor.min_trades is None


def test_hl_summary_renders_under_powered_floor() -> None:
    from research import generate_labels

    floor = min_sufficient_trades("1m", trial_sharpe_variance=0.5)
    assert "under-powered" in generate_labels._floor_line(floor).lower()
    assert "UNDER-POWERED" in generate_labels._sufficiency_verdict(floor, 10)
