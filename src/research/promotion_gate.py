"""§5 promotion gate as computed booleans — RESEARCH-001 DEV-C (DSR · PF · MC ruin).

Research-only (§9): the only path out of ``bt_*``. Pure computation — consumes a
completed run's per-trade net-R series plus the §7 experiment-registry reader outputs
(never DB handles); the CLI (``research.evaluate_promotion_gate``) adapts storage.
Thresholds are the LOCKED §5/§8 constants (cited, not re-derived): DSR confidence 95%,
PF floor 1.5 (raised from 1.3, 2026-06-26), ruin ε = 1% of breaching the 5% DD breaker,
cost basis 12 bps (the series is net-of-fee by construction — stated, not re-deducted).

PINNED DSR definition ("DSR-implied Sharpe > 1 @ 95% confidence", §5(1)) — the fixture
test ``test_hl_gate_dsr_definition_is_pinned_to_primitives`` holds this composition:

    sr, skew, kurt          = per-trade Sharpe + moments of the run's net-R series
    per_trade_bar           = 1.0 / sqrt(trades_per_year(bar_interval, mean_bars_held))
                              (the ``sample_sufficiency.trades_per_year`` convention —
                              annualised Sharpe 1.0 expressed per trade at the run's cadence)
    deflation               = expected_max_sharpe(Var(trial_sharpes), n_trials)
                              (inputs ONLY from the §7 registry reader — fail-closed
                              to False when the registry is missing/empty)
    pass  ⟺  probabilistic_sharpe_ratio(sr, n, skew, kurt,
                 benchmark = deflation + per_trade_bar) ≥ 0.95

MC ruin is a NEW empirical trade-shuffle (deliberately NOT the parametric Bernoulli in
``src/validation/monte_carlo.py``): fixed-seed permutations of the ACTUAL trade sequence,
compounded at ``risk_per_trade_pct`` (default 0.005 — the ``risk.hl_sizing`` structural
convention), ruin = fraction of paths whose equity draws down ≥ 5% from its running peak.
"""

from __future__ import annotations

import math
import random
from collections.abc import Sequence
from dataclasses import dataclass, field
from statistics import variance

from research.deflated_sharpe import (
    expected_max_sharpe,
    probabilistic_sharpe_ratio,
    return_moments,
)
from research.sample_sufficiency import trades_per_year

__all__ = [
    "ANN_SHARPE_BAR",
    "COST_BPS",
    "DD_BREAKER_PCT",
    "DSR_CONFIDENCE",
    "PF_FLOOR",
    "RUIN_EPSILON",
    "PromotionGateReport",
    "evaluate_gate",
]

DSR_CONFIDENCE = 0.95   # §5(1): 95% confidence
ANN_SHARPE_BAR = 1.0    # §5(1): annualised Sharpe the run must clear
PF_FLOOR = 1.5          # §5(2): PF ≥ 1.5 net of 12 bps (raised from 1.3, 2026-06-26)
RUIN_EPSILON = 0.01     # §5(3): ≤ 1% of shuffles may breach the breaker
DD_BREAKER_PCT = 0.05   # SPEC-000 drawdown_circuit_breaker: 5%
COST_BPS = 12.0         # honest round trip — the series' stated cost basis
DEFAULT_RISK_PER_TRADE_PCT = 0.005  # risk.hl_sizing structural-sizing convention
DEFAULT_MC_PATHS = 2_000
DEFAULT_MC_SEED = 20_260_705  # brief date — fixed seed keeps ruin reproducible

_NO_REGISTRY_REASON = "no experiment registry — N unknown (fail-closed)"


@dataclass(frozen=True)
class PromotionGateReport:
    """The §5 verdict: three computed booleans + overall, with reasons and provenance."""

    dsr_pass: bool
    pf_pass: bool
    ruin_pass: bool
    overall_pass: bool
    dsr_confidence: float | None    # PSR against the deflated benchmark (None = not computable)
    per_trade_sharpe: float | None
    deflated_benchmark: float | None  # E[max SR] + per-trade bar (None without a registry)
    profit_factor: float | None     # may be inf (zero losing trades); None = zero trades
    ruin_fraction: float | None
    reasons: dict = field(default_factory=dict)  # per-check failure reasons / flags
    variant: str = ""
    run_id: str = ""
    n_trades: int = 0
    n_trials: int = 0
    cost_bps: float = COST_BPS
    bar_interval: str = ""
    risk_per_trade_pct: float = DEFAULT_RISK_PER_TRADE_PCT
    mc_paths: int = DEFAULT_MC_PATHS
    mc_seed: int = DEFAULT_MC_SEED

    def to_dict(self) -> dict:
        """Strictly-JSON-able report (non-finite floats become "inf" / None)."""
        return {
            "dsr_pass": self.dsr_pass,
            "pf_pass": self.pf_pass,
            "ruin_pass": self.ruin_pass,
            "overall_pass": self.overall_pass,
            "dsr_confidence": _finite_or_none(self.dsr_confidence),
            "per_trade_sharpe": _finite_or_none(self.per_trade_sharpe),
            "deflated_benchmark": _finite_or_none(self.deflated_benchmark),
            "profit_factor": _finite_or_inf_str(self.profit_factor),
            "ruin_fraction": self.ruin_fraction,
            "reasons": dict(self.reasons),
            "variant": self.variant,
            "run_id": self.run_id,
            "n_trades": self.n_trades,
            "n_trials": self.n_trials,
            "cost_bps": self.cost_bps,
            "bar_interval": self.bar_interval,
            "risk_per_trade_pct": self.risk_per_trade_pct,
            "mc_paths": self.mc_paths,
            "mc_seed": self.mc_seed,
        }

    def render(self) -> str:
        """Human-readable §5 gate block (the VetoReport summary pattern)."""
        lines = [
            f"§5 promotion gate  variant={self.variant or '?'} run_id={self.run_id or '?'} "
            f"trades={self.n_trades}  "
            f"N(trials)={self.n_trials}  cost={self.cost_bps:g} bps  interval={self.bar_interval}",
            f"  [{_tag(self.dsr_pass)}] DSR   confidence={_pct(self.dsr_confidence)} "
            f"(need ≥{DSR_CONFIDENCE:.0%})  sr/trade={_num(self.per_trade_sharpe)}  "
            f"benchmark={_num(self.deflated_benchmark)}",
            f"  [{_tag(self.pf_pass)}] PF    {_num(self.profit_factor)} (need ≥{PF_FLOOR:g})",
            f"  [{_tag(self.ruin_pass)}] ruin  {_pct(self.ruin_fraction)} of {self.mc_paths} "
            f"shuffles breach {DD_BREAKER_PCT:.0%} DD (need ≤{RUIN_EPSILON:.0%})",
            f"  VERDICT: {'PROMOTABLE' if self.overall_pass else 'NOT promotable'}",
        ]
        lines += [f"    - {check}: {reason}" for check, reason in sorted(self.reasons.items())]
        return "\n".join(lines)


def evaluate_gate(
    net_r: Sequence[float],
    *,
    n_trials: int,
    trial_sharpes: Sequence[float],
    bar_interval: str,
    mean_bars_held: float | None = None,
    risk_per_trade_pct: float = DEFAULT_RISK_PER_TRADE_PCT,
    mc_paths: int = DEFAULT_MC_PATHS,
    mc_seed: int = DEFAULT_MC_SEED,
    variant: str = "",
    run_id: str = "",
) -> PromotionGateReport:
    """Compute the three §5 checks over a net-of-fee per-trade R series.

    ``net_r`` (feeding both the DSR check and ``_pf_check`` below) MUST be ONE
    completed run's series from ``backtest.run_metrics.load_completed_run_metrics``
    (HL PR-25 slice 2 / P3) — never an ad hoc ``net_realized_R IS NOT NULL`` scan,
    which silently shrinks the series instead of refusing an ineligible run. This
    function stays a pure computation (no DB); ``research.evaluate_promotion_gate``
    is the caller that does the run_metrics read.

    ``n_trials`` / ``trial_sharpes`` MUST come from the §7 experiment-registry reader —
    an absent/empty registry fail-closes the DSR check rather than passing un-deflated.
    """
    reasons: dict = {}
    dsr_pass, confidence, sr, benchmark = _dsr_check(
        net_r, n_trials, trial_sharpes, bar_interval, mean_bars_held, reasons
    )
    pf_pass, pf = _pf_check(net_r, reasons)
    ruin_pass, ruin = _ruin_check(net_r, risk_per_trade_pct, mc_paths, mc_seed, reasons)
    return PromotionGateReport(
        dsr_pass=dsr_pass,
        pf_pass=pf_pass,
        ruin_pass=ruin_pass,
        overall_pass=dsr_pass and pf_pass and ruin_pass,
        dsr_confidence=confidence,
        per_trade_sharpe=sr,
        deflated_benchmark=benchmark,
        profit_factor=pf,
        ruin_fraction=ruin,
        reasons=reasons,
        variant=variant,
        run_id=run_id,
        n_trades=len(net_r),
        n_trials=n_trials,
        bar_interval=bar_interval,
        risk_per_trade_pct=risk_per_trade_pct,
        mc_paths=mc_paths,
        mc_seed=mc_seed,
    )


def _dsr_check(
    net_r: Sequence[float],
    n_trials: int,
    trial_sharpes: Sequence[float],
    bar_interval: str,
    mean_bars_held: float | None,
    reasons: dict,
) -> tuple[bool, float | None, float | None, float | None]:
    """(pass, confidence, per-trade sr, benchmark) per the pinned DSR definition."""
    if n_trials < 1 or not trial_sharpes:
        reasons["dsr"] = _NO_REGISTRY_REASON
        return False, None, None, None
    moments = return_moments(net_r)
    if moments is None:
        reasons["dsr"] = f"degenerate net-R series (n={len(net_r)}) — Sharpe undefined"
        return False, None, None, None
    mean, std, skew, kurt = moments
    sr = mean / std
    per_trade_bar = ANN_SHARPE_BAR / math.sqrt(
        trades_per_year(bar_interval, mean_bars_held=mean_bars_held)
    )
    cross_trial_var = variance(trial_sharpes) if len(trial_sharpes) >= 2 else 0.0
    benchmark = expected_max_sharpe(cross_trial_var, n_trials) + per_trade_bar
    confidence = probabilistic_sharpe_ratio(sr, len(net_r), skew, kurt, benchmark=benchmark)
    if math.isnan(confidence):
        reasons["dsr"] = "degenerate Sharpe standard error"
        return False, None, sr, benchmark
    passed = confidence >= DSR_CONFIDENCE
    if not passed:
        reasons["dsr"] = f"confidence {confidence:.1%} < {DSR_CONFIDENCE:.0%}"
    return passed, confidence, sr, benchmark


def _pf_check(net_r: Sequence[float], reasons: dict) -> tuple[bool, float | None]:
    if not net_r:
        reasons["pf"] = "zero trades"
        return False, None
    gross_profit = sum(r for r in net_r if r > 0)
    gross_loss = -sum(r for r in net_r if r < 0)
    if gross_profit == 0.0:
        reasons["pf"] = "zero winning trades"
        return False, 0.0
    if gross_loss == 0.0:
        reasons["pf"] = "no losing trades — PF=inf (flagged, passes)"
        return True, math.inf
    pf = gross_profit / gross_loss
    if pf < PF_FLOOR:
        reasons["pf"] = f"PF {pf:.2f} < floor {PF_FLOOR:g}"
    return pf >= PF_FLOOR, pf


def _ruin_check(
    net_r: Sequence[float], risk: float, paths: int, seed: int, reasons: dict
) -> tuple[bool, float | None]:
    if not net_r:
        reasons["ruin"] = "zero trades"
        return False, None
    ruin = _shuffle_ruin_fraction(net_r, risk, paths, seed)
    if ruin > RUIN_EPSILON:
        reasons["ruin"] = f"ruin {ruin:.2%} > ε {RUIN_EPSILON:.0%}"
    return ruin <= RUIN_EPSILON, ruin


def _shuffle_ruin_fraction(net_r: Sequence[float], risk: float, paths: int, seed: int) -> float:
    """Fraction of fixed-seed permutations whose equity path breaches the DD breaker."""
    rng = random.Random(seed)
    sequence = list(net_r)
    breaches = 0
    for _ in range(paths):
        rng.shuffle(sequence)
        breaches += _breaches_drawdown(sequence, risk)
    return breaches / paths


def _breaches_drawdown(sequence: Sequence[float], risk: float) -> bool:
    equity = peak = 1.0
    for r in sequence:
        equity *= 1.0 + r * risk
        peak = max(peak, equity)
        if (peak - equity) / peak >= DD_BREAKER_PCT:
            return True
    return False


def _tag(passed: bool) -> str:
    return "PASS" if passed else "FAIL"


def _pct(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.2%}"


def _num(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.4g}"


def _finite_or_none(value: float | None) -> float | None:
    return value if value is not None and math.isfinite(value) else None


def _finite_or_inf_str(value: float | None) -> float | str | None:
    if value is None:
        return None
    return value if math.isfinite(value) else "inf"
