"""DSR-power sample-sufficiency floor — replaces the LOCKED 3,000-trade constant (ADR-007 §3).

Research-only (RESEARCH-001 §9): never imported by the live bot/engine. Answers "how many
net-of-fee labeled trades does a candidate at THIS bar cadence need before its Deflated Sharpe
Ratio (§5) is evaluable?" as a **Minimum Track Record Length** (Bailey & López de Prado), sized
to the strategy's bar cadence — instead of the cadence-blind 3,000 floor, which was a 1-minute
artifact (ADR-007: a 1d strategy is DSR-evaluable at ~150–300 well-separated trades, not 3,000).

Two statistical inputs, per ADR-007 §3 / RESEARCH-001 §3(S3)/§5:

  - **Bar cadence → per-trade Sharpe target.** The §5 promotion bar is an *annualised* Sharpe
    of 1.0; the per-trade target is ``SR* = 1.0 / sqrt(trades_per_year)``, and ``trades_per_year``
    is set by the cadence — slower bars ⇒ fewer, more-informative, better-separated trades ⇒ a
    higher per-trade ``SR*`` ⇒ a smaller floor. This decoupling of ``N`` from a raw count is the
    whole point of the ADR.
  - **Stationary block bootstrap** (Politis & Romano 1994). Serial-correlation-robust skew /
    kurtosis of the net-R series feed the non-normal Sharpe standard error the promotion gate's
    PSR already uses (:func:`research.deflated_sharpe.min_track_record_length`). Without a series
    the normal moments ``(0.0, 3.0)`` are the stated fallback.

The CPCV path count (S=16, k=8 → 12,870; :func:`research.cpcv.num_paths`) is honored literally as
``n_trials`` and recorded in the result as the resampling geometry that furnishes the §5
deflation downstream. Deflation of the Sharpe *benchmark* requires the cross-trial Sharpe
variance, which is unknown at the single-config label-generation stage — so ``trial_sharpe_variance``
defaults to ``0.0`` (:func:`expected_max_sharpe` ⇒ 0, no deflation) and the floor is the
un-deflated MinTRL. Deflation is applied at §5, where CPCV actually runs against the §7 experiment
registry. **The §5 promotion bar itself is unchanged (ADR-007 §3); only the sample-count gate that
feeds it is re-derived.**
"""

from __future__ import annotations

import math
import random
import re
from collections.abc import Sequence
from dataclasses import dataclass
from statistics import fmean

from research.cpcv import num_paths
from research.deflated_sharpe import (
    expected_max_sharpe,
    min_track_record_length,
    return_moments,
)

__all__ = [
    "ANN_SHARPE_TARGET",
    "DSR_CONF",
    "SufficiencyFloor",
    "bar_minutes",
    "block_bootstrap_moments",
    "min_sufficient_trades",
    "trades_per_year",
]

MINUTES_PER_YEAR = 525_600.0
ANN_SHARPE_TARGET = 1.0  # the §5 promotion bar (annualised Sharpe > 1)
DSR_CONF = 0.95          # the §5 confidence
DEFAULT_N_GROUPS = 16    # CPCV S (LOCKED §8)
DEFAULT_K = 8            # CPCV k (LOCKED §8)
BLOCK_BOOTSTRAP_RESAMPLES = 500
_BOOTSTRAP_SEED = 20_260_630  # ADR-007 date — a fixed seed keeps the floor reproducible
_MIN_BOOTSTRAP_SAMPLES = 8
_NORMAL_MOMENTS = (0.0, 3.0)  # (skew, kurtosis) fallback for a degenerate / tiny sample

_UNIT_MINUTES = {"m": 1.0, "h": 60.0, "d": 1_440.0, "w": 10_080.0}
_INTERVAL_RE = re.compile(r"^\s*(\d+)\s*([mhdw])\s*$")


@dataclass(frozen=True)
class SufficiencyFloor:
    """The DSR-power minimum labeled-trade count for one bar cadence, with its provenance."""

    min_trades: int | None            # None ⇒ under-powered: per-trade target ≤ deflated benchmark
    bar_interval: str
    trades_per_year: float
    per_trade_sharpe_target: float
    deflated_benchmark: float         # 0.0 at the single-config stage (no deflation)
    n_trials: int                     # CPCV path count by default (12,870)
    cpcv_num_paths: int               # provenance: num_paths(16, 8)
    skew: float
    kurtosis: float
    n_labeled: int                    # net-R rows the bootstrap saw (0 ⇒ normal-moment fallback)


def bar_minutes(bar_interval: str) -> float:
    """Minutes per bar for an interval string like ``1m`` / ``15m`` / ``1h`` / ``4h`` / ``1d``."""
    match = _INTERVAL_RE.match(bar_interval)
    if match is None:
        raise ValueError(f"unrecognised bar interval: {bar_interval!r}")
    count, unit = int(match.group(1)), match.group(2)
    if count <= 0:
        raise ValueError(f"bar interval must be positive: {bar_interval!r}")
    return count * _UNIT_MINUTES[unit]


def trades_per_year(bar_interval: str, *, mean_bars_held: float | None = None) -> float:
    """Well-separated (non-overlapping) trades per year at ``bar_interval``.

    ``bars_per_year / holding``, where ``holding`` is the realized ``mean_bars_held`` (the ADR's
    "well-separated trades"). Falls back to one bar — the maximum firing rate, hence the smallest
    per-trade Sharpe and the most conservative (largest) floor — when no holding period is known.
    """
    bars_per_year = MINUTES_PER_YEAR / bar_minutes(bar_interval)
    holding = max(1.0, mean_bars_held) if mean_bars_held else 1.0
    return bars_per_year / holding


def block_bootstrap_moments(
    net_r: Sequence[float],
    *,
    resamples: int = BLOCK_BOOTSTRAP_RESAMPLES,
    seed: int = _BOOTSTRAP_SEED,
    mean_block: float | None = None,
) -> tuple[float, float]:
    """Serial-correlation-robust ``(skew, kurtosis)`` via the stationary block bootstrap.

    Politis & Romano (1994): resamples are built from geometric-length wrap-around blocks (mean
    length ``mean_block``, default ``n**(1/3)``) so autocorrelation survives the resample. Returns
    the mean skew / kurtosis over ``resamples`` draws; ``_NORMAL_MOMENTS`` for a sample below
    :data:`_MIN_BOOTSTRAP_SAMPLES` or when every draw is degenerate. Deterministic under ``seed``.
    """
    if len(net_r) < _MIN_BOOTSTRAP_SAMPLES:
        return _NORMAL_MOMENTS
    block = mean_block if mean_block is not None else max(2.0, len(net_r) ** (1.0 / 3.0))
    restart_prob = 1.0 / block
    rng = random.Random(seed)
    skews: list[float] = []
    kurts: list[float] = []
    for _ in range(resamples):
        moments = return_moments(_stationary_resample(net_r, restart_prob, rng))
        if moments is None:
            continue
        _, _, skew, kurt = moments
        skews.append(skew)
        kurts.append(kurt)
    if not skews:
        return _NORMAL_MOMENTS
    return fmean(skews), fmean(kurts)


def min_sufficient_trades(
    bar_interval: str,
    *,
    net_r: Sequence[float] | None = None,
    mean_bars_held: float | None = None,
    n_trials: int | None = None,
    trial_sharpe_variance: float = 0.0,
    ann_sharpe_target: float = ANN_SHARPE_TARGET,
    confidence: float = DSR_CONF,
    resamples: int = BLOCK_BOOTSTRAP_RESAMPLES,
    seed: int = _BOOTSTRAP_SEED,
) -> SufficiencyFloor:
    """The DSR-power labeled-trade floor for ``bar_interval`` (ADR-007 §3 — replaces 3,000).

    Sizes a per-trade Sharpe target to the cadence, takes block-bootstrap return moments from
    ``net_r`` (normal fallback without one), deflates the Sharpe benchmark by ``expected_max_sharpe``
    over ``n_trials`` (default the CPCV path count) and ``trial_sharpe_variance`` (default 0 ⇒ no
    deflation at the spike stage), then inverts the PSR for the minimum ``n``.
    """
    trials = num_paths(DEFAULT_N_GROUPS, DEFAULT_K) if n_trials is None else n_trials
    benchmark = expected_max_sharpe(trial_sharpe_variance, trials)
    skew, kurt = (
        block_bootstrap_moments(net_r, resamples=resamples, seed=seed)
        if net_r
        else _NORMAL_MOMENTS
    )
    tpy = trades_per_year(bar_interval, mean_bars_held=mean_bars_held)
    sr_target = ann_sharpe_target / math.sqrt(tpy)
    n = min_track_record_length(sr_target, skew, kurt, benchmark=benchmark, confidence=confidence)
    return SufficiencyFloor(
        min_trades=None if n is None else math.ceil(n),
        bar_interval=bar_interval,
        trades_per_year=tpy,
        per_trade_sharpe_target=sr_target,
        deflated_benchmark=benchmark,
        n_trials=trials,
        cpcv_num_paths=num_paths(DEFAULT_N_GROUPS, DEFAULT_K),
        skew=skew,
        kurtosis=kurt,
        n_labeled=len(net_r) if net_r else 0,
    )


def _stationary_resample(
    series: Sequence[float], restart_prob: float, rng: random.Random
) -> list[float]:
    """One stationary-bootstrap resample of ``len(series)`` values (geometric wrap-around blocks)."""
    n = len(series)
    out: list[float] = []
    i = rng.randrange(n)
    while len(out) < n:
        out.append(series[i])
        i = rng.randrange(n) if rng.random() < restart_prob else (i + 1) % n
    return out
