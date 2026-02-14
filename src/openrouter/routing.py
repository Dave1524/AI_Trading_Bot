"""Task type → OpenRouter model ID routing.

Maps regime_detection (complex), sentiment, reflection (light) to model IDs.
Unknown task type falls back to sentiment model.
"""

from config.schema import LLMConfig


def get_model_for_task_type(task_type: str, config: LLMConfig) -> str:
    """Return OpenRouter model ID for the given task type.

    Args:
        task_type: regime_detection | sentiment | reflection
        config: LLM config with task_type_to_model mapping

    Returns:
        OpenRouter model ID (e.g. anthropic/claude-3-haiku)
    """
    mapping = config.task_type_to_model or {}
    if task_type in mapping:
        return mapping[task_type]
    # Unknown task type → use sentiment model as fallback
    return mapping.get("sentiment", "anthropic/claude-3-haiku")
