"""Read + stats + render for LLM experiment reports (Story 227).

Joins the windowed ``system:metrics:llm_calls`` arm map to the per-feature raw
returns store (``system:metrics:llm_returns:{feature}``), partitions samples by
arm, and computes a per-arm rolling Sharpe + cost + a Welch p-value.

The p-value is a hand-rolled Welch t-statistic with a two-sided
normal-approximation via ``math.erf`` — scipy is deliberately NOT a dependency.
"""

import logging
import math
from dataclasses import dataclass

from redis_layer.keys import (
    system_metrics_llm_calls,
    system_metrics_llm_returns,
)
from redis_layer.operations import RedisOperations
from utils.time import now_timestamp
from experiments.value_attribution import rolling_sharpe

logger = logging.getLogger("polyscalper.experiments.report")


@dataclass
class ExperimentReport:
    feature: str
    window_sec: int
    n_on: int
    n_off: int
    cost_on_usd: float
    cost_off_usd: float
    sharpe_on: float
    sharpe_off: float
    p_value: float
    recommendation: str


def welch_p_value(a: list[float], b: list[float]) -> float:
    """Two-sided Welch p-value via a normal approximation of the t-statistic.

    Uses ``math.erf`` only (no scipy). Returns ``1.0`` when either arm has fewer
    than 2 samples (a t-test is undefined). This is a normal-approx and is exact
    only for large N.
    """
    n_a, n_b = len(a), len(b)
    if n_a < 2 or n_b < 2:
        return 1.0

    mean_a = sum(a) / n_a
    mean_b = sum(b) / n_b
    # sample variance (ddof=1) for the t-statistic
    var_a = sum((x - mean_a) ** 2 for x in a) / (n_a - 1)
    var_b = sum((x - mean_b) ** 2 for x in b) / (n_b - 1)

    denom = var_a / n_a + var_b / n_b
    if denom <= 0.0:
        # Zero within-arm variance: identical means -> not significant; otherwise
        # a perfectly separated difference -> maximally significant.
        return 1.0 if mean_a == mean_b else 0.0

    t = (mean_a - mean_b) / math.sqrt(denom)
    # two-sided p under a standard-normal approximation
    p = 2.0 * (1.0 - 0.5 * (1.0 + math.erf(abs(t) / math.sqrt(2.0))))
    return max(0.0, min(1.0, p))


def _decode(value) -> str:
    return value.decode() if isinstance(value, (bytes, bytearray)) else str(value)


def _build_arm_map(
    redis_ops: RedisOperations, feature: str, lo: float, now: float
) -> dict[str, str]:
    """{decision_id: experiment_arm} for in-window calls of this feature."""
    entries = redis_ops.stream_range(system_metrics_llm_calls())
    arm_map: dict[str, str] = {}
    for _entry_id, fields in entries:
        if _decode(fields.get("feature", "")) != feature:
            continue
        try:
            ts = float(_decode(fields.get("timestamp", "nan")))
        except ValueError:
            continue
        if not (lo <= ts <= now):
            continue
        decision_id = _decode(fields.get("decision_id", ""))
        arm_map[decision_id] = _decode(fields.get("experiment_arm", "control"))
    return arm_map


def _build_returns_map(
    redis_ops: RedisOperations, feature: str, lo: float, now: float
) -> dict[str, tuple[float, float, str]]:
    """{decision_id: (pnl_pct, cost_usd, arm)} for in-window raw samples."""
    samples = redis_ops.sorted_set_range(system_metrics_llm_returns(feature), lo, now)
    returns_map: dict[str, tuple[float, float, str]] = {}
    for member, _score in samples:
        parts = _decode(member).split("|")
        if len(parts) < 4:
            continue
        try:
            returns_map[parts[0]] = (float(parts[1]), float(parts[2]), parts[3])
        except ValueError:
            continue
    return returns_map


def build_experiment_report(
    redis_ops: RedisOperations,
    *,
    feature: str,
    window_sec: int,
    now: float | None = None,
) -> ExperimentReport:
    """Build an A/B report for ``feature`` over a trailing ``window_sec`` window."""
    if now is None:
        now = now_timestamp()
    lo = now - window_sec

    arm_map = _build_arm_map(redis_ops, feature, lo, now)
    returns_map = _build_returns_map(redis_ops, feature, lo, now)

    on_returns: list[float] = []
    off_returns: list[float] = []
    on_costs: list[float] = []
    off_costs: list[float] = []

    for decision_id, (pnl_pct, cost_usd, sample_arm) in returns_map.items():
        if decision_id not in arm_map:
            continue
        # prefer the arm stored on the raw sample; fall back to the call record
        arm = sample_arm or arm_map[decision_id]
        if arm == "on":
            on_returns.append(pnl_pct)
            on_costs.append(cost_usd)
        elif arm == "off":
            off_returns.append(pnl_pct)
            off_costs.append(cost_usd)
        # "control" is ignored for the A/B comparison

    sharpe_on = rolling_sharpe(on_returns)
    sharpe_off = rolling_sharpe(off_returns)
    n_on = len(on_returns)
    n_off = len(off_returns)
    p_value = welch_p_value(on_returns, off_returns)

    recommendation = _recommendation(
        feature, sharpe_on, sharpe_off, p_value, n_on, n_off
    )

    return ExperimentReport(
        feature=feature,
        window_sec=window_sec,
        n_on=n_on,
        n_off=n_off,
        cost_on_usd=sum(on_costs),
        cost_off_usd=sum(off_costs),
        sharpe_on=sharpe_on,
        sharpe_off=sharpe_off,
        p_value=p_value,
        recommendation=recommendation,
    )


def _recommendation(
    feature: str,
    sharpe_on: float,
    sharpe_off: float,
    p_value: float,
    n_on: int,
    n_off: int,
) -> str:
    if n_on < 2 or n_off < 2:
        return (
            f"{feature}: insufficient data "
            f"(n_on={n_on}, n_off={n_off}; need >=2 per arm)"
        )
    if sharpe_on > sharpe_off:
        return (
            f"{feature} ON wins (Sharpe {sharpe_on:.2f} vs {sharpe_off:.2f}, "
            f"p={p_value:.3f})"
        )
    return (
        f"{feature} OFF wins (Sharpe {sharpe_off:.2f} vs {sharpe_on:.2f}, "
        f"p={p_value:.3f})"
    )


def render_report(report: ExperimentReport) -> str:
    """Pretty multi-line summary for the CLI."""
    days = report.window_sec / 86400.0
    lines = [
        f"LLM Experiment Report — feature: {report.feature}",
        f"  window:        {report.window_sec}s (~{days:.1f}d)",
        f"  samples:       on={report.n_on}  off={report.n_off}",
        f"  sharpe:        on={report.sharpe_on:.3f}  off={report.sharpe_off:.3f}",
        f"  cost (usd):    on={report.cost_on_usd:.4f}  off={report.cost_off_usd:.4f}",
        f"  p-value:       {report.p_value:.3f}",
        f"  recommendation: {report.recommendation}",
    ]
    return "\n".join(lines)
