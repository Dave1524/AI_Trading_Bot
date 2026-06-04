"""Parameter guardrails — immutable safety params and adjustable bounds."""

import logging
from .decision_parser import StrategistDecision

logger = logging.getLogger(__name__)

# Immutable parameters — strategist CANNOT change these
IMMUTABLE_PARAMS = frozenset({
    "risk.drawdown_circuit_breaker",
    "risk.max_exposure_pct",
    "executor.paper_mode",
    "llm.llm_daily_spend_caps",
    "risk.max_position_pct_hard_cap",
})


def _is_immutable(path: str) -> bool:
    """True if path is an immutable param or a sub-path under one.

    A prefix match (immutable + ".") blocks per-feature sub-paths such as
    ``llm.llm_daily_spend_caps.narrative`` (Story 226), not just the exact key.
    """
    if path in IMMUTABLE_PARAMS:
        return True
    return any(path.startswith(p + ".") for p in IMMUTABLE_PARAMS)

# Adjustable parameters with min/max bounds
ADJUSTABLE_BOUNDS: dict[str, tuple[float, float]] = {
    "risk.min_confidence_threshold": (0.50, 0.75),
    "risk.max_position_pct": (0.001, 0.005),
    "risk.daily_loss_cap_pct": (0.01, 0.05),
    "risk.consecutive_loss_cooldown_count": (3, 10),
    "risk.consecutive_loss_cooldown_min": (5, 60),
    "risk.stale_data_threshold_sec": (15, 60),
    "learning.learning_update_interval": (25, 100),
    "learning.learning_max_weight_delta": (0.01, 0.10),
    "learning.circuit_breaker_win_rate_drop_pct": (0.05, 0.20),
    "hypotheses.odds_lag_min_move_bps": (5.0, 30.0),
    "hypotheses.wyckoff_min_sweep_bps": (5.0, 30.0),
    "hypotheses.bos_min_break_bps": (10.0, 40.0),
    "playbook.min_edge_buffer_bps": (2.0, 15.0),
    "playbook.daily_trade_cap": (10, 100),
    "playbook.breakout_skepticism_factor": (0.5, 1.0),
    "playbook.low_volume_penalty": (0.5, 1.0),
}


def validate_decisions(decisions: list[StrategistDecision]) -> list[StrategistDecision]:
    """Filter decisions through guardrails.

    Returns only valid decisions:
    - Not immutable
    - Within bounds (if bounded)
    - Value is parseable as float
    """
    valid = []
    for d in decisions:
        # Check immutable (exact key or per-feature sub-path)
        if _is_immutable(d.parameter_path):
            logger.warning(
                "Strategist guardrail: blocked change to immutable param %s",
                d.parameter_path,
            )
            continue

        # Check bounds
        if d.parameter_path in ADJUSTABLE_BOUNDS:
            try:
                new_val = float(d.new_value)
            except (ValueError, TypeError):
                logger.warning(
                    "Strategist guardrail: non-numeric value for %s: %s",
                    d.parameter_path, d.new_value,
                )
                continue

            lo, hi = ADJUSTABLE_BOUNDS[d.parameter_path]
            if not (lo <= new_val <= hi):
                logger.warning(
                    "Strategist guardrail: %s value %.4f out of bounds [%.4f, %.4f]",
                    d.parameter_path, new_val, lo, hi,
                )
                continue

        valid.append(d)

    return valid
