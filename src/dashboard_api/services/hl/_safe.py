"""Type-coercion helpers shared by HL dashboard routes and remote info client.

Lifted verbatim from routes/hyperliquid.py to remove duplication with hl_remote_info.py.
Strip the leading-underscore from function names; the module name keeps its underscore
because the contents are intentionally internal to dashboard_api.services.hl.
"""

from __future__ import annotations

import json
from typing import Any


def safe_float(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def safe_int(value: Any) -> int | None:
    if value is None or value == "":
        return None
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


def safe_json(raw: str | None) -> dict[str, Any]:
    if not raw:
        return {}
    try:
        value = json.loads(raw)
    except (TypeError, json.JSONDecodeError):
        return {}
    return value if isinstance(value, dict) else {}
