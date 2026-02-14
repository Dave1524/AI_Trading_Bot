"""OpenRouter integration — LLM routing, cost caps, fallback.

Callers (SPEC-002 TA, SPEC-005 Narrative, SPEC-006 Meta-Learner) use
OpenRouterWrapper.complete() for all LLM access. Never on critical path.
"""

from .client import OpenRouterClient
from .routing import get_model_for_task_type
from .spend_tracker import DailySpendTracker
from .wrapper import OpenRouterWrapper

__all__ = [
    "OpenRouterClient",
    "OpenRouterWrapper",
    "get_model_for_task_type",
    "DailySpendTracker",
]
