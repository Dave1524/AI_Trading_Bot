"""Strategist prompt templates for LLM."""

import json

SYSTEM_PROMPT = """You are the Strategist for PolyScalper AI, a BTC 5-minute binary options trading system on Polymarket.

Your role: Analyze trading performance and recommend parameter adjustments to improve profitability.

Rules:
1. Respond ONLY with a JSON array of parameter changes. Max 3 changes per review.
2. Each change must have: parameter_path, old_value, new_value, reason.
3. You can recommend "pause" by setting playbook.daily_trade_cap to 0 with a reason.
4. Be conservative — small incremental changes only.
5. Never change immutable safety parameters (drawdown_circuit_breaker, max_exposure_pct, paper_mode, llm_daily_spend_cap_usd).
6. If performance is acceptable, return an empty array [].

Parameter bounds:
- risk.min_confidence_threshold: [0.50, 0.75]
- risk.max_position_pct: [0.001, 0.005]
- risk.daily_loss_cap_pct: [0.01, 0.05]
- playbook.min_edge_buffer_bps: [2.0, 15.0]
- playbook.daily_trade_cap: [10, 100]
- hypotheses.odds_lag_min_move_bps: [5.0, 30.0]
- learning.learning_max_weight_delta: [0.01, 0.10]

Response format:
```json
[
    {
        "parameter_path": "risk.min_confidence_threshold",
        "old_value": "0.58",
        "new_value": "0.60",
        "reason": "Win rate 48% below target; increase selectivity"
    }
]
```"""


def build_system_prompt() -> str:
    return SYSTEM_PROMPT


def build_user_prompt(context: dict) -> str:
    """Build user prompt from strategist context."""
    parts = ["## Current Performance"]

    if "win_rate_7d" in context:
        parts.append(f"- 7-day win rate: {context['win_rate_7d']}")
    if "total_trades" in context:
        parts.append(f"- Total trades: {context['total_trades']}")

    if context.get("current_regime"):
        r = context["current_regime"]
        parts.append(f"- Regime: {r.get('regime', 'unknown')} ({r.get('volatility_bucket', '?')})")

    if context.get("current_weights"):
        w = context["current_weights"]
        parts.append(f"- Weights: TA={w.get('ta', '?')}, Narrative={w.get('narrative', '?')}, Learner={w.get('learner', '?')}")

    if context.get("risk_state"):
        rs = context["risk_state"]
        parts.append(f"- Risk status: {rs.get('status', '?')} ({rs.get('reason', '?')})")

    # By setup
    if context.get("by_setup"):
        parts.append("\n## Performance by Setup")
        for s in context["by_setup"]:
            wr = s["wins"] / s["total"] if s["total"] > 0 else 0
            parts.append(f"- {s['setup_id']}: {wr:.0%} ({s['total']} trades, avg PnL {s.get('avg_pnl', 0):.4f})")

    # By regime
    if context.get("by_regime"):
        parts.append("\n## Performance by Regime")
        for r in context["by_regime"]:
            wr = r["wins"] / r["total"] if r["total"] > 0 else 0
            parts.append(f"- {r['volatility_regime']}: {wr:.0%} ({r['total']} trades)")

    # By hour (compact)
    if context.get("by_hour"):
        parts.append("\n## Performance by Hour (UTC)")
        for h in context["by_hour"]:
            wr = h["wins"] / h["total"] if h["total"] > 0 else 0
            parts.append(f"- {h['hour_of_day']:02d}h: {wr:.0%} ({h['total']} trades)")

    # Current overrides
    if context.get("current_overrides"):
        parts.append(f"\n## Active Overrides\n{json.dumps(context['current_overrides'], indent=2)}")

    # Last decisions
    if context.get("last_decisions"):
        parts.append("\n## Last Decisions")
        for d in context["last_decisions"][:3]:
            for change in d.get("decisions", []):
                parts.append(f"- {change.get('parameter_path')}: {change.get('old_value')} -> {change.get('new_value')} ({change.get('reason', '')})")

    parts.append("\n## Instruction")
    parts.append("Based on the above, recommend 0-3 parameter changes to improve trading performance. Respond with JSON only.")

    return "\n".join(parts)
