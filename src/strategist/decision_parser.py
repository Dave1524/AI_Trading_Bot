"""Parse structured JSON output from strategist LLM."""

import json
import logging
from dataclasses import dataclass

logger = logging.getLogger(__name__)


@dataclass
class StrategistDecision:
    parameter_path: str
    old_value: str
    new_value: str
    reason: str


def parse_decisions(response_text: str) -> list[StrategistDecision]:
    """Parse LLM response into a list of parameter change decisions.

    Expected format (JSON array):
    [
        {
            "parameter_path": "risk.min_confidence_threshold",
            "old_value": "0.58",
            "new_value": "0.60",
            "reason": "Win rate declining, increasing threshold to be more selective"
        }
    ]

    Returns empty list on parse failure. Max 3 decisions per cycle.
    """
    try:
        # Try to extract JSON from response
        text = response_text.strip()

        # Handle markdown code blocks
        if "```json" in text:
            text = text.split("```json")[1].split("```")[0].strip()
        elif "```" in text:
            text = text.split("```")[1].split("```")[0].strip()

        # Find JSON array
        start = text.find("[")
        end = text.rfind("]")
        if start == -1 or end == -1:
            # Try single object
            start = text.find("{")
            end = text.rfind("}")
            if start != -1 and end != -1:
                text = "[" + text[start:end + 1] + "]"
            else:
                logger.warning("Strategist: no JSON found in response")
                return []
        else:
            text = text[start:end + 1]

        raw = json.loads(text)
        if not isinstance(raw, list):
            raw = [raw]

        decisions = []
        for item in raw[:3]:  # Max 3 decisions per cycle
            if not isinstance(item, dict):
                continue
            if "parameter_path" not in item or "new_value" not in item:
                continue
            decisions.append(StrategistDecision(
                parameter_path=item["parameter_path"],
                old_value=str(item.get("old_value", "")),
                new_value=str(item["new_value"]),
                reason=item.get("reason", ""),
            ))
        return decisions

    except (json.JSONDecodeError, KeyError, IndexError) as e:
        logger.warning("Strategist: failed to parse decisions: %s", e)
        return []
