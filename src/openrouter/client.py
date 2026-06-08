"""OpenRouter HTTP client — chat completions API."""

import logging
import os
from typing import Any

import requests

from config.schema import LLMConfig

logger = logging.getLogger("polyscalper.openrouter")

# Fallback cost per 1K tokens when usage.cost not returned (~Haiku pricing)
_ESTIMATED_COST_PER_1K_TOKENS = 0.0001


class OpenRouterClient:
    """HTTP client for OpenRouter /chat/completions API."""

    def __init__(self, config: LLMConfig) -> None:
        self._config = config
        self._base_url = config.openrouter_base_url.rstrip("/")
        self._timeout = config.llm_timeout_sec

    def _get_api_key(self) -> str:
        key = os.environ.get("POLYSCALPER_OPENROUTER_API_KEY")
        if not key:
            raise ValueError(
                "POLYSCALPER_OPENROUTER_API_KEY is not set; "
                "LLM calls require OpenRouter API key in environment"
            )
        return key

    def complete(
        self,
        model_id: str,
        messages: list[dict[str, Any]],
        max_tokens: int = 1024,
        temperature: float = 0.3,
    ) -> tuple[str, float]:
        """Send chat completion request; return (content, cost_usd).

        Raises:
            ValueError: API key missing
            requests.Timeout: Request exceeded llm_timeout_sec
            requests.HTTPError: Non-2xx response (5xx, 429, etc.)
        """
        api_key = self._get_api_key()
        url = f"{self._base_url}/chat/completions"

        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }
        body = {
            "model": model_id,
            "messages": messages,
            "max_tokens": max_tokens,
            "temperature": temperature,
        }

        response = requests.post(
            url,
            json=body,
            headers=headers,
            timeout=self._timeout,
        )
        response.raise_for_status()

        data = response.json()
        content = self._extract_content(data)
        cost_usd = self._extract_cost(data)
        return content, cost_usd

    def complete_with_tools(
        self,
        model_id: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        *,
        tool_choice: str = "auto",
        max_tokens: int = 1024,
        temperature: float = 0.3,
    ) -> tuple[dict[str, Any], float]:
        """Chat completion with function tools; return (assistant_message, cost_usd).

        Body is complete()'s body plus {"tools": tools, "tool_choice": tool_choice}.
        assistant_message is data["choices"][0]["message"] verbatim — i.e.
        {"role": "assistant", "content": str | None, "tool_calls": [...]?}. On empty
        choices, returns {"role": "assistant", "content": ""}.

        Raises:
            ValueError: API key missing
            requests.Timeout: Request exceeded llm_timeout_sec
            requests.HTTPError: Non-2xx response (5xx, 429, etc.)
        """
        api_key = self._get_api_key()
        url = f"{self._base_url}/chat/completions"

        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }
        body = {
            "model": model_id,
            "messages": messages,
            "max_tokens": max_tokens,
            "temperature": temperature,
            "tools": tools,
            "tool_choice": tool_choice,
        }

        response = requests.post(
            url,
            json=body,
            headers=headers,
            timeout=self._timeout,
        )
        response.raise_for_status()

        data = response.json()
        message = self._extract_message(data)
        cost_usd = self._extract_cost(data)
        return message, cost_usd

    def _extract_message(self, data: dict[str, Any]) -> dict[str, Any]:
        choices = data.get("choices") or []
        if not choices:
            return {"role": "assistant", "content": ""}
        return choices[0].get("message") or {"role": "assistant", "content": ""}

    def _extract_content(self, data: dict[str, Any]) -> str:
        choices = data.get("choices") or []
        if not choices:
            return ""
        msg = choices[0].get("message") or {}
        return (msg.get("content") or "") or ""

    def _extract_cost(self, data: dict[str, Any]) -> float:
        usage = data.get("usage")
        if not usage:
            return 0.0
        if "cost" in usage and usage["cost"] is not None:
            return float(usage["cost"])
        # Fallback: estimate from token counts
        prompt_tokens = usage.get("prompt_tokens") or 0
        completion_tokens = usage.get("completion_tokens") or 0
        total = prompt_tokens + completion_tokens
        return (total / 1000.0) * _ESTIMATED_COST_PER_1K_TOKENS
