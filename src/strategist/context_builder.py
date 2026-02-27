"""Assemble context for strategist LLM from SQLite + Redis."""

import json
import logging
import time

from redis_layer.keys import (
    learner_weights_current,
    learner_health,
    risk_portfolio,
    system_regime_current,
    strategist_overrides,
)
from redis_layer.operations import RedisOperations

logger = logging.getLogger(__name__)

LOOKBACK_SEC = 7 * 24 * 3600  # 7 days


def build_strategist_context(
    redis_ops: RedisOperations,
    storage_db=None,
    max_recent_trades: int = 50,
) -> dict:
    """Build context dict for the strategist LLM prompt.

    Assembles data from SQLite (trade history, per-hypothesis stats, per-regime stats,
    pattern library, last decisions) + Redis (current regime, weights, risk, health).

    Kept under ~3000 tokens when serialized.
    """
    context: dict = {}
    now = time.time()
    since = now - LOOKBACK_SEC

    # Redis state
    try:
        weights_raw = redis_ops.hash_get(learner_weights_current())
        context["current_weights"] = {k: float(v) for k, v in weights_raw.items()} if weights_raw else {}
    except Exception:
        context["current_weights"] = {}

    try:
        health_raw = redis_ops.string_get(learner_health())
        context["learner_health"] = json.loads(health_raw) if health_raw else {}
    except Exception:
        context["learner_health"] = {}

    try:
        risk_raw = redis_ops.hash_get(risk_portfolio())
        context["risk_state"] = risk_raw or {}
    except Exception:
        context["risk_state"] = {}

    try:
        regime_raw = redis_ops.string_get(system_regime_current())
        context["current_regime"] = json.loads(regime_raw) if regime_raw else {}
    except Exception:
        context["current_regime"] = {}

    try:
        overrides_raw = redis_ops.string_get(strategist_overrides())
        context["current_overrides"] = json.loads(overrides_raw) if overrides_raw else {}
    except Exception:
        context["current_overrides"] = {}

    # SQLite enriched data
    if storage_db is not None:
        try:
            from storage import (
                get_trades_since,
                get_win_rate,
                get_performance_by_hour,
                get_performance_by_regime,
                get_performance_by_setup,
                get_trade_count,
                get_recent_decisions,
                get_setup_success_rates,
            )

            context["total_trades"] = get_trade_count(storage_db)
            context["win_rate_7d"] = round(get_win_rate(storage_db, since_ts=since), 3)

            # Recent trades (compact)
            recent = get_trades_since(storage_db, since, limit=max_recent_trades)
            context["recent_trades"] = [
                {
                    "outcome": t["outcome"],
                    "pnl_pct": round(t["pnl_pct"], 4),
                    "setup_id": t["setup_id"],
                    "regime": t.get("volatility_regime"),
                }
                for t in recent[-max_recent_trades:]
            ]

            # Per-hypothesis stats
            context["by_setup"] = get_performance_by_setup(storage_db, since_ts=since)
            # Per-regime stats
            context["by_regime"] = get_performance_by_regime(storage_db, since_ts=since)
            # Per-hour stats
            context["by_hour"] = get_performance_by_hour(storage_db, since_ts=since)
            # Pattern success rates
            context["pattern_success_rates"] = get_setup_success_rates(storage_db, since_ts=since)
            # Last 5 strategist decisions
            context["last_decisions"] = [
                {
                    "review_type": d.get("review_type"),
                    "decisions": d.get("decisions", []),
                    "timestamp": d.get("timestamp"),
                }
                for d in get_recent_decisions(storage_db, limit=5)
            ]

        except Exception as e:
            logger.warning("Strategist context: SQLite read failed: %s", e)

    return context
