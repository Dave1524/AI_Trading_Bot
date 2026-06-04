"""Settlement -> LLM value attribution math + writes (Story 227).

On trade settlement, the realized return is attributed back to every LLM
decision_id that influenced it. For each decision_id we:

  1. append a raw sample to ``system:metrics:llm_returns:{feature}``
     (the source of truth: per-decision return/cost/arm), then
  2. recompute the rolling Sharpe / cost over the WHOLE feature store and
     append that snapshot to ``system:metrics:llm_value_per_dollar:{feature}``.

The Sharpe return series is ``pnl_pct`` (fractional per-trade return). The
``realized_pnl_usd`` argument is carried for optional USD framing only and
never enters the Sharpe math. Sharpe matches the repo definition (ddof=0, rf=0,
no annualization — see src/backtest/reports.py:34) but is re-implemented here so
this Polymarket+shared module never imports the HL-track reports module.

All Redis I/O is failure-isolated: attribution must never abort settlement.
"""

import logging

import numpy as np

from redis_layer.keys import (
    system_metrics_llm_calls,
    system_metrics_llm_returns,
    system_metrics_llm_value_per_dollar,
)
from redis_layer.operations import RedisOperations
from utils.time import now_timestamp

logger = logging.getLogger("polyscalper.experiments.value_attribution")

_CAP = 1000
_COST_FLOOR = 1e-9


def rolling_sharpe(returns: list[float]) -> float:
    """Per-period Sharpe over a return series.

    ``ddof=0``, ``rf=0``, no annualization (matches src/backtest/reports.py:34).
    Returns 0.0 for an empty series or zero standard deviation.
    """
    if not returns:
        return 0.0
    arr = np.asarray(returns, dtype=float)
    std = float(np.std(arr, ddof=0))
    if std == 0.0:
        return 0.0
    mean = float(np.mean(arr))
    return mean / std * (len(arr) ** 0.5)


def compute_value_per_dollar(returns: list[float], costs: list[float]) -> float:
    """Rolling Sharpe divided by total cost, with a divide-by-zero guard."""
    total_cost = sum(costs)
    return rolling_sharpe(returns) / max(total_cost, _COST_FLOOR)


def _decode(value) -> str:
    return value.decode() if isinstance(value, (bytes, bytearray)) else str(value)


def _lookup_arm(redis_ops: RedisOperations, decision_id: str) -> str:
    """Return the ``experiment_arm`` recorded for ``decision_id`` in the call
    stream, or ``"control"`` if no matching record exists."""
    try:
        entries = redis_ops.stream_range(system_metrics_llm_calls())
    except Exception as exc:  # noqa: BLE001 — best-effort lookup
        logger.warning("_lookup_arm stream_range failed (swallowed): %s", exc)
        return "control"
    for _entry_id, fields in entries:
        if _decode(fields.get("decision_id", "")) == decision_id:
            return _decode(fields.get("experiment_arm", "control"))
    return "control"


def _read_feature_returns(
    redis_ops: RedisOperations, feature: str
) -> tuple[list[float], list[float]]:
    """Read the whole raw-returns store for a feature and parse it into parallel
    ``(returns, costs)`` lists."""
    members = redis_ops.sorted_set_rev_range_by_rank(
        system_metrics_llm_returns(feature), 0, -1, withscores=False
    )
    returns: list[float] = []
    costs: list[float] = []
    for raw in members:
        parts = _decode(raw).split("|")
        if len(parts) < 3:
            continue
        try:
            returns.append(float(parts[1]))
            costs.append(float(parts[2]))
        except ValueError:
            continue
    return returns, costs


def attribute_settlement(
    redis_ops: RedisOperations,
    *,
    decision_ids: list[str],
    pnl_pct: float,
    cost_usd: float = 0.0,
    realized_pnl_usd: float | None = None,
    ts: float | None = None,
) -> None:
    """Attribute a settled trade's return to each influencing decision_id.

    ``pnl_pct`` is the Sharpe return; ``realized_pnl_usd`` is USD framing only
    and never enters the Sharpe math. Swallows + logs all Redis errors.
    """
    if not decision_ids:
        return
    if ts is None:
        ts = now_timestamp()

    for decision_id in decision_ids:
        try:
            feature = decision_id.split(":", 1)[0]
            arm = _lookup_arm(redis_ops, decision_id)

            # 1) append the raw self-describing sample (source of truth)
            returns_key = system_metrics_llm_returns(feature)
            raw_member = f"{decision_id}|{pnl_pct:.6f}|{cost_usd:.6f}|{arm}"
            redis_ops.sorted_set_add(returns_key, {raw_member: ts})
            redis_ops.sorted_set_trim(returns_key, _CAP)

            # 2) recompute rolling Sharpe/cost over the whole feature store
            returns, costs = _read_feature_returns(redis_ops, feature)
            vpd = compute_value_per_dollar(returns, costs)

            # 3) append the snapshot (score=ts per the AC; magnitude in member)
            vpd_key = system_metrics_llm_value_per_dollar(feature)
            vpd_member = f"{decision_id}|{vpd:.6f}"
            redis_ops.sorted_set_add(vpd_key, {vpd_member: ts})
            redis_ops.sorted_set_trim(vpd_key, _CAP)
        except Exception as exc:  # noqa: BLE001 — never abort settlement
            logger.warning(
                "attribute_settlement failed for %s (swallowed): %s",
                decision_id,
                exc,
            )
