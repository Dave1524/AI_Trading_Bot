"""Map LLM task_type -> spend-budget feature name (Story 226).

Features (spec): narrative, regime_bias, attribution, filter, default.
Unknown task_type -> "default" (mirrors routing.get_model_for_task_type fallback).
"""

_TASK_TYPE_TO_FEATURE: dict[str, str] = {
    "sentiment": "narrative",
    "strategy_review": "regime_bias",
    "strategy_major_review": "regime_bias",
    "regime_detection": "regime_bias",
    "reflection": "default",
}


def feature_for_task_type(task_type: str) -> str:
    """Return the spend-budget feature for a task_type; 'default' if unknown."""
    return _TASK_TYPE_TO_FEATURE.get(task_type, "default")
